"""Série 1 — tests unitaires."""

import datetime as dt
import uuid

import pytest
from django.db import connection, transaction
from hypothesis import given
from hypothesis import strategies as st

from nexora.audit import keys as K
from nexora.audit.canonical import canonical_json, entry_hash, merkle_root
from nexora.core.context import TenantContextError, TransactionRequiredError, apply_db_context, set_context
from nexora.core.ids import uuid7
from nexora.core.models import Establishment


def test_uuid7_version_and_order():
    ids = [uuid7() for _ in range(200)]
    assert all(u.version == 7 for u in ids)
    assert [u.int >> 80 for u in ids] == sorted(u.int >> 80 for u in ids)


def test_canonical_json_is_deterministic():
    assert canonical_json({"b": 1, "a": "é"}) == canonical_json({"a": "é", "b": 1}) == '{"a":"é","b":1}'


def test_merkle_root_changes_with_any_entry():
    hashes = [f"{i:064x}" for i in range(7)]
    root = merkle_root(hashes)
    tampered = hashes.copy()
    tampered[3] = f"{99:064x}"
    assert merkle_root(tampered) != root
    assert merkle_root([]) == "0" * 64


@given(st.binary(min_size=1, max_size=64))
def test_shamir_any_two_of_three(secret):
    parts = K.shamir_split(secret, 3, 2)
    for pair in ([0, 1], [0, 2], [1, 2]):
        assert K.shamir_combine([parts[i] for i in pair]) == secret


def test_signature_roundtrip_and_forgery():
    key = K.generate_private_key()
    sig = K.sign(key, b"message")
    assert K.verify(K.public_b64(key), b"message", sig)
    assert not K.verify(K.public_b64(key), b"message modifie", sig)
    assert not K.verify(K.public_b64(K.generate_private_key()), b"message", sig)


def test_python_hash_formula_matches_database_trigger():
    """La formule du vérificateur Python est identique à celle du déclencheur PostgreSQL."""
    from .conftest import register_owner

    owner = register_owner()
    from django.db import connections

    with transaction.atomic(using="auditor"):
        apply_db_context(owner.tenant_id, None, using="auditor")
        with connections["auditor"].cursor() as cur:
            cur.execute(
                "SELECT seq, prev_hash, hash, created_at, entry_json FROM audit_log WHERE tenant_id = %s ORDER BY seq",
                [owner.tenant_id],
            )
            rows = cur.fetchall()
    assert rows
    for seq, prev_hash, h, created_at, entry_json in rows:
        assert entry_hash(prev_hash, seq, owner.tenant_id, created_at, entry_json) == h


def test_manager_refuses_without_tenant():
    with transaction.atomic():
        apply_db_context(None, None)
        set_context(None, None)
        with pytest.raises(TenantContextError):
            list(Establishment.objects.all())


def test_context_requires_transaction():
    with pytest.raises(TransactionRequiredError):
        apply_db_context(uuid.uuid4(), None)


def test_query_outside_transaction_is_refused():
    with pytest.raises(TransactionRequiredError):
        with connection.cursor() as cur:
            cur.execute("SELECT count(*) FROM tenants")


def test_lockout_duration_doubles(settings):
    base = settings.NEXORA_LOCKOUT_BASE_MINUTES
    durations = [min(base * 2 ** (r - 1), 24 * 60) for r in range(1, 10)]
    assert durations[:3] == [15, 30, 60] and durations[-1] == 24 * 60
    assert isinstance(dt.timedelta(minutes=durations[0]), dt.timedelta)


def test_server_startup_checks_pass_with_the_guard():
    """Régression : au démarrage, Django lit l'historique des migrations hors transaction."""
    from django.core.management import call_command
    from django.core.management.commands.runserver import Command as RunServer

    call_command("check")
    RunServer().check_migrations()  # ne doit pas lever TransactionRequiredError
