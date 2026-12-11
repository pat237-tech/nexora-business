-- Nexora Business — préparation d'une base (exécuté en superutilisateur, connecté à la base cible).
-- Variable psql attendue : dbname.
\set ON_ERROR_STOP on

SELECT format('ALTER DATABASE %I OWNER TO nexora_owner', :'dbname') \gexec
SELECT format('REVOKE ALL ON DATABASE %I FROM PUBLIC', :'dbname') \gexec
SELECT format('GRANT CONNECT ON DATABASE %I TO nexora_migrate, nexora_app, nexora_platform, nexora_auditor', :'dbname') \gexec

-- Schéma public : seul le propriétaire crée des objets.
ALTER SCHEMA public OWNER TO nexora_owner;
REVOKE ALL ON SCHEMA public FROM PUBLIC;
GRANT USAGE, CREATE ON SCHEMA public TO nexora_owner;
GRANT USAGE ON SCHEMA public TO nexora_app, nexora_platform, nexora_auditor;

-- Droits par défaut sur les objets créés par nexora_owner.
-- Volontairement absents : TRUNCATE, REFERENCES, TRIGGER.
ALTER DEFAULT PRIVILEGES FOR ROLE nexora_owner IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO nexora_app;
ALTER DEFAULT PRIVILEGES FOR ROLE nexora_owner IN SCHEMA public
    GRANT USAGE, SELECT ON SEQUENCES TO nexora_app;
ALTER DEFAULT PRIVILEGES FOR ROLE nexora_owner IN SCHEMA public
    REVOKE EXECUTE ON FUNCTIONS FROM PUBLIC;

-- Journal des modifications de sécurité (RLS, politiques).
CREATE TABLE IF NOT EXISTS public.security_ddl_log (
    id bigserial PRIMARY KEY,
    occurred_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    session_user_name text NOT NULL,
    current_user_name text NOT NULL,
    command_tag text NOT NULL,
    query text NOT NULL
);
ALTER TABLE public.security_ddl_log OWNER TO postgres;
REVOKE ALL ON public.security_ddl_log FROM PUBLIC;
GRANT INSERT ON public.security_ddl_log TO nexora_owner;
GRANT USAGE ON SEQUENCE public.security_ddl_log_id_seq TO nexora_owner;
GRANT SELECT ON public.security_ddl_log TO nexora_auditor;

CREATE OR REPLACE FUNCTION public.nexora_rls_ddl_watch() RETURNS event_trigger
LANGUAGE plpgsql AS $$
DECLARE
    q text := coalesce(current_query(), '');
BEGIN
    IF q ~* '(DISABLE\s+ROW\s+LEVEL\s+SECURITY|NO\s+FORCE\s+ROW\s+LEVEL\s+SECURITY|DROP\s+POLICY|ALTER\s+POLICY|DISABLE\s+TRIGGER)' THEN
        INSERT INTO public.security_ddl_log (session_user_name, current_user_name, command_tag, query)
        VALUES (session_user, current_user, tg_tag, left(q, 2000));
        RAISE WARNING 'NEXORA SECURITE : modification de securite detectee (%), session %', tg_tag, session_user;
    END IF;
END $$;
ALTER FUNCTION public.nexora_rls_ddl_watch() OWNER TO postgres;

DROP EVENT TRIGGER IF EXISTS nexora_rls_watch;
CREATE EVENT TRIGGER nexora_rls_watch ON ddl_command_end
    EXECUTE FUNCTION public.nexora_rls_ddl_watch();

-- Sessions superutilisateur : journalisées à la connexion (PostgreSQL 17 et plus).
SELECT current_setting('server_version_num')::int >= 170000 AS has_login_trigger \gset
\if :has_login_trigger
CREATE TABLE IF NOT EXISTS public.security_session_log (
    id bigserial PRIMARY KEY,
    occurred_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    role_name text NOT NULL,
    client_addr inet,
    application_name text
);
ALTER TABLE public.security_session_log OWNER TO postgres;
REVOKE ALL ON public.security_session_log FROM PUBLIC;
GRANT SELECT ON public.security_session_log TO nexora_auditor;

CREATE OR REPLACE FUNCTION public.nexora_login_watch() RETURNS event_trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = session_user AND rolsuper) THEN
        INSERT INTO public.security_session_log (role_name, client_addr, application_name)
        VALUES (session_user, inet_client_addr(), current_setting('application_name', true));
    END IF;
EXCEPTION WHEN OTHERS THEN
    -- Ne jamais bloquer une connexion à cause de la journalisation.
    RAISE WARNING 'NEXORA : journalisation de session impossible : %', SQLERRM;
END $$;
ALTER FUNCTION public.nexora_login_watch() OWNER TO postgres;
DROP EVENT TRIGGER IF EXISTS nexora_login_watch;
CREATE EVENT TRIGGER nexora_login_watch ON login EXECUTE FUNCTION public.nexora_login_watch();
ALTER EVENT TRIGGER nexora_login_watch ENABLE ALWAYS;
\endif
