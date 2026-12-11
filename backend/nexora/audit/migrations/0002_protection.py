from django.db import migrations

from nexora.core.rls import PLATFORM_SCOPE_SQL as P

AUDIT_SQL = f"""
-- 1. Chaînage calculé par la base : l'application ne choisit ni le numéro ni l'empreinte.
CREATE OR REPLACE FUNCTION audit_log_chain() RETURNS trigger
    LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp
AS $$
DECLARE
    h audit_chain_head%ROWTYPE;
    us bigint;
BEGIN
    INSERT INTO audit_chain_head (tenant_id, last_seq, last_hash)
    VALUES (NEW.tenant_id, 0, repeat('0', 64))
    ON CONFLICT (tenant_id) DO NOTHING;
    SELECT * INTO h FROM audit_chain_head WHERE tenant_id = NEW.tenant_id FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Journal des actions : chaine introuvable pour %', NEW.tenant_id;
    END IF;
    NEW.created_at := clock_timestamp();
    us := (extract(epoch FROM NEW.created_at) * 1000000)::bigint;
    NEW.seq := h.last_seq + 1;
    NEW.prev_hash := h.last_hash;
    NEW.hash := encode(sha256(convert_to(
        NEW.prev_hash || '|' || NEW.seq::text || '|' || NEW.tenant_id::text || '|' ||
        us::text || '|' || NEW.entry_json, 'UTF8')), 'hex');
    UPDATE audit_chain_head SET last_seq = NEW.seq, last_hash = NEW.hash
    WHERE tenant_id = NEW.tenant_id;
    RETURN NEW;
END $$;
REVOKE ALL ON FUNCTION audit_log_chain() FROM PUBLIC;
CREATE TRIGGER audit_log_chain BEFORE INSERT ON audit_log
    FOR EACH ROW EXECUTE FUNCTION audit_log_chain();

-- 2. Ajout seul : modification, suppression et vidage bloqués par la base.
CREATE OR REPLACE FUNCTION audit_log_block() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'Journal des actions : modification et suppression interdites'
        USING ERRCODE = 'insufficient_privilege';
END $$;
REVOKE ALL ON FUNCTION audit_log_block() FROM PUBLIC;
CREATE TRIGGER audit_log_no_update_delete BEFORE UPDATE OR DELETE ON audit_log
    FOR EACH ROW EXECUTE FUNCTION audit_log_block();
CREATE TRIGGER audit_log_no_truncate BEFORE TRUNCATE ON audit_log
    FOR EACH STATEMENT EXECUTE FUNCTION audit_log_block();
CREATE TRIGGER audit_head_no_delete BEFORE DELETE ON audit_chain_head
    FOR EACH ROW EXECUTE FUNCTION audit_log_block();
CREATE TRIGGER audit_head_no_truncate BEFORE TRUNCATE ON audit_chain_head
    FOR EACH STATEMENT EXECUTE FUNCTION audit_log_block();

-- 3. Droits : insertion et lecture seulement.
REVOKE ALL ON audit_log, audit_chain_head FROM nexora_app;
GRANT SELECT, INSERT ON audit_log TO nexora_app;
GRANT SELECT, INSERT ON audit_log TO nexora_platform;
GRANT SELECT ON audit_log, audit_chain_head TO nexora_auditor;
GRANT USAGE ON SEQUENCE audit_log_id_seq TO nexora_app, nexora_platform;

-- 4. RLS sur le journal et sur la tête de chaîne.
ALTER TABLE audit_log ENABLE ROW LEVEL SECURITY;
ALTER TABLE audit_log FORCE ROW LEVEL SECURITY;
CREATE POLICY audit_app_select ON audit_log FOR SELECT TO nexora_app
    USING (tenant_id = nexora_current_tenant());
CREATE POLICY audit_app_insert ON audit_log FOR INSERT TO nexora_app
    WITH CHECK (tenant_id = nexora_current_tenant());
CREATE POLICY audit_platform_select ON audit_log FOR SELECT TO nexora_platform
    USING (tenant_id = {P});
CREATE POLICY audit_platform_insert ON audit_log FOR INSERT TO nexora_platform
    WITH CHECK (tenant_id = {P} OR tenant_id = nexora_current_tenant());
CREATE POLICY audit_auditor_select ON audit_log FOR SELECT TO nexora_auditor
    USING (tenant_id = nexora_current_tenant() OR tenant_id = {P});
CREATE POLICY audit_owner ON audit_log TO nexora_owner
    USING (tenant_id = nexora_current_tenant()) WITH CHECK (tenant_id = nexora_current_tenant());

ALTER TABLE audit_chain_head ENABLE ROW LEVEL SECURITY;
ALTER TABLE audit_chain_head FORCE ROW LEVEL SECURITY;
CREATE POLICY audit_head_owner ON audit_chain_head TO nexora_owner
    USING (tenant_id = nexora_current_tenant()
           OR (tenant_id = {P} AND session_user = 'nexora_platform'))
    WITH CHECK (tenant_id = nexora_current_tenant()
           OR (tenant_id = {P} AND session_user = 'nexora_platform'));
CREATE POLICY audit_head_auditor ON audit_chain_head FOR SELECT TO nexora_auditor
    USING (tenant_id = nexora_current_tenant() OR tenant_id = {P});
"""


class Migration(migrations.Migration):
    dependencies = [("audit", "0001_initial"), ("accounts", "0002_rls")]

    operations = [migrations.RunSQL(AUDIT_SQL, migrations.RunSQL.noop)]
