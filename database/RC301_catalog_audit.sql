-- Read-only runtime catalogue audit after migrations through 022.
-- Does not authorize production. Index candidates are advisory.
BEGIN READ ONLY;
SET LOCAL search_path = pg_catalog;
WITH schemas AS (
 SELECT oid,nspname FROM pg_namespace WHERE nspname IN
 ('core','reference','documents','imports','accounting','operations','treasury','tax','legal','strategy','risk','planning','valuation','sector','reporting','workflow','configuration','audit','ledger_projection')
), rels AS (
 SELECT c.oid,c.relname,c.relkind,c.relrowsecurity,c.relforcerowsecurity,c.reloptions,s.nspname
 FROM pg_class c JOIN schemas s ON s.oid=c.relnamespace WHERE c.relkind IN ('r','p','v','m')
), cons AS (
 SELECT c.*,r.nspname,r.relname FROM pg_constraint c JOIN rels r ON c.conrelid=r.oid
), expected_rls AS (
 SELECT * FROM (VALUES
 ('accounting','sage_reader_scope'),('accounting','sage_batch'),('accounting','sage_line'),('accounting','sage_selection'),('accounting','sage_selection_event'),('accounting','account'),('accounting','journal'),
 ('ledger_projection','reader_scope'),('ledger_projection','snapshot'),('ledger_projection','entry'),('ledger_projection','line'),('ledger_projection','seal')) AS x(nspname,relname)
), expected_views AS (
 SELECT unnest(ARRAY['v_sage_batch_control','v_sage_ledger','v_sage_balance','v_sage_active_balance','v_sage_piece_control','v_sage_counterpart_candidates']) AS relname
), index_candidates AS (
 SELECT f.nspname,f.relname,f.conname FROM cons f WHERE f.contype='f' AND NOT EXISTS (
 SELECT 1 FROM pg_index i JOIN pg_class ix ON ix.oid=i.indexrelid JOIN pg_am a ON a.oid=ix.relam
 WHERE i.indrelid=f.conrelid AND i.indisvalid AND i.indisready AND i.indislive AND i.indpred IS NULL
 AND a.amname='btree' AND i.indnkeyatts >= cardinality(f.conkey)
 AND ARRAY(SELECT k FROM unnest(i.indkey::smallint[]) WITH ORDINALITY AS x(k,pos) WHERE pos<=cardinality(f.conkey) ORDER BY k)
     = ARRAY(SELECT k FROM unnest(f.conkey) AS x(k) ORDER BY k)
 )
)
SELECT jsonb_build_object(
 'database_is_disposable', current_database() ~ '^diavifin_test_[a-z0-9_]{1,40}$',
 'server_version_num', current_setting('server_version_num')::integer,
 'encoding', current_setting('server_encoding'),
 'schemas', (SELECT count(*) FROM schemas),
 'tables', (SELECT count(*) FROM rels WHERE relkind IN ('r','p')),
 'foreign_keys', (SELECT count(*) FROM cons WHERE contype='f'),
 'unvalidated_constraints', (SELECT count(*) FROM cons WHERE NOT convalidated),
 'unvalidated_domain_constraints', (SELECT count(*) FROM pg_constraint c JOIN pg_type t ON t.oid=c.contypid JOIN schemas s ON s.oid=t.typnamespace WHERE NOT c.convalidated),
 'disabled_triggers', (SELECT count(*) FROM pg_trigger t JOIN rels r ON r.oid=t.tgrelid WHERE t.tgenabled NOT IN ('O','A')),
 'invalid_indexes', (SELECT count(*) FROM pg_index i JOIN rels r ON r.oid=i.indrelid WHERE NOT (i.indisvalid AND i.indisready AND i.indislive)),
 'rls_expected', (SELECT count(*) FROM expected_rls),
 'rls_missing', (SELECT count(*) FROM expected_rls e LEFT JOIN rels r USING(nspname,relname) WHERE r.oid IS NULL OR NOT r.relrowsecurity OR NOT EXISTS(SELECT 1 FROM pg_policy p WHERE p.polrelid=r.oid)),
 'sage_views_expected', (SELECT count(*) FROM expected_views),
 'sage_views_missing_protection', (SELECT count(*) FROM expected_views e LEFT JOIN rels r ON r.nspname='accounting' AND r.relname=e.relname AND r.relkind='v' WHERE r.oid IS NULL OR NOT coalesce(r.reloptions @> ARRAY['security_invoker=true','security_barrier=true'],false)),
 'fk_without_complete_btree_prefix', (SELECT count(*) FROM index_candidates),
 'pilot_tables_in_normalized', (SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='public' AND c.relkind IN ('r','p') AND left(c.relname,6)='pilot_'),
 'production_authorized', false
);
COMMIT;
