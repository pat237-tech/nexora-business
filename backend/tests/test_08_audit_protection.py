"""Série 8 — journal des actions protégé.

Les falsifications sont simulées avec le superutilisateur PostgreSQL, qui peut
désactiver les déclencheurs : c'est le cas le plus défavorable. Le but est de
prouver que toute altération est DÉTECTÉE par les contrôles externalisés.
"""

import datetime as dt

import boto3
import psycopg
import pytest
from moto import mock_aws

from nexora.audit import keys as K
from nexora.audit import service as audit
from nexora.audit.canonical import ZERO_HASH, entry_hash
from nexora.audit.checkpoints import checkpoint_all, verify_all, witness_summary
from nexora.audit.store import AlreadyExists, DeletionRefused, FileStore, S3Store
from nexora.core.context import tenant_context

from .conftest import app_connect, register_owner, superuser_connect


@pytest.fixture
def env(tmp_path):
    key = K.generate_private_key()
    registry = K.KeyRegistry(str(tmp_path / "keys.json"))
    registry.add("k1", K.public_b64(key), dt.datetime.now(dt.UTC) - dt.timedelta(minutes=1))
    registry.save()
    store = FileStore(str(tmp_path / "store"))
    owner = register_owner()
    with tenant_context(owner.tenant_id, None):
        for i in range(60):
            audit.record("test.event", tenant_id=owner.tenant_id, after={"i": i})
    return {"key": key, "registry": registry, "store": store, "owner": owner, "tmp": tmp_path}


def kinds(report):
    return {a["type"] for a in report.anomalies}


def anomalies_for(report, scope):
    return [a for a in report.anomalies if a["scope"] == scope]


def rows(scope):
    with superuser_connect() as conn:
        return conn.execute(
            "SELECT id, seq, prev_hash, hash, created_at, entry_json FROM audit_log WHERE tenant_id = %s ORDER BY seq",
            [scope],
        ).fetchall()


def rewrite_chain(scope, from_seq=1):
    """Attaquant privilégié : recalcule toutes les empreintes et la tête pour masquer sa modification."""
    with superuser_connect() as conn:
        conn.execute("SET session_replication_role = replica")
        prev = ZERO_HASH
        for _id, seq, _p, _h, created_at, entry_json in conn.execute(
            "SELECT id, seq, prev_hash, hash, created_at, entry_json FROM audit_log WHERE tenant_id = %s ORDER BY seq",
            [scope],
        ).fetchall():
            h = entry_hash(prev, seq, scope, created_at, entry_json)
            conn.execute("UPDATE audit_log SET prev_hash = %s, hash = %s WHERE id = %s", [prev, h, _id])
            prev = h
        last = conn.execute("SELECT max(seq) FROM audit_log WHERE tenant_id = %s", [scope]).fetchone()[0] or 0
        conn.execute(
            "UPDATE audit_chain_head SET last_seq = %s, last_hash = %s WHERE tenant_id = %s", [last, prev, scope]
        )


# ------------------------------------------------------------ blocages en base
def test_api_offers_no_modification(env):
    c = env["owner"].auth()
    for method in ("post", "put", "patch", "delete"):
        assert getattr(c, method)("/api/audit/entries").status_code == 405


def test_app_cannot_update_delete_or_truncate(env):
    tid = env["owner"].tenant_id
    with app_connect() as conn:
        conn.execute("SELECT set_config('app.tenant_id', %s, true)", [tid])
        for sql in (
            "UPDATE audit_log SET action = 'x'",
            "DELETE FROM audit_log",
            "TRUNCATE audit_log",
            "UPDATE audit_chain_head SET last_seq = 0",
        ):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                conn.execute(sql)
            conn.rollback()
            conn.execute("SELECT set_config('app.tenant_id', %s, true)", [tid])


def test_table_owner_is_blocked_by_triggers(env):
    tid = env["owner"].tenant_id
    with superuser_connect() as conn:
        conn.execute("SET ROLE nexora_owner")
        with conn.transaction():
            conn.execute("SELECT set_config('app.tenant_id', %s, true)", [tid])
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                conn.execute("UPDATE audit_log SET action = 'x' WHERE seq = 1")
        with conn.transaction():
            conn.execute("SELECT set_config('app.tenant_id', %s, true)", [tid])
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                conn.execute("DELETE FROM audit_log WHERE seq = 1")


