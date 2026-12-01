-- RC21 extension of RC13 policy: INSTALL AFTER successful bridge into a disposable database.
-- Executed by a migration administrator, never the application login.
-- No write access, no client-settable tenant GUC, no privilege for PUBLIC.
BEGIN;
DO $$ BEGIN
 IF current_database() !~ '^diavifin_test_[A-Za-z0-9_]+$' THEN
  RAISE EXCEPTION 'Disposable database required';
 END IF;
 IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='diavifin_projection_reader') THEN
  CREATE ROLE diavifin_projection_reader NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
 END IF;
 IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname='diavifin_projection_reader' AND (rolcanlogin OR rolsuper OR rolbypassrls OR rolcreaterole OR rolcreatedb OR rolreplication)) THEN
  RAISE EXCEPTION 'Unsafe reader role';
 END IF;
END $$;
CREATE TABLE pilot_bridge.reader_scope (
 role_name name PRIMARY KEY,
 workspace_id text NOT NULL UNIQUE,
 company_id bigint NOT NULL UNIQUE,
 FOREIGN KEY(workspace_id,company_id) REFERENCES pilot_bridge.projection_manifest(workspace_id,company_id)
);
-- One dedicated login role per projected company. The original session_user
-- does not change under SET ROLE, and can only be changed to another role by a superuser.
ALTER TABLE pilot_bridge.reader_scope ENABLE ROW LEVEL SECURITY;
ALTER TABLE pilot_bridge.reader_scope FORCE ROW LEVEL SECURITY;
CREATE POLICY own_scope ON pilot_bridge.reader_scope FOR SELECT TO diavifin_projection_reader USING (role_name = session_user);
ALTER TABLE pilot_bridge.projection_manifest ENABLE ROW LEVEL SECURITY;
ALTER TABLE pilot_bridge.projection_manifest FORCE ROW LEVEL SECURITY;
CREATE POLICY own_manifest ON pilot_bridge.projection_manifest FOR SELECT TO diavifin_projection_reader USING (EXISTS(SELECT 1 FROM pilot_bridge.reader_scope s WHERE s.role_name=session_user AND s.workspace_id=projection_manifest.workspace_id AND s.company_id=projection_manifest.company_id));
ALTER TABLE pilot_bridge.source_map ENABLE ROW LEVEL SECURITY;
ALTER TABLE pilot_bridge.source_map FORCE ROW LEVEL SECURITY;
CREATE POLICY own_source_map ON pilot_bridge.source_map FOR SELECT TO diavifin_projection_reader USING (EXISTS(SELECT 1 FROM pilot_bridge.reader_scope s WHERE s.role_name=session_user AND s.workspace_id=source_map.workspace_id));
-- Remove default public function execution and any PUBLIC access to domain tables.
DO $$ DECLARE ns text; t text; sch text; tab text; key_col text; BEGIN
 FOREACH ns IN ARRAY ARRAY['core','reference','documents','imports','accounting','operations','treasury','tax','legal','strategy','risk','planning','valuation','sector','reporting','workflow','configuration','audit','pilot_bridge'] LOOP
  EXECUTE format('REVOKE ALL ON SCHEMA %I FROM PUBLIC, diavifin_projection_reader',ns);
  EXECUTE format('REVOKE ALL ON ALL TABLES IN SCHEMA %I FROM PUBLIC, diavifin_projection_reader',ns);
  EXECUTE format('REVOKE ALL ON ALL SEQUENCES IN SCHEMA %I FROM PUBLIC, diavifin_projection_reader',ns);
  EXECUTE format('REVOKE ALL ON ALL FUNCTIONS IN SCHEMA %I FROM PUBLIC, diavifin_projection_reader',ns);
 END LOOP;
 GRANT USAGE ON SCHEMA core,accounting,operations,treasury,pilot_bridge TO diavifin_projection_reader;
 GRANT SELECT ON pilot_bridge.reader_scope,pilot_bridge.projection_manifest,pilot_bridge.source_map TO diavifin_projection_reader;
 FOREACH t IN ARRAY ARRAY['core.company','core.fiscal_year','core.period','accounting.statement_snapshot','accounting.statement_line','accounting.account','accounting.balance_snapshot','accounting.balance_line','operations.party','treasury.bank_account','treasury.bank_statement','treasury.bank_transaction','treasury.cash_account','operations.invoice','operations.invoice_line','operations.invoice_due','treasury.payment','operations.payment_allocation','operations.credit_allocation'] LOOP
  sch:=split_part(t,'.',1);tab:=split_part(t,'.',2);key_col:=CASE WHEN t='core.company' THEN 'id' ELSE 'company_id' END;
  EXECUTE format('ALTER TABLE %I.%I ENABLE ROW LEVEL SECURITY',sch,tab);
  EXECUTE format('ALTER TABLE %I.%I FORCE ROW LEVEL SECURITY',sch,tab);
  EXECUTE format('CREATE POLICY own_company ON %I.%I FOR SELECT TO diavifin_projection_reader USING (EXISTS (SELECT 1 FROM pilot_bridge.reader_scope s WHERE s.role_name=session_user AND s.company_id=%I.%I))',sch,tab,tab,key_col);
  EXECUTE format('GRANT SELECT ON %I.%I TO diavifin_projection_reader',sch,tab);
 END LOOP;
END $$;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
COMMIT;
