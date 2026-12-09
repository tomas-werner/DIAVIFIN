-- DIAVIFIN V5.0 RC06.4 / NEON : EXECUTER EN PREMIER, LECTURE SEULE.
-- Catalogue SQL uniquement. Aucune ligne client, aucun secret, aucun DDL/DML.
BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
SET LOCAL search_path=pg_catalog;
SET LOCAL statement_timeout='30s';
WITH t AS (
 SELECT n.nspname AS schema_name,c.relname AS table_name,c.oid
 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
 WHERE c.relkind IN ('r','p') AND (n.nspname IN ('accounting','audit','cloud4','configuration','core','documents','imports','ledger_projection','legal','operations','planning','reference','reporting','risk','sector','strategy','tax','treasury','valuation','workflow') OR n.nspname='public')
), stats AS (
 SELECT count(*) FILTER(WHERE schema_name IN ('accounting','audit','cloud4','configuration','core','documents','imports','ledger_projection','legal','operations','planning','reference','reporting','risk','sector','strategy','tax','treasury','valuation','workflow')) AS normalized_tables,
 count(*) FILTER(WHERE schema_name='public' AND left(table_name,6)='pilot_') AS pilot_tables,
 count(*) FILTER(WHERE schema_name='public' AND left(table_name,6)<>'pilot_') AS other_public_tables
 FROM t
)
SELECT jsonb_pretty(jsonb_build_object(
 'database',current_database(),
 'postgresql_version',current_setting('server_version'),
 'normalized_schemas',(SELECT count(*) FROM pg_namespace WHERE nspname IN ('accounting','audit','cloud4','configuration','core','documents','imports','ledger_projection','legal','operations','planning','reference','reporting','risk','sector','strategy','tax','treasury','valuation','workflow')),
 'normalized_tables',normalized_tables,'expected_normalized_tables',162,
 'pilot_tables',pilot_tables,'expected_pilot_tables',19,
 'other_public_tables',other_public_tables,
 'normalized_columns',(SELECT count(*) FROM t JOIN pg_attribute a ON a.attrelid=t.oid WHERE t.schema_name IN ('accounting','audit','cloud4','configuration','core','documents','imports','ledger_projection','legal','operations','planning','reference','reporting','risk','sector','strategy','tax','treasury','valuation','workflow') AND a.attnum>0 AND NOT a.attisdropped),
 'normalized_foreign_keys',(SELECT count(*) FROM t JOIN pg_constraint c ON c.conrelid=t.oid WHERE t.schema_name IN ('accounting','audit','cloud4','configuration','core','documents','imports','ledger_projection','legal','operations','planning','reference','reporting','risk','sector','strategy','tax','treasury','valuation','workflow') AND c.contype='f'),
 'existing_recipe_roles',(SELECT coalesce(jsonb_agg(rolname ORDER BY rolname),'[]'::jsonb) FROM pg_roles WHERE rolname IN ('diavifin_cloud4_operator','diavifin_ledger_projection_reader','diavifin_sage_reader','diavifin_v5_acctreview_operator','diavifin_v5_acctsetup_operator','diavifin_v5_bank_operator','diavifin_v5_close_operator','diavifin_v5_comref_operator','diavifin_v5_etic_reader','diavifin_v5_funding_reader','diavifin_v5_ledger_reader','diavifin_v5_matching_operator','diavifin_v5_number_operator','diavifin_v5_opening_operator','diavifin_v5_pref_operator','diavifin_v5_rc054_reader','diavifin_v5_ref_operator','diavifin_v5_result_operator','diavifin_v5_reversal_operator','diavifin_v5_statement_reader')),
 'pilot_vault_present',to_regclass('public.pilot_vault_documents') IS NOT NULL,
 'next_action',CASE WHEN pilot_tables>0 AND normalized_tables>0 THEN 'MIXED: stop and review; do not install' WHEN pilot_tables>0 THEN 'PILOT: preserve; use a separate empty normalized recipe DB' WHEN normalized_tables>0 THEN 'NORMALIZED: run full structural diagnostic; no blind reinstall' WHEN other_public_tables>0 THEN 'NONEMPTY: do not install' ELSE 'No business tables detected; verify isolated empty recipe project and role privileges before install' END,
 'production_authorized',false)) AS diagnostic FROM stats;
COMMIT;
