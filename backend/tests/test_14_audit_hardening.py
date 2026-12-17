"""Série 14 — durcissement du journal : points de contrôle invalides, clés, adresses IP.

Les points de contrôle sont falsifiés directement sur le disque (le stockage de test est
celui de l'application). Certains sont re-signés avec la vraie clé, pour prouver que la
vérification détecte l'incohérence elle-même et non seulement une signature fausse.
"""

import datetime as dt
import json

import pytest
from rest_framework.test import APIRequestFactory

from nexora.audit import keys as K
from nexora.audit import service as audit
from nexora.audit.canonical import canonical_json
from nexora.audit.checkpoints import checkpoint_all, verify_all
from nexora.audit.store import FileStore
from nexora.core.context import tenant_context
from nexora.core.net import client_ip

from .conftest import register_owner


@pytest.fixture
def env(tmp_path):
    key = K.generate_private_key()
    registry = K.KeyRegistry(str(tmp_path / "keys.json"))
    registry.add("k1", K.public_b64(key), dt.datetime.now(dt.UTC) - dt.timedelta(minutes=1))
    registry.save()
    store = FileStore(str(tmp_path / "store"))
    owner = register_owner()
    with tenant_context(owner.tenant_id, None):
        for i in range(12):
            audit.record("test.event", tenant_id=owner.tenant_id, after={"i": i})
    checkpoint_all(store, key, "k1")
    return {"key": key, "registry": registry, "store": store, "tid": owner.tenant_id, "tmp": tmp_path}


def checkpoint_file(env):
    files = sorted((env["store"].root / "checkpoints" / env["tid"]).glob("*.json"))
    assert files, "aucun point de contrôle créé"
    path = files[-1]
    # Le stockage de test écrit en lecture seule (comme en production) : on lève l'attribut pour simuler
    # une altération faite par quelqu'un qui contourne le système.
    path.chmod(0o666)
    return path


def anomaly_types(env):
    report = verify_all(env["store"], env["registry"])
    return report, {a["type"] for a in report.anomalies if a["scope"] == env["tid"]}


def resign(env, path, mutate):
    """Modifie le contenu d'un point de contrôle puis le RE-SIGNE avec la vraie clé."""
    cp = json.loads(path.read_text(encoding="utf-8"))
    doc = cp["doc"]
    mutate(doc)
    cp["sig"] = K.sign(env["key"], canonical_json(doc).encode("utf-8"))
    path.write_text(canonical_json(cp), encoding="utf-8")


def test_clean_checkpoints_verify(env):
    report, kinds = anomaly_types(env)
    assert report.ok and not kinds


def test_unreadable_checkpoint_is_reported_not_crashing(env):
    checkpoint_file(env).write_text("{ceci n'est pas du JSON", encoding="utf-8")
    report, kinds = anomaly_types(env)
    assert "checkpoint_unreadable" in kinds and not report.ok


def test_checkpoint_missing_fields_is_reported(env):
    path = checkpoint_file(env)
    cp = json.loads(path.read_text(encoding="utf-8"))
    del cp["doc"]["entries"]
    path.write_text(json.dumps(cp), encoding="utf-8")
    _, kinds = anomaly_types(env)
    assert "checkpoint_unreadable" in kinds


def test_checkpoint_renamed_to_another_range_is_detected(env):
    path = checkpoint_file(env)
    renamed = path.with_name("000000000999.json")
    path.rename(renamed)
    _, kinds = anomaly_types(env)
    assert "checkpoint_name_mismatch" in kinds


def test_checkpoint_of_another_scope_is_detected(env):
    path = checkpoint_file(env)
    resign(env, path, lambda doc: doc.update(scope="00000000-0000-0000-0000-000000000000"))
    _, kinds = anomaly_types(env)
    assert "checkpoint_scope_mismatch" in kinds


def test_range_inconsistent_with_entries_is_detected_even_when_resigned(env):
    path = checkpoint_file(env)
    resign(env, path, lambda doc: doc.update(entries=doc["entries"][:-1]))
    _, kinds = anomaly_types(env)
    assert "checkpoint_range_invalid" in kinds


def test_tampered_content_without_resigning_is_a_signature_failure(env):
    path = checkpoint_file(env)
    cp = json.loads(path.read_text(encoding="utf-8"))
    cp["doc"]["merkle_root"] = "0" * 64  # contenu modifié, signature inchangée (dates intactes)
    path.write_text(canonical_json(cp), encoding="utf-8")
    _, kinds = anomaly_types(env)
    assert "checkpoint_signature_invalid" in kinds


def test_signature_by_unknown_key_is_rejected(env):
    path = checkpoint_file(env)
    cp = json.loads(path.read_text(encoding="utf-8"))
    doc = cp["doc"]
    doc["kid"] = "k-inconnue"
    cp["sig"] = K.sign(env["key"], canonical_json(doc).encode("utf-8"))
    path.write_text(canonical_json(cp), encoding="utf-8")
    _, kinds = anomaly_types(env)
    assert "checkpoint_key_invalid" in kinds


def test_empty_signature_is_rejected(env):
    path = checkpoint_file(env)
    cp = json.loads(path.read_text(encoding="utf-8"))
    cp["sig"] = ""
    path.write_text(canonical_json(cp), encoding="utf-8")
    _, kinds = anomaly_types(env)
    assert "checkpoint_signature_invalid" in kinds


