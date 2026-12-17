"""Série 12 — durcissement de l'authentification : verrous, double authentification, codes de secours.

Chaque scénario est exécuté contre PostgreSQL réel (RLS active) et l'API complète.
Les adresses IP sont simulées avec REMOTE_ADDR, la seule source de confiance par défaut.
"""

import datetime as dt

from django.core import mail
from rest_framework.test import APIClient

from nexora.accounts import security
from nexora.accounts.models import RecoveryCode, User

from .conftest import PASSWORD, register_owner, reset_totp_replay, totp_now, travel

IP1 = "10.0.0.1"
IP2 = "10.0.0.2"
WRONG_CODE = "000000"


def post(client, url, data, ip=IP1, **headers):
    return client.post(url, data, format="json", REMOTE_ADDR=ip, **headers)


def password_step(owner, ip=IP1, password=PASSWORD):
    return post(APIClient(), "/api/auth/login", {"email": owner.email, "password": password}, ip)


def mfa_verify(mfa_token, code, ip=IP1, **headers):
    return post(APIClient(), "/api/auth/totp/verify", {"mfa_token": mfa_token, "code": code}, ip, **headers)


def wrong_password_attempt(email, ip=IP1):
    return post(APIClient(), "/api/auth/login", {"email": email, "password": "mauvais-mot-de-passe-2026"}, ip)


def fail_totp(owner, times, ip=IP1):
    """Échoue `times` fois le code TOTP, depuis une connexion au mot de passe correct."""
    token = password_step(owner, ip).data["mfa_token"]
    last = None
    for _ in range(times):
        last = mfa_verify(token, WRONG_CODE, ip)
    return last


def fresh_code(owner):
    """Code TOTP courant, sans l'anti-rejeu : le code de l'inscription ou d'un test précédent
    peut appartenir à la même fenêtre de 30 s et serait refusé à juste titre."""
    reset_totp_replay(owner.email)
    return totp_now(owner.secret)


# ============================================================ verrou du mot de passe (par couple)
def test_password_lock_applies_to_the_attacking_address_only():
    owner = register_owner()
    for _ in range(5):
        assert wrong_password_attempt(owner.email, IP1).status_code == 401
    locked = password_step(owner, IP1)
    assert locked.status_code == 401 and "Retry-After" in locked
    # Un autre réseau n'est pas bloqué : pas de déni de service à distance sur le compte.
    assert password_step(owner, IP2).status_code == 200


def test_password_lock_expires_after_its_duration():
    owner = register_owner()
    for _ in range(5):
        wrong_password_attempt(owner.email, IP1)
    assert password_step(owner, IP1).status_code == 401
    with travel(minutes=16):
        assert password_step(owner, IP1).status_code == 200


def test_locked_response_is_identical_for_unknown_accounts():
    """Un compte inconnu et un compte existant donnent la même réponse : pas d'énumération."""
    owner = register_owner()
    for _ in range(5):
        wrong_password_attempt(owner.email, IP1)
        wrong_password_attempt("inconnu@exemple.cm", IP1)
    known = password_step(owner, IP1)
    unknown = post(APIClient(), "/api/auth/login", {"email": "inconnu@exemple.cm", "password": PASSWORD}, IP1)
    assert known.status_code == unknown.status_code == 401
    assert known.data == unknown.data
    assert known["Retry-After"] and unknown["Retry-After"]


def test_successful_password_resets_the_pair_counter():
    owner = register_owner()
    for _ in range(4):
        wrong_password_attempt(owner.email, IP1)
    assert password_step(owner, IP1).status_code == 200
    for _ in range(4):
        wrong_password_attempt(owner.email, IP1)
    assert password_step(owner, IP1).status_code == 200  # 4 + 4 échecs ne font pas un verrou


def test_password_lock_duration_is_capped():
    owner = register_owner()
    now = dt.datetime.now(dt.UTC)
    for _ in range(60):  # de nombreux paliers successifs
        security.password_register_failure(owner.email, IP1, now)
    assert 0 < security.password_lock_seconds(owner.email, IP1, now) <= 60 * 60


# ============================================================ double authentification (TOTP)
def test_five_wrong_codes_lock_the_totp_step_for_the_account():
    owner = register_owner()
    last = fail_totp(owner, 5)
    assert last.status_code == 429 and last.data["error"] == "mfa_locked"
    token = password_step(owner, IP2).data["mfa_token"]  # autre réseau : le verrou TOTP reste global au compte
    assert mfa_verify(token, totp_now(owner.secret), IP2).status_code == 429


