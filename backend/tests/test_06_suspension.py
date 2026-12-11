"""Série 6 — entreprise suspendue : plus aucune opération, consultation et export réservés au Propriétaire."""

from .conftest import establishments_of, platform_admin, register_owner


def test_suspended_tenant_is_read_only_for_owner():
    a = register_owner()
    est = establishments_of(a)[0]["id"]
    admin = platform_admin()
    r = admin.post(f"/api/platform/tenants/{a.tenant_id}/suspend", {"reason": "Abonnement expiré"}, format="json")
    assert r.status_code == 200 and r.data["status"] == "suspended"

    c = a.auth()
    assert c.get("/api/tenant/").status_code == 200
    assert c.get("/api/tenant/establishments").status_code == 200
    assert c.get("/api/tenant/export").status_code == 200
    assert c.get("/api/audit/entries").status_code == 200
    for resp in (
        c.patch("/api/tenant/", {"name": "Tentative"}, format="json"),
        c.patch(f"/api/tenant/establishments/{est}", {"name": "Tentative"}, format="json"),
        c.put("/api/auth/me/default-establishment", {"establishment_id": est}, format="json"),
    ):
        assert resp.status_code == 403 and resp.data["error"] == "tenant_suspended"
    assert c.get("/api/tenant/").data["name"] == "Boutique A"


def test_suspension_requires_reason_and_is_journaled_on_both_sides():
    a = register_owner()
    admin = platform_admin()
    assert admin.post(f"/api/platform/tenants/{a.tenant_id}/suspend", {}, format="json").status_code == 400
    admin.post(f"/api/platform/tenants/{a.tenant_id}/suspend", {"reason": "Impayé"}, format="json")
    actions = [e["action"] for e in a.auth().get("/api/audit/entries").data["results"]]
    assert "platform.tenant_suspended" in actions


def test_reactivation_restores_normal_use():
    a = register_owner()
    admin = platform_admin()
    admin.post(f"/api/platform/tenants/{a.tenant_id}/suspend", {"reason": "Impayé"}, format="json")
    assert a.auth().patch("/api/tenant/", {"name": "X"}, format="json").status_code == 403
    r = admin.post(f"/api/platform/tenants/{a.tenant_id}/reactivate", format="json")
    assert r.status_code == 200 and r.data["status"] == "active"
    assert a.auth().patch("/api/tenant/", {"name": "Boutique A+"}, format="json").status_code == 200


def test_tenant_cannot_unsuspend_itself_in_database():
    import psycopg
    import pytest

    from .conftest import app_connect

    a = register_owner()
    with app_connect() as conn:
        conn.execute("SELECT set_config('app.tenant_id', %s, true)", [a.tenant_id])
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("UPDATE tenants SET status = 'active'")
