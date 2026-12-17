"""Verrouillages et codes de secours de l'authentification.

Principes (voir docs/securite.md) :

1. Mot de passe : le verrou porte sur le couple (compte, adresse IP). Un attaquant qui
   échoue depuis son adresse ne bloque pas le Propriétaire depuis la sienne. Il n'existe
   pas de verrou global par compte, donc pas de déni de service à distance sur un compte.

2. Double authentification (TOTP) : compteur par compte, verrou progressif plafonné
   (60 min par défaut). Un mot de passe correct ne remet JAMAIS ce compteur à zéro :
   seul un code TOTP valide ou un code de secours valide le fait.
   Une limite par adresse IP (fenêtre glissante) freine les attaques réparties sur de
   nombreux comptes.

3. Codes de secours : 10 codes à usage unique, haché par HMAC avec une clé serveur. Ils ne
   sont pas soumis au verrou TOTP : c'est le chemin de récupération qui garantit qu'un
   Propriétaire bloqué par un attaquant peut toujours entrer. Ils restent limités par IP
   et leur espace (60 bits) rend leur devinette impraticable.

Le compteur par IP et le verrou par couple utilisent le cache Django (Redis en
production, partagé entre processus). Leur perte réinitialise les verrous, jamais les
secrets.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import logging
import secrets

from django.conf import settings
from django.core.cache import cache
from django.core.mail import send_mail
from django.utils import timezone

from .models import RecoveryCode

logger = logging.getLogger("nexora.accounts")
ALERT_INTERVAL_SECONDS = 6 * 3600  # au plus une alerte par compte toutes les six heures

RECOVERY_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # sans 0, O, 1, I
RECOVERY_LENGTH = 12
PASSWORD_WINDOW_SECONDS = 24 * 3600


# ------------------------------------------------------------ mot de passe (par couple)
def _pair_key(kind: str, email: str, ip: str) -> str:
    digest = hashlib.sha256(f"{email.lower()}|{ip}".encode()).hexdigest()
    return f"nexora:{kind}:{digest}"


def password_lock_seconds(email: str, ip: str, now: dt.datetime | None = None) -> int:
    """Secondes restantes avant de pouvoir retenter le mot de passe depuis cette adresse (0 = libre)."""
    until = cache.get(_pair_key("pwlock", email, ip))
    if not until:
        return 0
    now = now or timezone.now()
    return max(0, int((until - now).total_seconds()))


def password_register_failure(email: str, ip: str, now: dt.datetime | None = None) -> None:
    now = now or timezone.now()
    count_key = _pair_key("pwfail", email, ip)
    try:
        count = cache.incr(count_key)
    except ValueError:
        cache.set(count_key, 1, PASSWORD_WINDOW_SECONDS)
        count = 1
    threshold = settings.NEXORA_LOCKOUT_THRESHOLD
    if count % threshold == 0:
        rounds = count // threshold
        minutes = min(settings.NEXORA_LOCKOUT_BASE_MINUTES * 2 ** (rounds - 1), settings.NEXORA_LOCKOUT_MAX_MINUTES)
        cache.set(_pair_key("pwlock", email, ip), now + dt.timedelta(minutes=minutes), minutes * 60)


def password_register_success(email: str, ip: str) -> None:
    cache.delete_many([_pair_key("pwfail", email, ip), _pair_key("pwlock", email, ip)])


# ------------------------------------------------------------ TOTP : par IP
def _ip_key(ip: str) -> str:
    return f"nexora:mfaip:{ip}"


def mfa_ip_blocked(ip: str) -> bool:
    return int(cache.get(_ip_key(ip), 0) or 0) >= settings.NEXORA_MFA_IP_MAX_FAILURES


def mfa_ip_register_failure(ip: str) -> None:
    key = _ip_key(ip)
    try:
        cache.incr(key)
    except ValueError:
        cache.set(key, 1, settings.NEXORA_MFA_IP_WINDOW_SECONDS)


# ------------------------------------------------------------ TOTP : par compte
def mfa_register_failure(user, ip: str, now: dt.datetime | None = None) -> None:
    now = now or timezone.now()
    user.mfa_failed_count += 1
    threshold = settings.NEXORA_MFA_MAX_FAILURES
    if user.mfa_failed_count % threshold == 0:
        rounds = user.mfa_failed_count // threshold
        minutes = min(settings.NEXORA_MFA_LOCK_BASE_MINUTES * 2 ** (rounds - 1), settings.NEXORA_MFA_LOCK_MAX_MINUTES)
        user.mfa_locked_until = now + dt.timedelta(minutes=minutes)
        notify_mfa_locked(user, minutes)
    user.save(update_fields=["mfa_failed_count", "mfa_locked_until"])
    mfa_ip_register_failure(ip)


def notify_mfa_locked(user, minutes: int) -> None:
    """Prévient le titulaire du compte qu'un verrou TOTP est posé. Ne révèle rien à un tiers :
    le message part à l'adresse du compte, et indique les deux remèdes (code de secours, mot de passe)."""
    if not cache.add(f"nexora:mfa-alert:{user.pk}", 1, ALERT_INTERVAL_SECONDS):
        return  # déjà prévenu récemment
    body = (
        "Bonjour,\n\n"
        f"Plusieurs codes de double authentification incorrects ont été saisis pour votre compte Nexora Business. "
        f"La vérification par code d'application est suspendue pendant {minutes} minutes.\n\n"
        "Vous pouvez vous connecter avec un de vos codes de secours. Si vous n'êtes pas à l'origine de ces "
        "tentatives, réinitialisez votre mot de passe (lien « Mot de passe oublié ») : cela change le mot de passe "
        "connu d'un tiers éventuel et lève le verrou.\n"
    )
    try:
        send_mail("Nexora Business — tentatives de connexion sur votre compte", body, None, [user.email])
    except Exception:  # noqa: BLE001 - l'alerte ne doit jamais bloquer la réponse à la requête
        logger.exception("Alerte de verrou TOTP non envoyée")


