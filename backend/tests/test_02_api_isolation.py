"""Série 2 — isolation par les API : tentatives d'accès direct aux données d'une autre entreprise."""

import jwt
import pytest
from django.conf import settings
from rest_framework.test import APIClient

from .conftest import establishments_of


@pytest.fixture
def ab(two_tenants):
    a, b = two_tenants
    return a, b, establishments_of(a)[0]["id"], establishments_of(b)[0]["id"]


def test_lists_only_show_own_data(ab):
    a, b, est_a, est_b = ab
    assert [e["id"] for e in establishments_of(a)] == [est_a]
    assert [e["id"] for e in establishments_of(b)] == [est_b]


def test_direct_read_of_other_tenant_object(ab):
    a, _, _, est_b = ab
    r = a.auth().get(f"/api/tenant/establishments/{est_b}")
    assert r.status_code == 404


def test_direct_update_of_other_tenant_object(ab):
    a, b, _, est_b = ab
    r = a.auth().patch(f"/api/tenant/establishments/{est_b}", {"name": "Piraté"}, format="json")
    assert r.status_code == 404
    assert next(e for e in establishments_of(b) if e["id"] == est_b)["name"] == "Bonamoussadi"


def test_direct_delete_is_never_possible(ab):
    a, _, est_a, est_b = ab
    assert a.auth().delete(f"/api/tenant/establishments/{est_b}").status_code in (404, 405)
    assert a.auth().delete(f"/api/tenant/establishments/{est_a}").status_code == 405


def test_cross_reference_in_write_is_refused(ab):
    a, _, est_a, est_b = ab
    r = a.auth().put("/api/auth/me/default-establishment", {"establishment_id": est_b}, format="json")
    assert r.status_code == 404
    r = a.auth().put("/api/auth/me/default-establishment", {"establishment_id": est_a}, format="json")
    assert r.status_code == 200


def test_tenant_header_and_body_are_ignored(ab):
    a, b, _, _ = ab
    c = a.auth()
    r = c.get("/api/tenant/", HTTP_X_TENANT_ID=b.tenant_id)
    assert r.data["id"] == a.tenant_id
    r = c.patch("/api/tenant/", {"name": "Nouveau nom", "id": b.tenant_id, "tenant_id": b.tenant_id}, format="json")
    assert r.status_code == 200 and r.data["id"] == a.tenant_id
    assert b.auth().get("/api/tenant/").data["name"] == "Quincaillerie B"


def test_switch_to_foreign_tenant_is_refused(ab):
    a, b, _, _ = ab
    r = a.auth().post("/api/auth/switch-tenant", {"tenant_id": b.tenant_id}, format="json")
    assert r.status_code == 403


def test_forged_token_with_other_tenant(ab):
    """Jeton correctement signé mais portant l'entreprise B : l'appartenance est revérifiée."""
    a, b, _, _ = ab
    payload = jwt.decode(a.access, settings.SIMPLE_JWT["SIGNING_KEY"], algorithms=["HS256"])
    payload["tid"] = b.tenant_id
    forged = jwt.encode(payload, settings.SIMPLE_JWT["SIGNING_KEY"], algorithm="HS256")
    c = APIClient()
    c.credentials(HTTP_AUTHORIZATION=f"Bearer {forged}")
    assert c.get("/api/tenant/").status_code == 403
    assert c.get("/api/tenant/establishments").status_code == 403


def test_tampered_token_signature(ab):
    a, b, _, _ = ab
    payload = jwt.decode(a.access, options={"verify_signature": False})
    payload["tid"] = b.tenant_id
    tampered = jwt.encode(payload, "cle-inconnue-de-l-attaquant-0123456789abcdef", algorithm="HS256")
    c = APIClient()
    c.credentials(HTTP_AUTHORIZATION=f"Bearer {tampered}")
    assert c.get("/api/tenant/").status_code == 401


def test_token_without_mfa_claim_is_refused(ab):
    a, _, _, _ = ab
    payload = jwt.decode(a.access, settings.SIMPLE_JWT["SIGNING_KEY"], algorithms=["HS256"])
    payload["mfa"] = False
    token = jwt.encode(payload, settings.SIMPLE_JWT["SIGNING_KEY"], algorithm="HS256")
    c = APIClient()
    c.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
    assert c.get("/api/tenant/").status_code == 401


def test_id_enumeration_reveals_nothing(ab):
    a, _, _, est_b = ab
    import uuid

    random_ids = [str(uuid.uuid4()) for _ in range(5)]
    codes = {a.auth().get(f"/api/tenant/establishments/{i}").status_code for i in [*random_ids, est_b, "pas-un-uuid"]}
    assert codes == {404}  # un objet d'une autre entreprise est indiscernable d'un objet inexistant


def test_export_and_audit_contain_only_own_data(ab):
    a, b, _, est_b = ab
    export = a.auth().get("/api/tenant/export")
    assert export.status_code == 200
    text = export.content.decode()
    assert b.tenant_id not in text and est_b not in text and b.email not in text
    entries = a.auth().get("/api/audit/entries").data["results"]
    assert entries and all(b.tenant_id not in str(e) for e in entries)


def test_unauthenticated_access_is_refused(ab):
    c = APIClient()
    for url in (
        "/api/tenant/",
        "/api/tenant/establishments",
        "/api/tenant/export",
        "/api/audit/entries",
        "/api/platform/tenants",
    ):
        assert c.get(url).status_code == 401, url
