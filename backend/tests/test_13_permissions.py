"""Série 13 — permissions SQL réelles de chaque rôle PostgreSQL (moindre privilège).

Chaque assertion exécute une requête avec le rôle concerné sur PostgreSQL 18. Une permission
n'est considérée comme vérifiée que si la requête échoue (ou réussit) comme attendu.
"""

import psycopg
import pytest

from .conftest import app_connect, register_owner, superuser_connect

# Tables publiques connues et leur classement. Toute nouvelle table doit être ajoutée ici
# avec sa justification : c'est ce qui force la revue des droits à chaque migration.
APP_TABLE_RIGHTS = {
    "audit_chain_head": "",  # aucun droit : écrite par le déclencheur seulement
    "audit_log": "INSERT,SELECT",
    "auth_group": "",
    "auth_group_permissions": "",
    "auth_permission": "SELECT",
    "django_content_type": "SELECT",
    "django_migrations": "SELECT",
    "establishments": "INSERT,SELECT,UPDATE",
    "memberships": "INSERT,SELECT",
    "mfa_recovery_code": "DELETE,INSERT,SELECT,UPDATE",
    "otp_totp_totpdevice": "DELETE,INSERT,SELECT,UPDATE",
    "security_ddl_log": "",
    "security_session_log": "",
    "tenants": "INSERT,SELECT",
    "token_blacklist_blacklistedtoken": "INSERT,SELECT",
    "token_blacklist_outstandingtoken": "INSERT,SELECT",
    "users": "INSERT,SELECT,UPDATE",
}


def set_ctx(conn, tenant_id=None, user_id=None):
    conn.execute(
        "SELECT set_config('app.tenant_id', %s, true), set_config('app.user_id', %s, true)",
        [str(tenant_id or ""), str(user_id or "")],
    )


@pytest.fixture
def owners():
    a = register_owner("Boutique A", "a@exemple.cm", "Akwa")
    b = register_owner("Boutique B", "b@exemple.cm", "Bonamoussadi")
    return a, b


# ============================================================ rôle applicatif : inventaire
def test_every_public_table_is_classified():
    """Aucune table n'échappe à la revue : une table non listée fait échouer ce test."""
    with superuser_connect() as conn:
        tables = {r[0] for r in conn.execute("SELECT tablename FROM pg_tables WHERE schemaname = 'public'").fetchall()}
    assert tables == set(APP_TABLE_RIGHTS), f"tables non classées : {tables ^ set(APP_TABLE_RIGHTS)}"


def test_app_role_rights_match_the_classification():
    with superuser_connect() as conn:
        rows = conn.execute(
            "SELECT table_name, string_agg(privilege_type, ',' ORDER BY privilege_type) "
            "FROM information_schema.role_table_grants WHERE grantee = 'nexora_app' AND table_schema = 'public' "
            "GROUP BY table_name"
        ).fetchall()
    actual = {name: privs for name, privs in rows}
    for table, expected in APP_TABLE_RIGHTS.items():
        assert actual.get(table, "") == expected, f"{table}: attendu {expected!r}, obtenu {actual.get(table, '')!r}"


def test_app_role_has_no_default_privileges():
    """Une future table ne doit pas être accessible à nexora_app sans grant explicite."""
    with superuser_connect() as conn:
        rows = conn.execute(
            "SELECT count(*) FROM pg_default_acl d JOIN pg_roles r ON r.oid = d.defaclrole "
            "WHERE r.rolname = 'nexora_owner' AND d.defaclacl::text LIKE '%nexora_app=%'"
        ).fetchone()[0]
    assert rows == 0


def test_users_guard_trigger_is_installed_and_enabled():
    with superuser_connect() as conn:
        enabled = conn.execute(
            "SELECT tgenabled FROM pg_trigger WHERE tgname = 'users_guard' AND NOT tgisinternal"
        ).fetchone()
    assert enabled is not None and enabled[0] == "O"


# ============================================================ secrets TOTP et codes de secours
def test_app_reads_only_its_own_totp_device(owners):
    a, b = owners
    with app_connect() as conn:
        set_ctx(conn, a.tenant_id, a.user_id)
        own = conn.execute("SELECT count(*) FROM otp_totp_totpdevice").fetchone()[0]
        others = conn.execute(
            "SELECT count(*) FROM otp_totp_totpdevice WHERE user_id = %s", [str(b.user_id)]
        ).fetchone()[0]
    assert own == 1 and others == 0


