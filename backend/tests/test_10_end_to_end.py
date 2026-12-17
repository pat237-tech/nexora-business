"""Série 10 — parcours complets, par l'API (le parcours dans le navigateur est dans frontend/e2e)."""

from django.core import mail
from rest_framework.test import APIClient

from nexora.accounts.models import Membership, Role, User
from nexora.core.context import tenant_context

from .conftest import PASSWORD, login, register_owner, reset_totp_replay, totp_now


def test_full_owner_journey():
    # 1. Inscription et double authentification.
    owner = register_owner("Téléphones Akwa", "proprio@exemple.cm", "Boutique Akwa")
    c = owner.auth()
    me = c.get("/api/auth/me").data
    assert me["email"] == "proprio@exemple.cm" and me["memberships"][0]["role"] == "owner"
    # 2. Paramètres de l'entreprise.
    r = c.patch("/api/tenant/", {"niu": "M012345678901X", "sectors": ["phones", "electronics"]}, format="json")
    assert r.status_code == 200 and r.data["niu"] == "M012345678901X"
    # 3. Déconnexion puis reconnexion avec le second facteur.
    assert owner.client.post("/api/auth/logout").status_code == 204
    client, access = login(owner.email, owner.secret)
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {access}")
    assert client.get("/api/tenant/").data["name"] == "Téléphones Akwa"
    # 4. Mot de passe oublié, puis connexion avec le nouveau.
    APIClient().post("/api/auth/password/forgot", {"email": owner.email}, format="json")
    link = next(x for x in mail.outbox[-1].body.splitlines() if "uid=" in x)
    params = dict(p.split("=", 1) for p in link.split("?", 1)[1].split("&"))
    assert (
        APIClient()
        .post("/api/auth/password/reset", {**params, "password": "Autre-mot-de-passe-2027"}, format="json")
        .status_code
        == 200
    )
    reset_totp_replay(owner.email)
    c2 = APIClient()
    r = c2.post("/api/auth/login", {"email": owner.email, "password": "Autre-mot-de-passe-2027"}, format="json")
    v = c2.post(
        "/api/auth/totp/verify", {"mfa_token": r.data["mfa_token"], "code": totp_now(owner.secret)}, format="json"
    )
    assert v.status_code == 200
    # 5. Le journal retrace tout le parcours.
    c2.credentials(HTTP_AUTHORIZATION=f"Bearer {v.data['access']}")
    actions = {e["action"] for e in c2.get("/api/audit/entries?limit=500").data["results"]}
    assert {
        "tenant.created",
        "auth.mfa_enabled",
        "tenant.updated",
        "auth.logout",
        "auth.password_reset_requested",
        "auth.password_reset_completed",
        "auth.login_succeeded",
    } <= actions


def test_user_member_of_two_tenants_switches_between_them():
    a = register_owner("Entreprise A", "a@exemple.cm", "A1")
    b = register_owner("Entreprise B", "b@exemple.cm", "B1")
    from django.db import transaction

    with transaction.atomic():
        user_a = User.objects.get(email="a@exemple.cm")
    # Ajout d'un membre à une entreprise déjà peuplée : interdit à l'application (RLS), réservé à la
    # migration ici. Les invitations (phase 2) passeront par une fonction à droits dédiés.
    with transaction.atomic(using="migrator"), tenant_context(b.tenant_id, None, using="migrator"):
        Membership.objects.using("migrator").create(user=user_a, role=Role.ACCOUNTANT)
    client, access = login(a.email, a.secret)
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {access}")
    me = client.get("/api/auth/me").data
    assert {m["tenant_name"] for m in me["memberships"]} == {"Entreprise A", "Entreprise B"}
    assert client.get("/api/tenant/").data["name"] == "Entreprise A"
    r = client.post("/api/auth/switch-tenant", {"tenant_id": b.tenant_id}, format="json")
    assert r.status_code == 200
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {r.data['access']}")
    assert client.get("/api/tenant/").data["name"] == "Entreprise B"
    assert [e["name"] for e in client.get("/api/tenant/establishments").data["results"]] == ["B1"]
    # Le rôle Comptable ne donne pas accès à l'export (réservé au Propriétaire).
    assert client.get("/api/tenant/export").status_code == 403


def test_health_and_schema():
    c = APIClient()
    assert c.get("/api/health").data == {"status": "ok"}
    assert c.get("/api/schema").status_code == 200
    assert PASSWORD  # constante partagée
