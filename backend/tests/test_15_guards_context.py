"""Série 15 — garde-fou des requêtes hors transaction et nettoyage du contexte d'entreprise."""

import uuid

import pytest
from django.db import connection

from nexora.core.context import (
    TransactionRequiredError,
    current_tenant_id,
    current_user_id,
    set_context,
    tenant_context,
)
from nexora.core.guards import allowed_outside_transaction

from .conftest import register_owner


def run(sql):
    with connection.cursor() as cur:
        cur.execute(sql)
        return cur.fetchall() if cur.description else None


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT 1 FROM establishments",
        "SELECT count(*) FROM tenants",
        "SELECT * FROM users",
        "SELECT 1 FROM establishments, pg_class",  # mélange : une table métier suffit à refuser
        "SELECT * FROM pg_class JOIN users ON true",
        "SELECT set_config('app.tenant_id', 'x', false)",
        "SELECT current_setting('app.tenant_id', true)",
        "SELECT nexora_current_tenant()",
        "SELECT * FROM (SELECT id FROM audit_log) s",
        "INSERT INTO django_migrations (app, name, applied) VALUES ('x', 'y', now())",
        "UPDATE users SET full_name = full_name",
    ],
)
def test_business_queries_outside_a_transaction_are_refused(sql):
    with pytest.raises(TransactionRequiredError):
        run(sql)


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT 1",
        "SELECT count(*) FROM pg_catalog.pg_class",
        "SELECT relname FROM pg_class WHERE relkind = 'r' LIMIT 1",
        "SELECT information_schema.tables.table_name FROM information_schema.tables LIMIT 1",
        "SELECT name FROM django_migrations LIMIT 1",
        "SET TIME ZONE 'UTC'",
        "SHOW server_version",
    ],
)
def test_technical_queries_outside_a_transaction_remain_allowed(sql):
    assert allowed_outside_transaction(sql)
    run(sql)  # ne lève pas


def test_guard_classification_is_exact_not_substring_based():
    assert not allowed_outside_transaction("SELECT 1 FROM establishments")
    assert not allowed_outside_transaction("SELECT 1 FROM tenants WHERE 'pg_' = name")
    assert not allowed_outside_transaction("SELECT current_setting('app.tenant_id')")


def test_failed_context_application_leaves_no_partial_python_context():
    owner = register_owner()
    with tenant_context(owner.tenant_id, owner.user_id):
        assert str(current_tenant_id()) == owner.tenant_id
    # Hors transaction : la pose échoue et ne doit rien laisser dans le contexte Python.
    assert current_tenant_id() is None
    with pytest.raises(TransactionRequiredError):
        set_context(uuid.uuid4(), uuid.uuid4())
    assert current_tenant_id() is None and current_user_id() is None


def test_invalid_identifier_leaves_previous_context_unchanged():
    with pytest.raises((ValueError, TypeError)):
        set_context("pas-un-uuid", None)
    assert current_tenant_id() is None


def test_tenant_context_is_restored_after_an_exception():
    owner = register_owner()
    with pytest.raises(RuntimeError):
        with tenant_context(owner.tenant_id, owner.user_id):
            raise RuntimeError("erreur métier")
    assert current_tenant_id() is None and current_user_id() is None


def test_destructive_fixture_refuses_any_database_but_the_declared_test_database(monkeypatch):
    """Les tests suppriment et recréent une base : seule la base de test déclarée et autorisée l'est."""
    from .conftest import assert_reset_allowed

    monkeypatch.setenv("NEXORA_TEST_ALLOW_RESET", "yes")
    monkeypatch.setenv("NEXORA_TEST_DB_NAME", "nexora_test")
    assert_reset_allowed("nexora_test")
    for other in ("nexora", "postgres", "nexora_prod", "template1"):
        with pytest.raises(RuntimeError):
            assert_reset_allowed(other)
    monkeypatch.setenv("NEXORA_TEST_ALLOW_RESET", "no")
    with pytest.raises(RuntimeError):
        assert_reset_allowed("nexora_test")
