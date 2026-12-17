"""Moindre privilège pour le rôle applicatif nexora_app (correction I1, I2).

Constat de l'audit : les droits par défaut accordaient à nexora_app SELECT/INSERT/UPDATE/DELETE
sur TOUTES les tables créées par nexora_owner. Il pouvait ainsi modifier django_migrations,
les tables d'authentification Django, lire et modifier les secrets TOTP de tous les comptes,
et passer is_platform_admin à vrai.

Cette migration :
1. retire tous les droits de nexora_app sur toutes les tables, puis les accorde un par un ;
2. protège otp_totp_totpdevice, mfa_recovery_code et les jetons de session par RLS (par utilisateur) ;
3. interdit la modification de is_platform_admin par l'application (déclencheur) ;
4. sécurise memberships : plus d'élévation de rôle, pas d'ajout hors inscription ;
5. restreint les colonnes de tenants accessibles à la console et au vérificateur.

Les droits par défaut sont également retirés : une nouvelle table n'est plus accessible au
rôle applicatif sans grant explicite (et sans politique RLS si elle contient des données d'entreprise).
"""

from django.db import migrations

USERS_GUARD_SQL = """
CREATE OR REPLACE FUNCTION nexora_guard_users() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    -- Le rôle applicatif ne peut ni créer ni accorder un compte administrateur Nexora.
    IF current_user = 'nexora_app' THEN
        IF TG_OP = 'INSERT' AND NEW.is_platform_admin THEN
            RAISE EXCEPTION 'Droit refusé : création d''un administrateur Nexora'
                USING ERRCODE = 'insufficient_privilege';
        END IF;
        IF TG_OP = 'UPDATE' AND NEW.is_platform_admin IS DISTINCT FROM OLD.is_platform_admin THEN
            RAISE EXCEPTION 'Droit refusé : modification du statut administrateur Nexora'
                USING ERRCODE = 'insufficient_privilege';
        END IF;
    END IF;
    RETURN NEW;
END $$;
ALTER FUNCTION nexora_guard_users() OWNER TO nexora_owner;
REVOKE ALL ON FUNCTION nexora_guard_users() FROM PUBLIC;
DROP TRIGGER IF EXISTS users_guard ON users;
CREATE TRIGGER users_guard BEFORE INSERT OR UPDATE ON users
    FOR EACH ROW EXECUTE FUNCTION nexora_guard_users();
"""

