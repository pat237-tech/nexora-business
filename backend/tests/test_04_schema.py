"""Série 4 — contrôle du schéma : chaque table métier est protégée, aucun contournement possible."""

import re
from pathlib import Path

import psycopg
import pytest

from .conftest import app_connect, register_owner, superuser_connect

TENANT_TABLES_EXTRA = {"tenants"}  # protégée par son identifiant (id), pas par tenant_id
ALLOWED_SECURITY_DEFINER = {"audit_log_chain"}
NEXORA_ROLES = ("nexora_owner", "nexora_migrate", "nexora_app", "nexora_platform", "nexora_auditor")


def _tenant_tables(conn):
    rows = conn.execute(
        "SELECT DISTINCT table_name FROM information_schema.columns "
        "WHERE table_schema = 'public' AND column_name = 'tenant_id'"
    ).fetchall()
    return {r[0] for r in rows} | TENANT_TABLES_EXTRA


def test_every_tenant_table_has_rls_force_and_policy():
    with superuser_connect() as conn:
        problems = []
        for table in sorted(_tenant_tables(conn)):
            rls, force = conn.execute(
                "SELECT relrowsecurity, relforcerowsecurity FROM pg_class WHERE oid = %s::regclass", [table]
            ).fetchone()
            policies = conn.execute("SELECT count(*) FROM pg_policies WHERE tablename = %s", [table]).fetchone()[0]
            if not (rls and force and policies):
                problems.append((table, rls, force, policies))
        assert problems == []


def test_no_nexora_role_can_bypass_rls():
    with superuser_connect() as conn:
        rows = conn.execute(
            "SELECT rolname FROM pg_roles WHERE (rolbypassrls OR rolsuper) AND rolname = ANY(%s)", [list(NEXORA_ROLES)]
        ).fetchall()
        assert rows == []
        owner_login = conn.execute("SELECT rolcanlogin FROM pg_roles WHERE rolname = 'nexora_owner'").fetchone()[0]
        assert owner_login is False


def test_app_role_owns_nothing_and_has_no_dangerous_privileges():
    with superuser_connect() as conn:
        owned = conn.execute(
            "SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
            "WHERE n.nspname = 'public' AND pg_get_userbyid(c.relowner) = 'nexora_app'"
        ).fetchone()[0]
        assert owned == 0
        bad = conn.execute(
            "SELECT table_name, privilege_type FROM information_schema.role_table_grants "
            "WHERE grantee = 'nexora_app' AND privilege_type IN ('TRUNCATE', 'TRIGGER', 'REFERENCES')"
        ).fetchall()
        assert bad == []


def test_truncate_by_app_is_refused():
    register_owner()
    with app_connect() as conn:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("TRUNCATE establishments")


def test_owner_is_filtered_thanks_to_force():
    """FORCE ROW LEVEL SECURITY : même le propriétaire des tables ne voit rien sans contexte."""
    a = register_owner()
    with superuser_connect() as conn:
        conn.execute("SET ROLE nexora_owner")
        assert conn.execute("SELECT count(*) FROM establishments").fetchone()[0] == 0
        with conn.transaction():
            conn.execute("SELECT set_config('app.tenant_id', %s, true)", [a.tenant_id])
            assert conn.execute("SELECT count(*) FROM establishments").fetchone()[0] == 1
        # Migration de données sans contexte : aucune ligne touchée.
        assert conn.execute("UPDATE establishments SET name = 'x'").rowcount == 0


def test_views_use_security_invoker():
    with superuser_connect() as conn:
        bad = conn.execute(
            "SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
            "WHERE n.nspname = 'public' AND c.relkind = 'v' "
            "AND NOT coalesce('security_invoker=true' = ANY(c.reloptions), false)"
        ).fetchall()
        assert bad == []


def test_security_definer_functions_are_whitelisted():
    with superuser_connect() as conn:
        rows = conn.execute(
            "SELECT p.proname, pg_get_userbyid(p.proowner) FROM pg_proc p "
            "JOIN pg_namespace n ON n.oid = p.pronamespace "
            "WHERE n.nspname = 'public' AND p.prosecdef"
        ).fetchall()
        assert {r[0] for r in rows} <= ALLOWED_SECURITY_DEFINER
        supers = conn.execute("SELECT rolname FROM pg_roles WHERE rolsuper").fetchall()
        assert not any(owner in {s[0] for s in supers} for _, owner in rows)


def test_disabling_rls_is_detected_and_logged():
    with superuser_connect() as conn:
        before = conn.execute("SELECT count(*) FROM security_ddl_log").fetchone()[0]
        conn.execute("SET ROLE nexora_owner")
        conn.execute("ALTER TABLE establishments NO FORCE ROW LEVEL SECURITY")
        conn.execute("ALTER TABLE establishments FORCE ROW LEVEL SECURITY")
        conn.execute("RESET ROLE")
        after = conn.execute("SELECT count(*) FROM security_ddl_log").fetchone()[0]
        assert after == before + 1  # seul l'affaiblissement est signalé, pas la remise en place
        who, as_role, query = conn.execute(
            "SELECT session_user_name, current_user_name, query FROM security_ddl_log ORDER BY id DESC LIMIT 1"
        ).fetchone()
        assert "NO FORCE" in query and as_role == "nexora_owner"


def test_app_cannot_disable_rls():
    with app_connect() as conn:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("ALTER TABLE establishments DISABLE ROW LEVEL SECURITY")


FORBIDDEN_IN_MIGRATIONS = re.compile(
    r"(DISABLE\s+ROW\s+LEVEL\s+SECURITY|NO\s+FORCE\s+ROW\s+LEVEL\s+SECURITY|BYPASSRLS(?!\s*;)|"
    r"GRANT\s+TRUNCATE|SECURITY\s+DEFINER)",
    re.I,
)


def test_migrations_lint():
    """Analyse des migrations : aucune instruction qui affaiblit la RLS (hors liste blanche relue)."""
    root = Path(__file__).resolve().parents[1] / "nexora"
    offenders = []
    for path in root.rglob("migrations/*.py"):
        # Seules les instructions comptent : les commentaires SQL (lignes « -- ») sont ignorés.
        code = "\n".join(
            line for line in path.read_text(encoding="utf-8").splitlines() if not line.lstrip().startswith("--")
        )
        for m in FORBIDDEN_IN_MIGRATIONS.finditer(code):
            if m.group(0).upper().startswith("SECURITY") and path.name == "0002_protection.py":
                continue  # audit_log_chain : seule fonction SECURITY DEFINER autorisée
            offenders.append(f"{path.name}: {m.group(0)}")
    assert offenders == []


def test_deliberately_unprotected_table_is_caught():
    """Une table métier ajoutée sans FORCE fait échouer le contrôle."""
    with superuser_connect() as conn:
        conn.execute("SET ROLE nexora_owner")
        conn.execute("CREATE TABLE zz_test_unprotected (id int, tenant_id uuid)")
        conn.execute("RESET ROLE")
        try:
            with pytest.raises(AssertionError):
                test_every_tenant_table_has_rls_force_and_policy()
        finally:
            conn.execute("DROP TABLE zz_test_unprotected")