def test_correct_password_does_not_reset_the_mfa_counter():
    owner = register_owner()
    fail_totp(owner, 4)
    # Un nouveau mot de passe correct ne doit pas remettre le compteur à zéro.
    token = password_step(owner, IP1).data["mfa_token"]
    # Le 5e échec (4 avant, plus celui-ci) déclenche le verrou : il faut bien 5 échecs, pas 1 de plus.
    assert mfa_verify(token, WRONG_CODE, IP1).status_code == 429


def test_successful_totp_resets_the_counter():
    owner = register_owner()
    fail_totp(owner, 3)
    token = password_step(owner, IP1).data["mfa_token"]
    assert mfa_verify(token, fresh_code(owner), IP1).status_code == 200
    # Après un succès, le compteur repart de zéro : 4 échecs ne verrouillent pas encore (5e = verrou).
    last = fail_totp(owner, 4)
    assert last.status_code == 401
    token = password_step(owner, IP1).data["mfa_token"]
    assert mfa_verify(token, WRONG_CODE, IP1).status_code == 429


def test_totp_lock_expires_and_resets_on_success():
    owner = register_owner()
    fail_totp(owner, 5)
    with travel(minutes=6):
        token = password_step(owner, IP1).data["mfa_token"]
        assert mfa_verify(token, totp_now(owner.secret), IP1).status_code == 200
    with transaction_user(owner) as user:
        assert user.mfa_failed_count == 0 and user.mfa_locked_until is None


def test_totp_lock_escalation_is_capped_at_sixty_minutes():
    owner = register_owner()
    with transaction_user(owner) as user:
        now = dt.datetime.now(dt.UTC)
        for _ in range(40):
            security.mfa_register_failure(user, IP1, now)
        assert user.mfa_locked_until - now <= dt.timedelta(minutes=60)


def test_totp_code_cannot_be_replayed():
    owner = register_owner()
    code = fresh_code(owner)
    token = password_step(owner, IP1).data["mfa_token"]
    assert mfa_verify(token, code, IP1).status_code == 200
    token = password_step(owner, IP1).data["mfa_token"]  # sans réinitialiser l'anti-rejeu
    assert mfa_verify(token, code, IP1).status_code == 401


def test_ip_limit_blocks_every_account_from_one_address_but_not_others():
    owners = [register_owner(f"Entreprise {i}", f"u{i}@exemple.cm", f"Site {i}") for i in range(9)]
    for owner in owners[:8]:  # 8 comptes × 4 échecs : chaque compte reste sous son seuil de verrou
        fail_totp(owner, 4, ip=IP1)
    # Le compteur de l'adresse atteint 30 : les tentatives suivantes sont refusées avant toute vérification.
    last = fail_totp(owners[8], 1, ip=IP1)
    assert last.status_code == 429 and last.data["error"] == "too_many_attempts"
    token = password_step(owners[8], IP1).data["mfa_token"]
    blocked = mfa_verify(token, totp_now(owners[8].secret), IP1)
    assert blocked.status_code == 429 and blocked.data["error"] == "too_many_attempts"
    # Une autre adresse n'est pas touchée par le compteur de la première.
    token = password_step(owners[8], IP2).data["mfa_token"]
    assert mfa_verify(token, fresh_code(owners[8]), IP2).status_code == 200


def test_spoofed_forwarded_for_does_not_bypass_the_password_lock():
    owner = register_owner()
    for i in range(5):
        post(
            APIClient(),
            "/api/auth/login",
            {"email": owner.email, "password": "mauvais"},
            IP1,
            HTTP_X_FORWARDED_FOR=f"203.0.113.{i}",
        )
    r = post(
        APIClient(),
        "/api/auth/login",
        {"email": owner.email, "password": PASSWORD},
        IP1,
        HTTP_X_FORWARDED_FOR="198.51.100.77",
    )
    assert r.status_code == 401 and "Retry-After" in r


def test_failed_mfa_attempts_are_journaled_with_method():
    owner = register_owner()
    fail_totp(owner, 2)
    actions = [e["action"] for e in owner.auth().get("/api/audit/entries?limit=500").data["results"]]
    assert actions.count("auth.mfa_failed") >= 2


# ============================================================ codes de secours
def test_recovery_codes_are_issued_once_and_stored_hashed():
    owner = register_owner()
    assert len(owner.recovery_codes) == 10
    assert all(len(c) == 14 and c.count("-") == 2 for c in owner.recovery_codes)
    with transaction_user(owner, migrator=True) as _:
        rows = list(RecoveryCode.objects.using("migrator").values_list("code_hash", flat=True))
    assert len(rows) == 10 and all(len(h) == 64 for h in rows)
    assert not any(code.replace("-", "") in rows for code in owner.recovery_codes)


