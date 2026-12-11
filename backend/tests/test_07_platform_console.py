"""Série 7 — console Nexora : métadonnées uniquement, aucune donnée commerciale."""

import psycopg
import pytest
from rest_framework.test import APIClient

from .conftest import app_connect, establishments_of, platform_admin

ALLOWED_KEYS = {"id", "name", "status", "created_at", "suspended_at", "user_count", "establishment_count"}


def test_console_lists_metadata_only(two_tenants):
    a, b = two_tenants
    admin = platform_admin()
    r = admin.get("/api/platform/tenants")
    assert r.status_code == 200
    assert {t["id"] for t in r.data["results"]} == {a.tenant_id, b.tenant_id}
    for t in r.data["results"]:
        assert set(t) == ALLOWED_KEYS
    text = r.content.decode()
    for est in establishments_of(a) + establishments_of(b):
        assert est["id"] not in text and est["name"] not in text
    assert a.email not in text and b.email not in text


def test_console_cannot_reach_business_endpoints(two_tenants):
    admin = platform_admin()
    for url in ("/api/tenant/", "/api/tenant/establishments", "/api/tenant/export", "/api/audit/entries"):
        assert admin.get(url).status_code == 403, url


def test_non_admin_cannot_use_console(two_tenants):
    a, b = two_tenants
    assert a.auth().get("/api/platform/tenants").status_code == 403
    assert (
        a.auth().post(f"/api/platform/tenants/{b.tenant_id}/suspend", {"reason": "x"}, format="json").status_code == 403
    )
    assert APIClient().get("/api/platform/tenants").status_code == 401


def test_platform_db_role_has_no_access_to_business_tables(two_tenants):
    with app_connect("platform") as conn:
        for table in ("establishments", "memberships", "users", "otp_totp_totpdevice"):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                conn.execute(f"SELECT * FROM {table} LIMIT 1")
            conn.rollback()
        # Même avec le contexte d'une entreprise, le journal de celle-ci reste invisible.
        a, _ = two_tenants
        conn.execute("SELECT set_config('app.tenant_id', %s, true)", [a.tenant_id])
        assert conn.execute("SELECT count(*) FROM audit_log").fetchone()[0] == 0


def test_platform_actions_are_journaled_in_platform_scope(two_tenants):
    a, _ = two_tenants
    admin = platform_admin()
    admin.post(f"/api/platform/tenants/{a.tenant_id}/suspend", {"reason": "Contrôle"}, format="json")
    with app_connect("platform") as conn:
        rows = conn.execute("SELECT action FROM audit_log").fetchall()
    assert ("platform.tenant_suspended",) in rows