def test_app_cannot_choose_sequence_or_hash(env):
    tid = env["owner"].tenant_id
    with app_connect() as conn:
        conn.execute("SELECT set_config('app.tenant_id', %s, true)", [tid])
        conn.execute(
            "INSERT INTO audit_log (tenant_id, actor_id, action, entry_json, seq, prev_hash, hash, created_at) "
            "VALUES (%s, NULL, 'x', '{\"action\":\"x\",\"actor_id\":null}', 999999, 'faux', 'faux', '2000-01-01')",
            [tid],
        )
        seq, h = conn.execute("SELECT seq, hash FROM audit_log ORDER BY seq DESC LIMIT 1").fetchone()
        conn.commit()
    assert seq != 999999 and h != "faux"


# ------------------------------------------------------- vérification externe
def test_clean_journal_verifies(env):
    checkpoint_all(env["store"], env["key"], "k1")
    report = verify_all(env["store"], env["registry"])
    assert report.ok, report.anomalies
    assert report.scopes[env["owner"].tenant_id]["not_yet_checkpointed"] == 0


def test_single_modified_entry_is_detected(env):
    checkpoint_all(env["store"], env["key"], "k1")
    tid = env["owner"].tenant_id
    with superuser_connect() as conn:
        conn.execute("SET session_replication_role = replica")
        conn.execute(
            "UPDATE audit_log SET entry_json = replace(entry_json, '\"i\":10', '\"i\":11') "
            "WHERE tenant_id = %s AND entry_json LIKE '%%\"i\":10%%'",
            [tid],
        )
    report = verify_all(env["store"], env["registry"])
    assert {"hash_mismatch", "db_differs_from_checkpoint"} <= kinds(report)


def test_fifty_entries_rewritten_with_recomputed_chain_is_detected(env):
    checkpoint_all(env["store"], env["key"], "k1")
    tid = env["owner"].tenant_id
    with superuser_connect() as conn:
        conn.execute("SET session_replication_role = replica")
        changed = conn.execute(
            "UPDATE audit_log SET entry_json = replace(entry_json, '\"i\":', '\"i_modifie\":') "
            "WHERE tenant_id = %s AND action = 'test.event' AND seq IN (SELECT seq FROM audit_log "
            "WHERE tenant_id = %s AND action = 'test.event' ORDER BY seq LIMIT 50) RETURNING seq",
            [tid, tid],
        ).fetchall()
    assert len(changed) == 50
    first_changed = min(r[0] for r in changed)
    rewrite_chain(tid)
    report = verify_all(env["store"], env["registry"])
    found = anomalies_for(report, tid)
    # La chaîne en base est redevenue cohérente : seule la comparaison externe trahit la falsification.
    assert "hash_mismatch" not in kinds(report) and "broken_link" not in kinds(report)
    diff = next(a for a in found if a["type"] == "db_differs_from_checkpoint")
    assert diff["seq_from"] == first_changed  # la falsification est localisée à son début
    assert int(diff["detail"].split()[0]) >= 50  # le recalcul de la chaîne touche aussi les entrées suivantes


def test_deleted_last_entries_are_detected(env):
    checkpoint_all(env["store"], env["key"], "k1")
    tid = env["owner"].tenant_id
    with superuser_connect() as conn:
        conn.execute("SET session_replication_role = replica")
        conn.execute(
            "DELETE FROM audit_log WHERE tenant_id = %s AND seq > (SELECT max(seq) - 10 FROM audit_log "
            "WHERE tenant_id = %s)",
            [tid, tid],
        )
    rewrite_chain(tid)
    report = verify_all(env["store"], env["registry"])
    assert {"entries_missing", "db_differs_from_checkpoint"} & kinds(report)


def test_table_emptied_and_rebuilt_is_detected(env):
    checkpoint_all(env["store"], env["key"], "k1")
    tid = env["owner"].tenant_id
    with superuser_connect() as conn:
        conn.execute("SET session_replication_role = replica")
        conn.execute("DELETE FROM audit_log WHERE tenant_id = %s", [tid])
        conn.execute("DELETE FROM audit_chain_head WHERE tenant_id = %s", [tid])
    with tenant_context(tid, None):
        for i in range(5):
            audit.record("test.reconstruit", tenant_id=tid, after={"i": i})
    report = verify_all(env["store"], env["registry"])
    assert "db_differs_from_checkpoint" in kinds(report) or "entries_missing" in kinds(report)