def test_recovery_code_bypasses_totp_lock_and_is_single_use():
    owner = register_owner()
    fail_totp(owner, 5)  # verrou TOTP actif
    code = owner.recovery_codes[0]
    token = password_step(owner, IP1).data["mfa_token"]
    first = mfa_verify(token, code, IP1)
    assert first.status_code == 200 and first.data["access"]
    token = password_step(owner, IP1).data["mfa_token"]
    assert mfa_verify(token, code, IP1).status_code == 401  # usage unique


def test_recovery_code_accepts_lowercase_and_no_dashes():
    owner = register_owner()
    raw = owner.recovery_codes[1].replace("-", "").lower()
    token = password_step(owner, IP1).data["mfa_token"]
    assert mfa_verify(token, raw, IP1).status_code == 200


def test_recovery_code_of_another_account_is_refused():
    a = register_owner("Boutique A", "a@exemple.cm", "Akwa")
    b = register_owner("Boutique B", "b@exemple.cm", "Bonamoussadi")
    token = password_step(b, IP1).data["mfa_token"]
    assert mfa_verify(token, a.recovery_codes[0], IP1).status_code == 401


def test_regenerating_codes_requires_a_current_totp_and_invalidates_old_codes():
    owner = register_owner()
    client = owner.auth()
    refused = post(client, "/api/auth/totp/recovery-codes", {"code": WRONG_CODE})
    assert refused.status_code == 401
    accepted = post(client, "/api/auth/totp/recovery-codes", {"code": fresh_code(owner)})
    assert accepted.status_code == 200 and len(accepted.data["recovery_codes"]) == 10
    token = password_step(owner, IP1).data["mfa_token"]
    assert mfa_verify(token, owner.recovery_codes[0], IP1).status_code == 401  # ancienne série révoquée
    token = password_step(owner, IP1).data["mfa_token"]
    assert mfa_verify(token, accepted.data["recovery_codes"][0], IP1).status_code == 200


def test_password_reset_lifts_the_totp_lock():
    owner = register_owner()
    fail_totp(owner, 5)
    APIClient().post("/api/auth/password/forgot", {"email": owner.email}, format="json")
    link = next(x for x in mail.outbox[-1].body.splitlines() if "uid=" in x)
    params = dict(p.split("=", 1) for p in link.split("?", 1)[1].split("&"))
    new_password = "Nouveau-mot-de-passe-2027"
    assert (
        APIClient().post("/api/auth/password/reset", {**params, "password": new_password}, format="json").status_code
        == 200
    )
    token = password_step(owner, IP1, password=new_password).data["mfa_token"]
    assert mfa_verify(token, fresh_code(owner), IP1).status_code == 200


# ============================================================ utilitaires de test
class transaction_user:  # noqa: N801 - gestionnaire de contexte de test
    """Charge l'utilisateur d'un propriétaire, dans une transaction (lecture hors requête)."""

    def __init__(self, owner, migrator=False):
        self.owner = owner
        self.migrator = migrator

    def __enter__(self):
        from django.db import transaction

        self.ctx = transaction.atomic(using="migrator" if self.migrator else "default")
        self.ctx.__enter__()
        manager = User.objects.db_manager("migrator" if self.migrator else "default")
        return manager.get(email=self.owner.email)

    def __exit__(self, *exc):
        return self.ctx.__exit__(*exc)


# ============================================================ alerte au titulaire et remèdes
def test_totp_lock_alerts_the_owner_and_rate_limits_the_alert():
    owner = register_owner()
    mail.outbox.clear()
    fail_totp(owner, 5)
    alerts = [m for m in mail.outbox if m.to == [owner.email]]
    assert len(alerts) == 1 and "tentatives" in alerts[0].subject and "code d'application" in alerts[0].body
    with travel(minutes=6):
        fail_totp(owner, 5)  # second verrou, dans la fenêtre de six heures
    assert len([m for m in mail.outbox if m.to == [owner.email]]) == 1


def test_owner_is_never_locked_out_for_good_recovery_codes_or_password_reset_remain():
    """Un verrou TOTP ne bloque ni le code de secours, ni la réinitialisation par e-mail."""
    owner = register_owner()
    fail_totp(owner, 5)
    token = password_step(owner, IP2).data["mfa_token"]
    assert mfa_verify(token, owner.recovery_codes[2], IP2).status_code == 200
    APIClient().post("/api/auth/password/forgot", {"email": owner.email}, format="json")
    assert any("mot de passe" in m.subject for m in mail.outbox)


def test_lock_duration_is_bounded_so_an_attacker_cannot_hold_the_account_for_long():
    owner = register_owner()
    with transaction_user(owner) as user:
        now = dt.datetime.now(dt.UTC)
        for _ in range(200):
            security.mfa_register_failure(user, IP1, now)
        assert user.mfa_locked_until - now <= dt.timedelta(minutes=60)