LEAST_PRIVILEGE_SQL = """
-- 1. Point de départ : aucun droit de nexora_app, ni sur les tables, ni sur les séquences.
-- Seuls les objets possédés par nexora_owner sont concernés (les tables de sécurité appartiennent à postgres).
DO $$
DECLARE r record;
BEGIN
    FOR r IN SELECT schemaname, tablename FROM pg_tables
             WHERE schemaname = 'public' AND tableowner = 'nexora_owner' LOOP
        EXECUTE format('REVOKE ALL ON %I.%I FROM nexora_app', r.schemaname, r.tablename);
    END LOOP;
    FOR r IN SELECT n.nspname AS sequence_schema, c.relname AS sequence_name
             FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
             WHERE n.nspname = 'public' AND c.relkind = 'S' AND pg_get_userbyid(c.relowner) = 'nexora_owner' LOOP
        EXECUTE format('REVOKE ALL ON SEQUENCE %I.%I FROM nexora_app', r.sequence_schema, r.sequence_name);
    END LOOP;
END $$;
ALTER DEFAULT PRIVILEGES FOR ROLE nexora_owner IN SCHEMA public
    REVOKE SELECT, INSERT, UPDATE, DELETE ON TABLES FROM nexora_app;
ALTER DEFAULT PRIVILEGES FOR ROLE nexora_owner IN SCHEMA public
    REVOKE USAGE, SELECT ON SEQUENCES FROM nexora_app;

-- 2. Comptes et entreprises.
GRANT SELECT, INSERT, UPDATE ON users TO nexora_app;
GRANT SELECT, INSERT, UPDATE ON establishments TO nexora_app;
GRANT SELECT, INSERT ON tenants TO nexora_app;
-- Compteurs (user_count, establishment_count) : fixés à la création, jamais modifiés par l'application ensuite.
GRANT UPDATE (name, niu, sectors, updated_at) ON tenants TO nexora_app;

-- 3. Appartenances : plus d'ajout, de modification de rôle ni de suppression par l'application.
GRANT SELECT, INSERT ON memberships TO nexora_app;
GRANT UPDATE (default_establishment_id) ON memberships TO nexora_app;
DROP POLICY IF EXISTS memberships_app ON memberships;
CREATE POLICY memberships_app_select ON memberships FOR SELECT TO nexora_app
    USING (tenant_id = nexora_current_tenant() OR user_id = nexora_current_user());
-- Premier membre d'une entreprise seulement (inscription). Tout ajout ultérieur passera par
-- une fonction à droits dédiés (invitations, phase 2), jamais par l'application directement.
CREATE POLICY memberships_app_insert ON memberships FOR INSERT TO nexora_app
    WITH CHECK (tenant_id = nexora_current_tenant()
                AND NOT EXISTS (SELECT 1 FROM memberships m WHERE m.tenant_id = nexora_current_tenant()));
-- Un membre ne modifie que sa propre appartenance, et seulement son établissement par défaut.
CREATE POLICY memberships_app_update ON memberships FOR UPDATE TO nexora_app
    USING (tenant_id = nexora_current_tenant() AND user_id = nexora_current_user())
    WITH CHECK (tenant_id = nexora_current_tenant() AND user_id = nexora_current_user());

-- 4. Journal : lecture et ajout seulement (inchangé, réaffirmé après la révocation générale).
GRANT SELECT, INSERT ON audit_log TO nexora_app;

-- 5. Secrets d'authentification : protégés par RLS par utilisateur.
GRANT SELECT, INSERT, UPDATE, DELETE ON otp_totp_totpdevice TO nexora_app;
ALTER TABLE otp_totp_totpdevice ENABLE ROW LEVEL SECURITY;
ALTER TABLE otp_totp_totpdevice FORCE ROW LEVEL SECURITY;
CREATE POLICY totp_app ON otp_totp_totpdevice TO nexora_app
    USING (user_id = nexora_current_user()) WITH CHECK (user_id = nexora_current_user());
CREATE POLICY totp_owner ON otp_totp_totpdevice TO nexora_owner USING (true) WITH CHECK (true);

GRANT SELECT, INSERT, UPDATE, DELETE ON mfa_recovery_code TO nexora_app;
ALTER TABLE mfa_recovery_code ENABLE ROW LEVEL SECURITY;
ALTER TABLE mfa_recovery_code FORCE ROW LEVEL SECURITY;
CREATE POLICY recovery_app ON mfa_recovery_code TO nexora_app
    USING (user_id = nexora_current_user()) WITH CHECK (user_id = nexora_current_user());
CREATE POLICY recovery_owner ON mfa_recovery_code TO nexora_owner USING (true) WITH CHECK (true);

-- 6. Jetons de renouvellement (contiennent le jeton complet) : par utilisateur, sans modification ni suppression.
GRANT SELECT, INSERT ON token_blacklist_outstandingtoken TO nexora_app;
ALTER TABLE token_blacklist_outstandingtoken ENABLE ROW LEVEL SECURITY;
ALTER TABLE token_blacklist_outstandingtoken FORCE ROW LEVEL SECURITY;
CREATE POLICY outstanding_app ON token_blacklist_outstandingtoken TO nexora_app
    USING (user_id = nexora_current_user()) WITH CHECK (user_id = nexora_current_user());
CREATE POLICY outstanding_owner ON token_blacklist_outstandingtoken TO nexora_owner USING (true) WITH CHECK (true);

GRANT SELECT, INSERT ON token_blacklist_blacklistedtoken TO nexora_app;
ALTER TABLE token_blacklist_blacklistedtoken ENABLE ROW LEVEL SECURITY;
ALTER TABLE token_blacklist_blacklistedtoken FORCE ROW LEVEL SECURITY;
CREATE POLICY blacklisted_app ON token_blacklist_blacklistedtoken TO nexora_app
    USING (token_id IN (SELECT id FROM token_blacklist_outstandingtoken))
    WITH CHECK (token_id IN (SELECT id FROM token_blacklist_outstandingtoken));
CREATE POLICY blacklisted_owner ON token_blacklist_blacklistedtoken TO nexora_owner USING (true) WITH CHECK (true);

-- 7. Lecture seule des référentiels Django (aucun secret, aucune donnée d'entreprise).
-- django_migrations : lu au démarrage du serveur pour vérifier l'historique ; jamais écrit par l'application.
GRANT SELECT ON auth_permission, django_content_type, django_migrations TO nexora_app;

-- 8. Séquences nécessaires aux insertions (identifiants serveur uniquement).
DO $$
DECLARE t text; s text;
BEGIN
    FOREACH t IN ARRAY ARRAY['audit_log', 'otp_totp_totpdevice', 'mfa_recovery_code',
                             'token_blacklist_outstandingtoken', 'token_blacklist_blacklistedtoken'] LOOP
        s := pg_get_serial_sequence(t, 'id');
        IF s IS NOT NULL THEN
            EXECUTE format('GRANT USAGE ON SEQUENCE %s TO nexora_app', s);
        END IF;
    END LOOP;
END $$;

-- 9. Console Nexora : colonnes de métadonnées seulement. Le NIU et les secteurs restent invisibles.
REVOKE ALL ON tenants FROM nexora_platform;
GRANT SELECT (id, name, status, suspended_at, suspension_reason, user_count, establishment_count,
              created_at, updated_at) ON tenants TO nexora_platform;
GRANT UPDATE (status, suspended_at, suspension_reason, updated_at) ON tenants TO nexora_platform;

-- 10. Vérificateur : identifiant et statut des entreprises, lecture seule.
REVOKE ALL ON tenants FROM nexora_auditor;
GRANT SELECT (id, status, created_at) ON tenants TO nexora_auditor;
"""

REVERSE_SQL = """
-- Retour à l'état précédent (développement uniquement) : droits larges.
DROP TRIGGER IF EXISTS users_guard ON users;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO nexora_app;
"""


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0003_mfa_lockout_recovery"),
        ("accounts", "0002_rls"),
        ("core", "0002_rls"),
        ("audit", "0002_protection"),
        ("otp_totp", "0003_add_timestamps"),
        ("token_blacklist", "0013_alter_blacklistedtoken_options_and_more"),
        ("auth", "0012_alter_user_first_name_max_length"),
        ("contenttypes", "0002_remove_content_type_name"),
    ]

    operations = [
        migrations.RunSQL(USERS_GUARD_SQL, REVERSE_SQL),
        migrations.RunSQL(LEAST_PRIVILEGE_SQL, migrations.RunSQL.noop),
    ]