def test_uncovered_window_is_reported(env):
    checkpoint_all(env["store"], env["key"], "k1")
    tid = env["owner"].tenant_id
    with tenant_context(tid, None):
        audit.record("test.apres", tenant_id=tid)
    report = verify_all(env["store"], env["registry"])
    assert report.ok and report.scopes[tid]["not_yet_checkpointed"] == 1


# --------------------------------------------------------------- signatures
def test_forged_checkpoint_without_key_is_rejected(env):
    checkpoint_all(env["store"], env["key"], "k1")
    tid = env["owner"].tenant_id
    with tenant_context(tid, None):
        audit.record("test.apres", tenant_id=tid)
    checkpoint_all(env["store"], K.generate_private_key(), "k1")  # clé de l'attaquant, même identifiant
    report = verify_all(env["store"], env["registry"])
    assert "checkpoint_signature_invalid" in kinds(report)


def test_unknown_key_is_rejected(env):
    checkpoint_all(env["store"], K.generate_private_key(), "k-inconnue")
    assert "checkpoint_key_invalid" in kinds(verify_all(env["store"], env["registry"]))


def test_file_store_refuses_overwrite_and_deletion(env):
    checkpoint_all(env["store"], env["key"], "k1")
    key = env["store"].list(f"checkpoints/{env['owner'].tenant_id}/")[0]
    with pytest.raises(AlreadyExists):
        env["store"].put_once(key, b"{}")
    with pytest.raises(DeletionRefused):
        env["store"].delete(key)


@mock_aws
def test_locked_s3_store_refuses_deletion_and_overwrite(env):
    client = boto3.client("s3", region_name="us-east-1")
    client.create_bucket(Bucket="nexora-audit", ObjectLockEnabledForBucket=True)
    store = S3Store("nexora-audit", retention_days=30, client=client)
    checkpoint_all(store, env["key"], "k1")
    key = store.list(f"checkpoints/{env['owner'].tenant_id}/")[0]
    with pytest.raises(AlreadyExists):
        store.put_once(key, b"{}")
    with pytest.raises(DeletionRefused):
        store.delete(key)
    assert verify_all(store, env["registry"]).ok


# ------------------------------------------------ perte et vol de la clé
def test_key_loss_recovery_from_two_of_three_shares(env):
    parts = K.shamir_split(K.private_seed(env["key"]), 3, 2)
    restored = K.key_from_seed(K.shamir_combine([parts[2], parts[0]]))
    assert K.public_b64(restored) == env["registry"].get("k1")["public_key"]


def test_key_loss_with_rotation_keeps_history_verifiable(env):
    tid = env["owner"].tenant_id
    checkpoint_all(env["store"], env["key"], "k1")
    # Clé k1 perdue, parts introuvables : nouvelle clé k2, point de contrôle de transition.
    new_key = K.generate_private_key()
    env["registry"].add("k2", K.public_b64(new_key), dt.datetime.now(dt.UTC) - dt.timedelta(seconds=1))
    env["registry"].revoke("k1", dt.datetime.now(dt.UTC))
    env["registry"].save()
    with tenant_context(tid, None):
        audit.record("test.apres_rotation", tenant_id=tid)
    docs = [d for d in checkpoint_all(env["store"], new_key, "k2") if d["scope"] == tid]
    assert docs[0]["transition_from_kid"] == "k1" and docs[0]["prev_checkpoint_sha256"]
    report = verify_all(env["store"], env["registry"])
    assert report.ok, report.anomalies  # anciens points vérifiés avec la clé publique k1


def test_checkpoint_signed_after_revocation_is_rejected(env):
    env["registry"].revoke("k1", dt.datetime.now(dt.UTC) - dt.timedelta(seconds=1))
    env["registry"].save()
    checkpoint_all(env["store"], env["key"], "k1")  # voleur utilisant la clé révoquée
    assert "checkpoint_key_invalid" in kinds(verify_all(env["store"], env["registry"]))


def test_witness_summary_changes_with_new_checkpoints(env):
    checkpoint_all(env["store"], env["key"], "k1")
    first = witness_summary(env["store"])
    with tenant_context(env["owner"].tenant_id, None):
        audit.record("test.apres", tenant_id=env["owner"].tenant_id)
    checkpoint_all(env["store"], env["key"], "k1")
    assert witness_summary(env["store"])["global_sha256"] != first["global_sha256"]


def test_db_hash_chain_is_consistent_for_every_tenant(env):
    for _id, seq, prev, h, created_at, entry_json in rows(env["owner"].tenant_id):
        assert entry_hash(prev, seq, env["owner"].tenant_id, created_at, entry_json) == h