# ------------------------------------------------------------------ clés
def test_private_key_refused_inside_backup_repositories():
    key = K.generate_private_key()
    for forbidden in (
        "/var/lib/pgbackrest/keys/audit.pem",
        "/var/lib/pgbackrest-offline/x.pem",
        "/var/lib/postgresql/18/docker/audit.pem",
    ):
        with pytest.raises(K.KeyError_):
            K.save_private_key(key, forbidden)


def test_location_check_does_not_block_unrelated_paths(tmp_path):
    K.check_key_location(str(tmp_path / "keys" / "audit.pem"))  # ne lève pas
    with pytest.raises(K.KeyError_):
        K.check_key_location("/var/lib/pgbackrest")


def test_key_restore_rebuilds_the_same_key_from_two_shares(env):
    parts = K.shamir_split(K.private_seed(env["key"]), 3, 2)
    assert (
        K.public_b64(K.key_from_seed(K.shamir_combine([parts[0], parts[2]]))) == env["registry"].get("k1")["public_key"]
    )


def test_a_single_share_does_not_rebuild_the_key(env):
    parts = K.shamir_split(K.private_seed(env["key"]), 3, 2)
    wrong = K.key_from_seed(K.shamir_combine([parts[0]]))
    assert K.public_b64(wrong) != env["registry"].get("k1")["public_key"]


def test_duplicate_shares_are_refused_explicitly(env):
    parts = K.shamir_split(K.private_seed(env["key"]), 3, 2)
    with pytest.raises(ValueError):
        K.shamir_combine([parts[0], parts[0]])


def test_registry_refuses_reused_key_identifier(env):
    with pytest.raises(K.KeyError_):
        env["registry"].add("k1", K.public_b64(K.generate_private_key()), dt.datetime.now(dt.UTC))


def test_revoked_key_checkpoints_after_revocation_are_refused(env):
    env["registry"].revoke("k1", dt.datetime.now(dt.UTC) - dt.timedelta(seconds=1))
    _, kinds = anomaly_types(env)
    assert "checkpoint_key_invalid" in kinds


# ------------------------------------------------------------------ adresse client
def test_client_ip_ignores_forwarded_for_without_trusted_proxy(settings):
    settings.NEXORA_TRUSTED_PROXIES = 0
    req = APIRequestFactory().get("/", REMOTE_ADDR="10.1.1.1", HTTP_X_FORWARDED_FOR="1.2.3.4")
    assert client_ip(req) == "10.1.1.1"


def test_client_ip_uses_the_entry_added_by_the_trusted_proxy(settings):
    settings.NEXORA_TRUSTED_PROXIES = 1
    req = APIRequestFactory().get("/", REMOTE_ADDR="10.1.1.1", HTTP_X_FORWARDED_FOR="9.9.9.9, 5.6.7.8")
    assert client_ip(req) == "5.6.7.8"  # le client peut écrire 9.9.9.9, pas l'entrée du proxy


def test_client_ip_falls_back_when_chain_is_shorter_than_trusted_count(settings):
    settings.NEXORA_TRUSTED_PROXIES = 2
    req = APIRequestFactory().get("/", REMOTE_ADDR="10.1.1.1", HTTP_X_FORWARDED_FOR="5.6.7.8")
    assert client_ip(req) == "10.1.1.1"


def test_audit_records_the_real_client_address(settings):
    from .conftest import superuser_connect

    settings.NEXORA_TRUSTED_PROXIES = 0
    owner = register_owner()
    with tenant_context(owner.tenant_id, None):
        audit.record(
            "test.ip",
            tenant_id=owner.tenant_id,
            request=APIRequestFactory().get("/", REMOTE_ADDR="10.2.2.2", HTTP_X_FORWARDED_FOR="6.6.6.6"),
        )
    with superuser_connect() as conn:
        payload = conn.execute("SELECT entry_json FROM audit_log WHERE action = 'test.ip'").fetchone()[0]
    assert '"ip":"10.2.2.2"' in payload and "6.6.6.6" not in payload


def test_key_procedure_end_to_end_through_the_management_commands(tmp_path, settings, monkeypatch):
    """Génération (audit_keygen), perte de la clé, reconstitution à partir de deux parts (audit_key_restore),
    refus de parts en double : le chemin exact de la procédure documentée, avec les commandes réelles."""
    import io
    import re

    from django.core.management import call_command
    from django.core.management.base import CommandError

    audit_cfg = {**settings.NEXORA_AUDIT, "KEY_REGISTRY_FILE": str(tmp_path / "registry.json")}
    monkeypatch.setattr(settings, "NEXORA_AUDIT", audit_cfg)
    key_path = tmp_path / "signing.pem"
    out = io.StringIO()
    call_command("audit_keygen", kid="kt-proc", key_file=str(key_path), split=True, stdout=out)
    shares = re.findall(r"^\s+(\d-[0-9a-f]+)\s*$", out.getvalue(), re.M)
    assert len(shares) == 3
    original = K.load_private_key(str(key_path))
    key_path.rename(tmp_path / "signing.pem.perdue")  # la clé privée est perdue
    monkeypatch.setattr("sys.stdin", io.StringIO(f"{shares[0]}\n{shares[2]}\n"))
    call_command("audit_key_restore", kid="kt-proc", key_file=str(tmp_path / "restauree.pem"))
    assert K.public_b64(K.load_private_key(str(tmp_path / "restauree.pem"))) == K.public_b64(original)
    monkeypatch.setattr("sys.stdin", io.StringIO(f"{shares[0]}\n{shares[0]}\n"))
    with pytest.raises(CommandError):
        call_command("audit_key_restore", kid="kt-proc", key_file=str(tmp_path / "refusee.pem"))
    assert not (tmp_path / "refusee.pem").exists()