def mfa_register_success(user) -> None:
    if user.mfa_failed_count or user.mfa_locked_until:
        user.mfa_failed_count = 0
        user.mfa_locked_until = None
        user.save(update_fields=["mfa_failed_count", "mfa_locked_until"])


def mfa_reset_by_password_reset(user) -> None:
    """Réinitialisation du mot de passe par e-mail : preuve de contrôle de la boîte, le verrou TOTP est levé.

    Lève aussi la temporisation propre à django-otp (par appareil). Doit être appelée avec le
    contexte utilisateur posé (RLS sur les appareils TOTP)."""
    from django_otp.plugins.otp_totp.models import TOTPDevice

    user.mfa_failed_count = 0
    user.mfa_locked_until = None
    TOTPDevice.objects.filter(user=user).update(throttling_failure_count=0, throttling_failure_timestamp=None)


# ------------------------------------------------------------ codes de secours
def _recovery_hash(code: str) -> str:
    normalized = "".join(ch for ch in code.upper() if ch.isalnum())
    key = settings.SECRET_KEY.encode()
    return hmac.new(key, normalized.encode(), hashlib.sha256).hexdigest()


def normalize_recovery_code(code: str) -> str:
    return "".join(ch for ch in code.upper() if ch.isalnum())


def is_recovery_code_format(code: str) -> bool:
    normalized = normalize_recovery_code(code)
    return len(normalized) == RECOVERY_LENGTH and all(c in RECOVERY_ALPHABET for c in normalized)


def generate_recovery_codes(user) -> list[str]:
    """Remplace tous les codes de l'utilisateur par une nouvelle série. Retourne les codes en clair (une seule fois)."""
    RecoveryCode.objects.filter(user=user).delete()
    plain = []
    for _ in range(settings.NEXORA_RECOVERY_CODES_COUNT):
        raw = "".join(secrets.choice(RECOVERY_ALPHABET) for _ in range(RECOVERY_LENGTH))
        RecoveryCode.objects.create(user=user, code_hash=_recovery_hash(raw))
        plain.append(f"{raw[:4]}-{raw[4:8]}-{raw[8:]}")
    return plain


def consume_recovery_code(user, code: str, now: dt.datetime | None = None) -> bool:
    """Consomme un code de secours valide, une seule fois. Doit être appelé dans une transaction."""
    if not is_recovery_code_format(code):
        return False
    now = now or timezone.now()
    row = (
        RecoveryCode.objects.select_for_update()
        .filter(user=user, code_hash=_recovery_hash(code), used_at__isnull=True)
        .first()
    )
    if row is None:
        return False
    row.used_at = now
    row.save(update_fields=["used_at"])
    return True


def unused_recovery_codes(user) -> int:
    return RecoveryCode.objects.filter(user=user, used_at__isnull=True).count()
