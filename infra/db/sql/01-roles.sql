-- Nexora Business — rôles PostgreSQL (exécuté une fois, en superutilisateur).
-- Variables psql attendues : migrate_pw, app_pw, platform_pw, auditor_pw.
\set ON_ERROR_STOP on

-- Propriétaire des tables : aucun droit de connexion. FORCE RLS s'applique à lui.
SELECT 'CREATE ROLE nexora_owner NOLOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE'
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'nexora_owner') \gexec

-- Rôle de migration : seul à pouvoir prendre le rôle propriétaire (SET ROLE).
SELECT format('CREATE ROLE nexora_migrate LOGIN PASSWORD %L NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE NOINHERIT', :'migrate_pw')
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'nexora_migrate') \gexec
GRANT nexora_owner TO nexora_migrate;

-- Rôle applicatif : soumis à la RLS, jamais propriétaire, jamais BYPASSRLS.
SELECT format('CREATE ROLE nexora_app LOGIN PASSWORD %L NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE', :'app_pw')
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'nexora_app') \gexec

-- Console Nexora : métadonnées des entreprises uniquement.
SELECT format('CREATE ROLE nexora_platform LOGIN PASSWORD %L NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE', :'platform_pw')
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'nexora_platform') \gexec

-- Vérificateur et signataire du journal : lecture seule.
SELECT format('CREATE ROLE nexora_auditor LOGIN PASSWORD %L NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE', :'auditor_pw')
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'nexora_auditor') \gexec

-- Garde-fou : aucun rôle Nexora ne doit avoir de privilège de contournement.
ALTER ROLE nexora_owner NOBYPASSRLS;
ALTER ROLE nexora_migrate NOBYPASSRLS;
ALTER ROLE nexora_app NOBYPASSRLS;
ALTER ROLE nexora_platform NOBYPASSRLS;
ALTER ROLE nexora_auditor NOBYPASSRLS;
