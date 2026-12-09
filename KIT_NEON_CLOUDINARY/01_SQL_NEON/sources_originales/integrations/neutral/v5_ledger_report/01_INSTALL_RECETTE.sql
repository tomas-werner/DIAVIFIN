-- V5 Alpha: read-only business report on isolated synthetic Cloud4.
-- Not a production migration. No tables or historical migrations are modified.
BEGIN;
SET LOCAL search_path=pg_catalog;
SET LOCAL lock_timeout='5s';
DO $$ BEGIN
 IF current_database() !~ '^diavifin_test_normalized_cloud4(_[a-z0-9]+)?$'
 OR current_setting('server_version_num')::int<150000
 OR to_regclass('cloud4.login_scope') IS NULL OR to_regclass('public.pilot_records') IS NOT NULL
 OR to_regprocedure('cloud4.submit_numbered(bigint,text,bigint,bigint,date,text,jsonb)') IS NULL
 OR EXISTS(SELECT 1 FROM core.organization) THEN
  RAISE EXCEPTION 'Fresh isolated Cloud4 recipe required';
 END IF;
END $$;
CREATE ROLE diavifin_v5_ledger_reader NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
GRANT USAGE ON SCHEMA cloud4 TO diavifin_v5_ledger_reader;
CREATE FUNCTION cloud4.ledger_report(p_company bigint,p_year bigint,p_start date,p_end date)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE fy core.fiscal_year%ROWTYPE; result jsonb;
BEGIN
 PERFORM cloud4.actor(p_company,ARRAY['analyst','reviewer','director','auditor']);
 PERFORM cloud4.lock_company(p_company);
 PERFORM cloud4.actor(p_company,ARRAY['analyst','reviewer','director','auditor']);
 IF p_year IS NULL OR p_year NOT BETWEEN 1 AND 999999999999999999 OR p_start IS NULL OR p_end IS NULL
 OR p_start<DATE '1900-01-01' OR p_end>DATE '2199-12-31' OR p_start>p_end THEN
  RAISE EXCEPTION 'Invalid ledger interval' USING ERRCODE='22023';
 END IF;
 SELECT * INTO fy FROM core.fiscal_year WHERE (company_id,id)=(p_company,p_year) FOR SHARE;
 IF NOT FOUND OR p_start<fy.start_date OR p_end>fy.end_date THEN
  RAISE EXCEPTION 'Ledger interval outside selected fiscal year' USING ERRCODE='22023';
 END IF;
 IF EXISTS(SELECT 1 FROM core.fiscal_year y WHERE y.company_id=p_company AND y.id<>p_year
 AND y.start_date<=p_end AND y.end_date>=fy.start_date) THEN
  RAISE EXCEPTION 'Ambiguous fiscal calendar' USING ERRCODE='23514';
 END IF;
 -- Refuse inconsistent or reversed posting states, rather than silently hide them.
 -- An eventual reversal must be a separate posted entry, original retained.
 IF EXISTS(SELECT 1 FROM accounting.journal_entry e
 JOIN core.period p ON (p.company_id,p.id)=(e.company_id,e.period_id)
 WHERE e.company_id=p_company AND e.accounting_date BETWEEN fy.start_date AND p_end
 AND (e.posting_state IN ('posted','reversed') OR e.validation_status='validated')
 AND (e.posting_state<>'posted' OR e.validation_status<>'validated' OR e.deleted_at IS NOT NULL
      OR p.fiscal_year_id<>p_year OR e.accounting_date NOT BETWEEN p.start_date AND p.end_date)) THEN
  RAISE EXCEPTION 'Inconsistent or unsupported posting state' USING ERRCODE='23514';
 END IF;
 IF EXISTS(SELECT 1 FROM accounting.journal_entry e
 LEFT JOIN accounting.journal_line l ON (l.company_id,l.entry_id)=(e.company_id,e.id)
 WHERE e.company_id=p_company AND e.accounting_date BETWEEN fy.start_date AND p_end
 AND e.posting_state='posted' AND e.validation_status='validated' AND e.deleted_at IS NULL
 GROUP BY e.id HAVING count(l.id)<2 OR count(DISTINCT l.account_id)<2
 OR coalesce(sum(l.debit),0)<>coalesce(sum(l.credit),0)
 OR bool_or(l.deleted_at IS NOT NULL OR l.validation_status<>'validated')) THEN
  RAISE EXCEPTION 'Incomplete or unbalanced posted entry' USING ERRCODE='23514';
 END IF;
 -- Fail explicitly on the bounded alpha report, no silent truncation.
 IF (SELECT count(*) FROM accounting.journal_line l JOIN accounting.journal_entry e ON (e.company_id,e.id)=(l.company_id,l.entry_id)
 WHERE e.company_id=p_company AND e.accounting_date BETWEEN fy.start_date AND p_end
 AND e.posting_state='posted' AND e.validation_status='validated' AND e.deleted_at IS NULL)>10000
 OR (SELECT count(*) FROM accounting.account WHERE company_id=p_company)>10000 THEN
  RAISE EXCEPTION 'Alpha report capacity exceeded' USING ERRCODE='54000';
 END IF;
 WITH posted AS MATERIALIZED (
  SELECT l.id AS line_id,l.account_id,l.line_number,e.id AS entry_id,e.accounting_date,e.entry_number,
   j.code AS journal_code,e.label AS entry_label,l.label AS line_label,l.debit::numeric AS debit,l.credit::numeric AS credit
  FROM accounting.journal_entry e
  JOIN accounting.journal_line l ON (l.company_id,l.entry_id)=(e.company_id,e.id)
  JOIN accounting.journal j ON (j.company_id,j.id)=(e.company_id,e.journal_id)
  WHERE e.company_id=p_company AND e.accounting_date BETWEEN fy.start_date AND p_end
  AND e.posting_state='posted' AND e.validation_status='validated' AND e.deleted_at IS NULL
  AND l.validation_status='validated' AND l.deleted_at IS NULL
 ), amounts AS (
  SELECT account_id,coalesce(sum(debit-credit) FILTER(WHERE accounting_date<p_start),0) AS opening,
   coalesce(sum(debit) FILTER(WHERE accounting_date>=p_start),0) AS md,
   coalesce(sum(credit) FILTER(WHERE accounting_date>=p_start),0) AS mc
  FROM posted GROUP BY account_id
 ), balance AS MATERIALIZED (
  SELECT a.id AS account_id,a.code AS account_code,a.name AS account_name,
   coalesce(x.opening,0) AS opening,coalesce(x.md,0) AS md,coalesce(x.mc,0) AS mc,
   coalesce(x.opening+x.md-x.mc,0) AS closing
  FROM accounting.account a LEFT JOIN amounts x ON x.account_id=a.id
  WHERE a.company_id=p_company AND ((a.validation_status='validated' AND a.deleted_at IS NULL) OR x.account_id IS NOT NULL)
 ), details AS (
  SELECT p.*,b.account_code,b.account_name,
   b.opening+sum(p.debit-p.credit) OVER(PARTITION BY p.account_id ORDER BY p.accounting_date,p.entry_id,p.line_number ROWS UNBOUNDED PRECEDING) AS running
  FROM posted p JOIN balance b ON b.account_id=p.account_id WHERE p.accounting_date>=p_start
 )
 SELECT jsonb_build_object('recipe_only',true,'company_id',p_company,'fiscal_year_id',p_year,
 'fiscal_year_start',fy.start_date,'start_date',p_start,'end_date',p_end,'currency','MAD',
 'balance',coalesce((SELECT jsonb_agg(jsonb_build_object('account_id',account_id,'account_code',account_code,'account_name',account_name,
  'opening_debit',greatest(opening,0)::numeric(24,2)::text,'opening_credit',greatest(-opening,0)::numeric(24,2)::text,
  'movement_debit',md::numeric(24,2)::text,'movement_credit',mc::numeric(24,2)::text,
  'closing_debit',greatest(closing,0)::numeric(24,2)::text,'closing_credit',greatest(-closing,0)::numeric(24,2)::text)
  ORDER BY account_code COLLATE "C",account_id) FROM balance),'[]'::jsonb),
 'ledger',coalesce((SELECT jsonb_agg(jsonb_build_object('line_id',line_id,'entry_id',entry_id,'line_number',line_number,
  'account_id',account_id,'account_code',account_code,'account_name',account_name,'accounting_date',accounting_date,
  'entry_number',entry_number,'journal_code',journal_code,'entry_label',entry_label,'line_label',line_label,
  'debit',debit::numeric(24,2)::text,'credit',credit::numeric(24,2)::text,'running_balance',running::numeric(24,2)::text)
  ORDER BY account_code COLLATE "C",account_id,accounting_date,entry_id,line_number) FROM details),'[]'::jsonb)) INTO result;
 RETURN result;
END $$;
REVOKE ALL ON FUNCTION cloud4.ledger_report(bigint,bigint,date,date) FROM PUBLIC,diavifin_cloud4_operator;
GRANT EXECUTE ON FUNCTION cloud4.ledger_report(bigint,bigint,date,date) TO diavifin_v5_ledger_reader;
COMMIT;