def test_app_cannot_insert_a_totp_device_for_another_user(owners):
    a, b = owners
    with app_connect() as conn:
        set_ctx(conn, a.tenant_id, a.user_id)
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute(
                "INSERT INTO otp_totp_totpdevice (user_id, name, confirmed, key, step, t0, digits, tolerance, drift, "
                "last_t, throttling_failure_count, throttling_failure_timestamp, created_at) "
                "VALUES (%s, 'intrus', true, '00', 30, 0, 6, 1, 0, -1, 0, NULL, now())",
                [str(b.user_id)],
            )


def test_app_cannot_read_other_users_recovery_codes(owners):
    a, b = owners
    with app_connect() as conn:
        set_ctx(conn, a.tenant_id, a.user_id)
        own = conn.execute("SELECT count(*) FROM mfa_recovery_code").fetchone()[0]
        others = conn.execute("SELECT count(*) FROM mfa_recovery_code WHERE user_id = %s", [str(b.user_id)]).fetchone()[
            0
        ]
    assert own == 10 and others == 0


def test_app_cannot_read_refresh_tokens_of_other_users(owners):
    a, b = owners
    with app_connect() as conn:
        set_ctx(conn, a.tenant_id, a.user_id)
        others = conn.execute(
            "SELECT count(*) FROM token_blacklist_outstandingtoken WHERE user_id = %s", [str(b.user_id)]
        ).fetchone()[0]
        own = conn.execute("SELECT count(*) FROM token_blacklist_outstandingtoken").fetchone()[0]
    assert others == 0 and own >= 1


def test_app_cannot_modify_or_delete_refresh_tokens(owners):
    a, _ = owners
    with app_connect() as conn:
        set_ctx(conn, a.tenant_id, a.user_id)
        for sql in (
            "UPDATE token_blacklist_outstandingtoken SET token = 'x'",
            "DELETE FROM token_blacklist_outstandingtoken",
            "DELETE FROM token_blacklist_blacklistedtoken",
        ):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                conn.execute(sql)
            conn.rollback()
            set_ctx(conn, a.tenant_id, a.user_id)


def test_app_cannot_read_totp_secrets_without_user_context():
    with app_connect() as conn:
        assert conn.execute("SELECT count(*) FROM otp_totp_totpdevice").fetchone()[0] == 0
        assert conn.execute("SELECT count(*) FROM mfa_recovery_code").fetchone()[0] == 0


# ============================================================ comptes et élévation de privilèges
def test_app_cannot_grant_platform_admin_by_update(owners):
    a, _ = owners
    with app_connect() as conn:
        set_ctx(conn, a.tenant_id, a.user_id)
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("UPDATE users SET is_platform_admin = true WHERE id = %s", [str(a.user_id)])


def test_app_cannot_create_platform_admin_by_insert():
    with app_connect() as conn:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute(
                "INSERT INTO users (id, email, full_name, password, is_active, is_platform_admin, failed_login_count, "
                "mfa_failed_count, created_at, password_changed_at) "
                "VALUES (gen_random_uuid(), 'pirate@exemple.cm', 'Pirate', '!', true, true, 0, 0, now(), now())"
            )


def test_app_cannot_delete_users_or_touch_migration_history():
    with app_connect() as conn:
        for sql in (
            "DELETE FROM users",
            "UPDATE django_migrations SET applied = now()",
            "DELETE FROM django_migrations",
            "DELETE FROM auth_permission",
            "UPDATE django_content_type SET model = model",
        ):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                conn.execute(sql)
            conn.rollback()


def test_app_can_read_migration_history_but_not_write_it():
    with app_connect() as conn:
        assert conn.execute("SELECT count(*) FROM django_migrations").fetchone()[0] > 0


def test_app_cannot_read_security_logs():
    with app_connect() as conn:
        for sql in ("SELECT count(*) FROM security_ddl_log", "SELECT count(*) FROM security_session_log"):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                conn.execute(sql)
            conn.rollback()


# ============================================================ appartenances (memberships)
def test_member_cannot_escalate_own_role(owners):
    a, _ = owners
    with app_connect() as conn:
        set_ctx(conn, a.tenant_id, a.user_id)
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("UPDATE memberships SET role = 'admin' WHERE user_id = %s", [str(a.user_id)])


