"""Émission et révocation des jetons de session."""

from django.conf import settings
from django.core import signing
from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken
from rest_framework_simplejwt.tokens import RefreshToken

from nexora.core.context import set_context

MFA_SALT = "nexora.accounts.mfa"


def issue_tokens(user, tenant_id=None) -> dict:
    """Jetons émis uniquement après la double authentification.

    Le contexte utilisateur est posé d'abord : les jetons de renouvellement sont protégés
    par RLS (chaque utilisateur ne voit que les siens)."""
    set_context(None, user.id)
    refresh = RefreshToken.for_user(user)
    refresh["mfa"] = True
    refresh["tid"] = str(tenant_id) if tenant_id else None
    refresh["pwd"] = password_stamp(user)
    refresh["pla"] = bool(user.is_platform_admin)
    return {"refresh": str(refresh), "access": str(refresh.access_token)}


def password_stamp(user) -> str | None:
    """Empreinte temporelle du mot de passe (microseconde) : tout changement invalide les jetons."""
    return user.password_changed_at.isoformat(timespec="microseconds") if user.password_changed_at else None


def revoke_all_for_user(user) -> int:
    """Révoque toutes les sessions d'un utilisateur (changement de mot de passe, vol de jeton)."""
    set_context(None, user.id)
    count = 0
    for token in OutstandingToken.objects.filter(user=user):
        _, created = BlacklistedToken.objects.get_or_create(token=token)
        count += int(created)
    return count


def make_mfa_token(user, stage: str) -> str:
    return signing.dumps({"uid": str(user.pk), "stage": stage}, salt=MFA_SALT)


def read_mfa_token(token: str) -> dict | None:
    try:
        return signing.loads(token, salt=MFA_SALT, max_age=settings.NEXORA_MFA_TOKEN_SECONDS)
    except signing.BadSignature:
        return None


def set_refresh_cookie(response, refresh: str) -> None:
    cfg = settings.NEXORA_REFRESH_COOKIE
    response.set_cookie(
        cfg["name"],
        refresh,
        max_age=int(settings.SIMPLE_JWT["REFRESH_TOKEN_LIFETIME"].total_seconds()),
        path=cfg["path"],
        secure=cfg["secure"],
        httponly=True,
        samesite=cfg["samesite"],
    )


def clear_refresh_cookie(response) -> None:
    cfg = settings.NEXORA_REFRESH_COOKIE
    response.delete_cookie(cfg["name"], path=cfg["path"], samesite=cfg["samesite"])
