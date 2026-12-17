"""Série 18 — configuration TOTP idempotente, concurrente et bornée dans le temps.

Couvre : deux appels successifs, deux appels concurrents (threads, connexions PostgreSQL distinctes),
le comportement après confirmation (aucun secret renvoyé), après expiration et après abandon,
et les tentatives non autorisées. Aucune protection existante n'est affaiblie.
"""

import threading

import pytest
from django.db import connections
from django_otp.plugins.otp_totp.models import TOTPDevice
from rest_framework.test import APIClient

from nexora.accounts.models import User

from .conftest import PASSWORD, reset_totp_replay, totp_now, travel

IP = "10.9.0.1"


def start_registration(email="setup@exemple.cm"):
    client = APIClient()
    r = client.post(
        "/api/auth/register",
        {
            "company_name": "Setup SARL",
            "establishment_name": "Siège",
            "full_name": "Titulaire Setup",
            "email": email,
            "password": PASSWORD,
            "sectors": ["phones"],
        },
        format="json",
        REMOTE_ADDR=IP,
    )
    assert r.status_code == 201, r.content
    return r.data["mfa_token"], email


def fresh_token(email):
    """Jeton d'étape neuf (5 min de validité), obtenu par connexion comme le ferait l'utilisateur."""
    r = APIClient().post("/api/auth/login", {"email": email, "password": PASSWORD}, format="json", REMOTE_ADDR=IP)
    assert r.status_code == 200, r.content
    return r.data["mfa_token"]


def setup_call(mfa_token, client=None):
    client = client or APIClient()
    return client.post("/api/auth/totp/setup", {"mfa_token": mfa_token}, format="json", REMOTE_ADDR=IP)


def pending_devices(email):
    # Lecture par le rôle de migration : la RLS ne montre les appareils qu'à leur utilisateur.
    return list(TOTPDevice.objects.using("migrator").filter(user__email=email, confirmed=False))


def confirm(mfa_token, code):
    return APIClient().post(
        "/api/auth/totp/confirm", {"mfa_token": mfa_token, "code": code}, format="json", REMOTE_ADDR=IP
    )


# ============================================================ appels répétés
def test_two_successive_setups_return_the_same_pending_secret():
    token, email = start_registration()
    first = setup_call(token)
    second = setup_call(token)
    assert first.status_code == second.status_code == 200
    assert first.data["secret"] == second.data["secret"]
    assert first.data["otpauth_uri"] == second.data["otpauth_uri"]
    assert len(pending_devices(email)) == 1


def test_many_setups_never_create_more_than_one_pending_device():
    token, email = start_registration("many@exemple.cm")
    secrets = {setup_call(token).data["secret"] for _ in range(5)}
    assert len(secrets) == 1
    assert len(pending_devices(email)) == 1


def test_concurrent_setups_are_serialized_into_one_device():
    """Deux requêtes simultanées avec le même jeton : même secret, un seul appareil en attente."""
    token, email = start_registration("concurrent@exemple.cm")
    barrier = threading.Barrier(2)
    results = []
    errors = []

    def worker():
        try:
            barrier.wait(timeout=10)
            results.append(setup_call(token, APIClient()))
        except Exception as exc:  # noqa: BLE001 - remonté au test
            errors.append(repr(exc))
        finally:
            connections.close_all()

    threads = [threading.Thread(target=worker) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)
    assert errors == []
    assert [r.status_code for r in results] == [200, 200]
    assert results[0].data["secret"] == results[1].data["secret"]
    assert len(pending_devices(email)) == 1


def test_pending_setup_is_confirmable_with_the_returned_secret():
    token, _ = start_registration("confirm@exemple.cm")
    setup_call(token)
    secret = setup_call(token).data["secret"]
    assert confirm(token, totp_now(secret)).status_code == 200


