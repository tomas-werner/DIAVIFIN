-- PostgreSQL 16 isolated recipe only. Run after workload using the recipe role.
-- No statistics reset, index creation, EXPLAIN ANALYZE or production changes.
BEGIN READ ONLY;
SET LOCAL statement_timeout = '15s';
SELECT current_database() AS database_name, current_setting('server_version') AS version;
SELECT schemaname,relname,pg_total_relation_size(relid) AS total_bytes,
       n_live_tup AS estimated_live_rows,n_dead_tup AS estimated_dead_rows,
       seq_scan,idx_scan,last_analyze,last_autoanalyze
FROM pg_stat_user_tables
ORDER BY total_bytes DESC,schemaname,relname;
SELECT schemaname,relname,indexrelname,pg_relation_size(indexrelid) AS bytes,
       idx_scan,idx_tup_read,idx_tup_fetch
FROM pg_stat_user_indexes
ORDER BY bytes DESC,schemaname,relname,indexrelname;
SELECT n.nspname AS schema_name,t.relname AS table_name,f.conname AS fk_name,
       pg_get_constraintdef(f.oid) AS constraint_definition
FROM pg_constraint f JOIN pg_class t ON t.oid=f.conrelid JOIN pg_namespace n ON n.oid=t.relnamespace
WHERE f.contype='f' AND NOT EXISTS (
 SELECT 1 FROM pg_index i JOIN pg_class ix ON ix.oid=i.indexrelid JOIN pg_am a ON a.oid=ix.relam
 WHERE i.indrelid=f.conrelid AND i.indisvalid AND i.indisready AND i.indislive AND i.indpred IS NULL
 AND a.amname='btree' AND i.indnkeyatts>=cardinality(f.conkey)
 AND ARRAY(SELECT k FROM unnest(i.indkey::smallint[]) WITH ORDINALITY AS x(k,pos) WHERE pos<=cardinality(f.conkey) ORDER BY k)
     = ARRAY(SELECT k FROM unnest(f.conkey) AS x(k) ORDER BY k)
) ORDER BY schema_name,table_name,fk_name;
ROLLBACK;
-- Candidate list is advisory: weigh workload, table size, selectivity and write cost.
