from django.db import migrations

from nexora.core.rls import composite_tenant_fk, enable_tenant_rls

TENANTS_RLS = """
ALTER TABLE tenants ENABLE ROW LEVEL SECURITY;
ALTER TABLE tenants FORCE ROW LEVEL SECURITY;

-- Application : l'entreprise active, et celles dont l'utilisateur courant est membre.
CREATE POLICY tenants_app_select ON tenants FOR SELECT TO nexora_app
    USING (id = nexora_current_tenant()
           OR id IN (SELECT m.tenant_id FROM memberships m
                     WHERE m.user_id = nexora_current_user() AND m.is_active));
CREATE POLICY tenants_app_insert ON tenants FOR INSERT TO nexora_app
    WITH CHECK (id = nexora_current_tenant());
CREATE POLICY tenants_app_update ON tenants FOR UPDATE TO nexora_app
    USING (id = nexora_current_tenant()) WITH CHECK (id = nexora_current_tenant());

-- Console Nexora et vérificateur : métadonnées de toutes les entreprises.
CREATE POLICY tenants_platform_select ON tenants FOR SELECT TO nexora_platform USING (true);
CREATE POLICY tenants_platform_update ON tenants FOR UPDATE TO nexora_platform USING (true) WITH CHECK (true);
CREATE POLICY tenants_auditor_select ON tenants FOR SELECT TO nexora_auditor USING (true);
CREATE POLICY tenants_owner ON tenants TO nexora_owner
    USING (id = nexora_current_tenant()) WITH CHECK (id = nexora_current_tenant());

-- Droits par colonne : une entreprise ne peut pas modifier son propre statut.
REVOKE UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER ON tenants FROM nexora_app;
GRANT UPDATE (name, niu, sectors, user_count, establishment_count, updated_at) ON tenants TO nexora_app;
GRANT SELECT ON tenants TO nexora_platform, nexora_auditor;
GRANT UPDATE (status, suspended_at, suspension_reason, updated_at) ON tenants TO nexora_platform;
"""

USERS_GRANTS = """
-- Comptes : jamais supprimés (désactivation seulement).
REVOKE DELETE, TRUNCATE, REFERENCES, TRIGGER ON users FROM nexora_app;
"""


class Migration(migrations.Migration):
    dependencies = [("accounts", "0001_initial"), ("core", "0002_rls")]

    operations = [
        enable_tenant_rls(
            "memberships",
            app_using="tenant_id = nexora_current_tenant() OR user_id = nexora_current_user()",
        ),
        migrations.RunSQL("REVOKE DELETE ON memberships FROM nexora_app;", migrations.RunSQL.noop),
        composite_tenant_fk(
            "memberships", "default_establishment_id", "establishments", "memberships_default_establishment_same_tenant"
        ),
        migrations.RunSQL(TENANTS_RLS, migrations.RunSQL.noop),
        migrations.RunSQL(USERS_GRANTS, migrations.RunSQL.noop),
    ]
