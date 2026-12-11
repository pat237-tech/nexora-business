"""Opérations de migration pour la sécurité au niveau des lignes (RLS).

Règle : toute table métier reçoit ENABLE + FORCE ROW LEVEL SECURITY et une
politique qui compare `tenant_id` au contexte de la transaction.
"""

from django.db import migrations

PLATFORM_SCOPE_SQL = "'00000000-0000-0000-0000-000000000000'::uuid"

FUNCTIONS_SQL = """
CREATE OR REPLACE FUNCTION nexora_current_tenant() RETURNS uuid
    LANGUAGE sql STABLE PARALLEL SAFE
    AS $$ SELECT NULLIF(current_setting('app.tenant_id', true), '')::uuid $$;
CREATE OR REPLACE FUNCTION nexora_current_user() RETURNS uuid
    LANGUAGE sql STABLE PARALLEL SAFE
    AS $$ SELECT NULLIF(current_setting('app.user_id', true), '')::uuid $$;
GRANT EXECUTE ON FUNCTION nexora_current_tenant() TO nexora_app, nexora_platform, nexora_auditor;
GRANT EXECUTE ON FUNCTION nexora_current_user() TO nexora_app, nexora_platform, nexora_auditor;
"""


def enable_tenant_rls(table: str, *, app_using: str | None = None, app_check: str | None = None):
    """Active RLS + FORCE et crée les politiques standard d'une table métier."""
    using = app_using or "tenant_id = nexora_current_tenant()"
    check = app_check or "tenant_id = nexora_current_tenant()"
    sql = f"""
ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;
ALTER TABLE {table} FORCE ROW LEVEL SECURITY;
CREATE POLICY {table}_app ON {table} TO nexora_app
    USING ({using}) WITH CHECK ({check});
CREATE POLICY {table}_owner ON {table} TO nexora_owner
    USING (tenant_id = nexora_current_tenant()) WITH CHECK (tenant_id = nexora_current_tenant());
REVOKE TRUNCATE, REFERENCES, TRIGGER ON {table} FROM nexora_app;
"""
    reverse = f"""
DROP POLICY IF EXISTS {table}_app ON {table};
DROP POLICY IF EXISTS {table}_owner ON {table};
"""
    return migrations.RunSQL(sql, reverse)


def composite_tenant_fk(table: str, column: str, ref_table: str, name: str):
    """Clé étrangère composée (tenant_id, colonne) -> ref_table(tenant_id, id).

    Empêche de relier deux objets appartenant à deux entreprises différentes.
    """
    return migrations.RunSQL(
        f"ALTER TABLE {table} ADD CONSTRAINT {name} FOREIGN KEY (tenant_id, {column}) "
        f"REFERENCES {ref_table} (tenant_id, id) ON DELETE RESTRICT;",
        f"ALTER TABLE {table} DROP CONSTRAINT IF EXISTS {name};",
    )
