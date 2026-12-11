"""Série 5 — sécurité de la connexion."""

import datetime as dt

from django.core import mail
from django.db import transaction
from django.utils import timezone
from rest_framework.test import APIClient

from nexora.accounts.models import User

from .conftest import PASSWORD, login, register_owner, reset_totp_replay, totp_now, travel


def test_weak_passwords_are_refused():
    c = APIClient()
    for pwd in ["court1", "1234567890123", "motdepasse", "proprietaire-test"]:
        r = c.post(
            "/api/auth/register",
            {
                "company_name": "X",
                "establishment_name": "Y",
                "full_name": "Proprietaire Test",
                "email": "x@exemple.cm",
                "password": pwd,
            },
            format="json",
        )
        assert r.status_code == 400, pwd


def test_password_is_hashed_with_argon2():
    register_owner()
    with transaction.atomic():
        user = User.objects.get(email="a@exemple.cm")
    assert user.password.startswith("argon2$") and PASSWORD not in user.password


def test_no_session_without_second_factor():
    register_owner()
    c = APIClient()
    r = c.post("/api/auth/login", {"email": "a@exemple.cm", "password": PASSWORD}, format="json")
    assert r.status_code == 200
    assert "access" not in r.data and r.data["mfa_required"] == "verify"
    assert "nexora_refresh" not in c.cookies
    bad = c.post("/api/auth/totp/verify", {"mfa_token": r.data["mfa_token"], "code": "000000"}, format="json")
    assert bad.status_code == 401
    assert c.get("/api/tenant/").status_code == 401


def test_mfa_token_cannot_be_forged_or_reused_for_setup():
    owner = register_owner()
    c = APIClient()
    r = c.post("/api/auth/totp/verify", {"mfa_token": "faux.jeton", "code": totp_now(owner.secret)}, format="json")
    assert r.status_code == 401
    r = c.post("/api/auth/login", {"email": owner.email, "password": PASSWORD}, format="json")
    # Un jeton « vérification » ne permet pas de reconfigurer la double authentification.
    s = c.post("/api/auth/totp/setup", {"mfa_token": r.data["mfa_token"]}, format="json")
    assert s.status_code == 401


def test_lockout_after_five_failures_and_generic_message():
    owner = register_owner()
    c = APIClient()
    for _ in range(5):
        r = c.post("/api/auth/login", {"email": owner.email, "password": "mauvais-mot-de-passe"}, format="json")
        assert r.status_code == 401
    r = c.post("/api/auth/login", {"email": owner.email, "password": PASSWORD}, format="json")
    assert r.status_code == 401  # bon mot de passe, mais compte verrouillé
    unknown = c.post("/api/auth/login", {"email": "inconnu@exemple.cm", "password": "x"}, format="json")
    assert unknown.data == r.data  # même réponse : pas de fuite sur l'existence du compte
    with transaction.atomic():
        user = User.objects.get(email=owner.email)
    assert user.locked_until is not None and user.locked_until > timezone.now() + dt.timedelta(minutes=14)
    with travel(minutes=16):
        r = c.post("/api/auth/login", {"email": owner.email, "password": PASSWORD}, format="json")
        assert r.status_code == 200


def test_expired_access_token_is_refused():
    owner = register_owner()
    with travel(minutes=16):
        assert owner.auth().get("/api/tenant/").status_code == 401


def test_refresh_rotation_and_reuse_detection():
    owner = register_owner()
    c = owner.client
    first_cookie = c.cookies["nexora_refresh"].value
    r1 = c.post("/api/auth/token/refresh")
    assert r1.status_code == 200 and "access" in r1.data
    # Vol simulé : un tiers rejoue l'ancien jeton de renouvellement.
    thief = APIClient()
    thief.cookies["nexora_refresh"] = first_cookie
    r2 = thief.post("/api/auth/token/refresh")
    assert r2.status_code == 401 and r2.data["error"] == "token_reuse"
    # Toutes les sessions sont fermées, y compris celle du propriétaire légitime.
    assert c.post("/api/auth/token/refresh").status_code == 401


def test_logout_revokes_refresh():
    owner = register_owner()
    c = owner.client
    cookie = c.cookies["nexora_refresh"].value
    assert c.post("/api/auth/logout").status_code == 204
    replay = APIClient()
    replay.cookies["nexora_refresh"] = cookie
    assert replay.post("/api/auth/token/refresh").status_code == 401
    assert c.post("/api/auth/token/refresh").status_code == 401


def test_password_reset_flow_revokes_sessions():
    owner = register_owner()
    c = APIClient()
    r = c.post("/api/auth/password/forgot", {"email": owner.email}, format="json")
    assert r.status_code == 202 and len(mail.outbox) == 1
    r_unknown = c.post("/api/auth/password/forgot", {"email": "inconnu@exemple.cm"}, format="json")
    assert r_unknown.status_code == 202 and r_unknown.data == r.data and len(mail.outbox) == 1
    link = next(line for line in mail.outbox[0].body.splitlines() if "reinitialisation" in line)
    params = dict(p.split("=", 1) for p in link.split("?", 1)[1].split("&"))
    new_pwd = "Nouveau-mot-de-passe-2026"
    weak = c.post("/api/auth/password/reset", {**params, "password": "123"}, format="json")
    assert weak.status_code == 400
    ok = c.post("/api/auth/password/reset", {**params, "password": new_pwd}, format="json")
    assert ok.status_code == 200
    again = c.post("/api/auth/password/reset", {**params, "password": new_pwd + "x"}, format="json")
    assert again.status_code == 400  # lien à usage unique
    assert owner.client.post("/api/auth/token/refresh").status_code == 401  # anciennes sessions fermées
    assert owner.auth().get("/api/tenant/").status_code == 401  # ancien jeton d'accès refusé
    reset_totp_replay(owner.email)
    r = c.post("/api/auth/login", {"email": owner.email, "password": new_pwd}, format="json")
    assert r.status_code == 200


def test_login_rate_limit_per_client():
    from rest_framework.throttling import ScopedRateThrottle

    original = ScopedRateThrottle.THROTTLE_RATES
    ScopedRateThrottle.THROTTLE_RATES = {**original, "login": "3/min"}
    try:
        c = APIClient()
        codes = [
            c.post("/api/auth/login", {"email": "x@exemple.cm", "password": "y"}, format="json").status_code
            for _ in range(5)
        ]
        assert codes[:3] == [401, 401, 401] and codes[-1] == 429
    finally:
        ScopedRateThrottle.THROTTLE_RATES = original


def test_login_events_are_journaled():
    owner = register_owner()
    APIClient().post("/api/auth/login", {"email": owner.email, "password": "faux"}, format="json")
    login(owner.email, owner.secret)
    actions = [e["action"] for e in owner.auth().get("/api/audit/entries").data["results"]]
    assert "auth.login_failed" in actions and "auth.login_succeeded" in actions