def test_member_cannot_add_a_membership_to_a_populated_tenant(owners):
    a, b = owners
    with app_connect() as conn:
        set_ctx(conn, a.tenant_id, a.user_id)
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute(
                "INSERT INTO memberships (id, tenant_id, user_id, role, is_active, created_at) "
                "VALUES (gen_random_uuid(), %s, %s, 'owner', true, now())",
                [str(a.tenant_id), str(b.user_id)],
            )


def test_member_cannot_change_another_members_default_establishment(owners):
    a, b = owners
    with app_connect() as conn:
        set_ctx(conn, b.tenant_id, a.user_id)  # contexte d'une autre entreprise : aucune ligne visible
        assert conn.execute("UPDATE memberships SET default_establishment_id = NULL").rowcount == 0


def test_member_can_change_only_its_own_default_establishment(owners):
    a, _ = owners
    with app_connect() as conn:
        set_ctx(conn, a.tenant_id, a.user_id)
        est = conn.execute("SELECT id FROM establishments").fetchone()[0]
        assert (
            conn.execute(
                "UPDATE memberships SET default_establishment_id = %s WHERE user_id = %s", [str(est), str(a.user_id)]
            ).rowcount
            == 1
        )
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("UPDATE memberships SET is_active = false WHERE user_id = %s", [str(a.user_id)])


def test_member_cannot_delete_membership_or_establishment(owners):
    a, _ = owners
    with app_connect() as conn:
        set_ctx(conn, a.tenant_id, a.user_id)
        for sql in ("DELETE FROM memberships", "DELETE FROM establishments"):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                conn.execute(sql)
            conn.rollback()
            set_ctx(conn, a.tenant_id, a.user_id)


# ============================================================ entreprise (tenants)
def test_app_cannot_change_tenant_status_directly(owners):
    a, _ = owners
    with app_connect() as conn:
        set_ctx(conn, a.tenant_id, a.user_id)
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("UPDATE tenants SET status = 'active', suspended_at = NULL")


def test_app_can_update_tenant_name_only(owners):
    a, _ = owners
    with app_connect() as conn:
        set_ctx(conn, a.tenant_id, a.user_id)
        assert conn.execute("UPDATE tenants SET name = 'Boutique A renommée'").rowcount == 1
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("UPDATE tenants SET currency = 'EUR'")
        conn.rollback()
        set_ctx(conn, a.tenant_id, a.user_id)
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("UPDATE tenants SET user_count = 0")  # métadonnée lue par la console


# ============================================================ console Nexora : colonnes sensibles
def test_platform_role_cannot_read_tax_identifier_or_sectors(owners):
    with app_connect("platform") as conn:
        assert conn.execute("SELECT name, status FROM tenants LIMIT 1").fetchone() is not None
        for sql in ("SELECT niu FROM tenants", "SELECT sectors FROM tenants", "SELECT currency FROM tenants"):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                conn.execute(sql)
            conn.rollback()


def test_platform_role_cannot_change_tenant_identity(owners):
    with app_connect("platform") as conn:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("UPDATE tenants SET name = 'Piraté'")


# ============================================================ vérificateur du journal
def test_auditor_reads_only_tenant_identifiers_and_status(owners):
    with app_connect("auditor") as conn:
        assert conn.execute("SELECT id, status, created_at FROM tenants LIMIT 1").fetchone() is not None
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("SELECT name FROM tenants")
        conn.rollback()


def test_auditor_cannot_write_anything(owners):
    with app_connect("auditor") as conn:
        for sql in (
            "UPDATE audit_log SET action = 'x'",
            "DELETE FROM audit_log",
            "INSERT INTO audit_log (tenant_id, action, entry_json, seq, prev_hash, hash, created_at) "
            "VALUES (gen_random_uuid(), 'x', '{}', 1, '', '', now())",
            "UPDATE users SET is_platform_admin = true",
            "SELECT count(*) FROM otp_totp_totpdevice",
        ):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                conn.execute(sql)
            conn.rollback()


def test_auditor_cannot_read_authentication_secrets(owners):
    with app_connect("auditor") as conn:
        for sql in (
            "SELECT password FROM users",
            "SELECT key FROM otp_totp_totpdevice",
            "SELECT token FROM token_blacklist_outstandingtoken",
        ):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                conn.execute(sql)
            conn.rollback()