# ============================================================ après confirmation
def test_after_confirmation_setup_never_returns_a_secret():
    token, email = start_registration("done@exemple.cm")
    secret = setup_call(token).data["secret"]
    assert confirm(token, totp_now(secret)).status_code == 200
    reset_totp_replay(email)
    r = setup_call(token)
    assert r.status_code == 400 and r.data["error"] == "mfa_already_configured"
    assert "secret" not in r.data and "otpauth_uri" not in r.data and "qr_svg" not in r.data


# ============================================================ expiration et abandon
def test_abandoned_setup_within_the_window_is_resumed_unchanged():
    token, _ = start_registration("abandon@exemple.cm")
    first = setup_call(token).data["secret"]
    with travel(minutes=10):
        resumed = setup_call(fresh_token("abandon@exemple.cm")).data["secret"]
    assert resumed == first


def test_expired_setup_is_replaced_by_a_new_secret():
    token, email = start_registration("expire@exemple.cm")
    old = setup_call(token).data["secret"]
    with travel(minutes=16):
        new = setup_call(fresh_token(email)).data["secret"]
        assert new != old
        assert len(pending_devices(email)) == 1


def test_expired_pending_device_cannot_be_confirmed_and_is_removed():
    token, email = start_registration("stale@exemple.cm")
    old = setup_call(token).data["secret"]
    with travel(minutes=16):
        r = confirm(fresh_token(email), totp_now(old))
        assert r.status_code == 401 and r.data["error"] == "invalid_mfa_token"
        assert pending_devices(email) == []


def test_pending_device_is_confirmable_just_before_expiry():
    token, email = start_registration("fresh@exemple.cm")
    secret = setup_call(token).data["secret"]
    with travel(minutes=14):
        assert confirm(fresh_token(email), totp_now(secret)).status_code == 200


# ============================================================ tentatives non autorisées
def test_setup_without_token_is_refused():
    r = APIClient().post("/api/auth/totp/setup", {}, format="json", REMOTE_ADDR=IP)
    assert r.status_code == 401


def test_setup_with_forged_token_is_refused():
    r = APIClient().post("/api/auth/totp/setup", {"mfa_token": "faux.jeton"}, format="json", REMOTE_ADDR=IP)
    assert r.status_code == 401


def test_verification_stage_token_cannot_be_used_for_setup(owner_confirmed):
    """Un jeton de l'étape « verify » (compte déjà configuré) ne permet ni de relancer la configuration,
    ni de lire un secret."""
    login = APIClient().post(
        "/api/auth/login", {"email": owner_confirmed.email, "password": PASSWORD}, format="json", REMOTE_ADDR=IP
    )
    assert login.status_code == 200 and login.data["mfa_required"] == "verify"
    r = setup_call(login.data["mfa_token"])
    assert r.status_code == 401
    assert "secret" not in r.data


def test_setup_token_cannot_be_used_for_verification():
    token, _ = start_registration("stage2@exemple.cm")
    setup_call(token)
    r = APIClient().post("/api/auth/totp/verify", {"mfa_token": token, "code": "000000"}, format="json", REMOTE_ADDR=IP)
    assert r.status_code == 401


@pytest.fixture
def owner_confirmed():
    from .conftest import register_owner

    return register_owner("Boutique Setup", "owner-setup@exemple.cm", "Akwa")


def test_one_users_setup_token_never_reveals_another_users_secret():
    token_a, email_a = start_registration("alice@exemple.cm")
    token_b, email_b = start_registration("bob@exemple.cm")
    secret_a = setup_call(token_a).data["secret"]
    secret_b = setup_call(token_b).data["secret"]
    assert secret_a != secret_b
    assert setup_call(token_a).data["secret"] == secret_a
    assert pending_devices(email_a)[0].user.email == email_a
    assert pending_devices(email_b)[0].user.email == email_b


def test_setup_for_inactive_user_is_refused():
    token, email = start_registration("inactive@exemple.cm")
    User.objects.using("migrator").filter(email=email).update(is_active=False)
    assert setup_call(token).status_code == 401
    User.objects.using("migrator").filter(email=email).update(is_active=True)
