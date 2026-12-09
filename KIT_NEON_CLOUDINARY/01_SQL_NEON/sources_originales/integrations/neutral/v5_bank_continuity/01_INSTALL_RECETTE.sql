-- V5 Alpha: continuity across approved consecutive accounting years.
-- Append-only recipe; historic SQL files unchanged. PostgreSQL >=15, disposable synthetic database only.
BEGIN;
SET LOCAL search_path=pg_catalog;
SET LOCAL lock_timeout='5s';
DO $$ BEGIN
 IF current_database() !~ '^diavifin_test_normalized_cloud4(_[a-z0-9]+)?$' OR current_setting('server_version_num')::int<150000
 OR to_regclass('cloud4.opening_decision') IS NULL OR to_regclass('public.pilot_records') IS NOT NULL
 OR to_regprocedure('cloud4.bank_reconciliation_report(bigint,bigint,bigint,date)') IS NULL THEN
  RAISE EXCEPTION 'Isolated Cloud4 continuity recipe required'; END IF;
END $$;
ALTER FUNCTION cloud4.bank_reconciliation_report(bigint,bigint,bigint,date) RENAME TO bank_reconciliation_report_legacy;
ALTER FUNCTION cloud4.bank_match_validate(bigint,bigint,bigint,bigint,numeric,date,text) RENAME TO bank_match_validate_legacy;
REVOKE ALL ON FUNCTION cloud4.bank_reconciliation_report_legacy(bigint,bigint,bigint,date),cloud4.bank_match_validate_legacy(bigint,bigint,bigint,bigint,numeric,date,text) FROM PUBLIC,diavifin_v5_bank_operator,diavifin_cloud4_operator;
-- The carry is an immutable reference to the previous approved annual report. No fake transactions.
CREATE FUNCTION cloud4.bank_carry_evidence(p_company bigint,p_bank bigint,p_year bigint) RETURNS jsonb
LANGUAGE plpgsql SET search_path=pg_catalog AS $$
DECLARE prior jsonb; src bigint; opening_id bigint; previous_end date; first_day date; acc bigint; book_open numeric;
BEGIN
 SELECT r.source_year_id,d.entry_id INTO src,opening_id FROM cloud4.opening_request r JOIN cloud4.opening_decision d USING(company_id,request_id)
 WHERE (r.company_id,r.target_year_id)=(p_company,p_year) AND d.decision='approve';
 IF NOT FOUND THEN RETURN NULL; END IF;
 SELECT end_date INTO STRICT previous_end FROM core.fiscal_year WHERE (company_id,id)=(p_company,src) AND closed;
 SELECT start_date INTO STRICT first_day FROM core.fiscal_year WHERE (company_id,id)=(p_company,p_year);
 IF previous_end+1<>first_day THEN RAISE EXCEPTION 'Opening years no longer consecutive'; END IF;
 acc:=cloud4.bank_account_scope(p_company,p_bank);
 SELECT x.value INTO STRICT prior FROM cloud4.closing_request r JOIN cloud4.closing_decision d USING(company_id,request_id)
 CROSS JOIN LATERAL jsonb_array_elements(r.snapshot->'banks') x(value)
 WHERE (r.company_id,r.fiscal_year_id)=(p_company,src) AND r.period_id IS NULL AND d.decision='approve' AND (x.value->>'bank_account_id')::bigint=p_bank;
 IF (prior->>'account_id')::bigint<>acc OR (prior->>'difference')::numeric<>(prior->>'bank_unmatched_net')::numeric-(prior->>'book_unmatched_net')::numeric
 OR EXISTS(SELECT 1 FROM jsonb_array_elements(prior->'book_lines') x WHERE (x->>'residual')::numeric>0 AND x->>'eligibility'<>'eligible') THEN RAISE EXCEPTION 'Unverified bank carry evidence'; END IF;
 -- Recompute the source report at its original cutoff: later allocations must not change it.
 IF cloud4.bank_reconciliation_report(p_company,p_bank,src,previous_end) IS DISTINCT FROM prior THEN RAISE EXCEPTION 'Previous approved bank report changed'; END IF;
 IF NOT EXISTS(SELECT 1 FROM accounting.journal_entry e JOIN core.period p ON (p.company_id,p.id)=(e.company_id,e.period_id)
 WHERE (e.company_id,e.id,p.fiscal_year_id)=(p_company,opening_id,p_year) AND e.accounting_date=first_day AND e.posting_state='posted' AND e.validation_status='validated' AND e.deleted_at IS NULL) THEN RAISE EXCEPTION 'Approved opening entry unavailable'; END IF;
 SELECT coalesce(sum(debit-credit),0) INTO book_open FROM accounting.journal_line WHERE (company_id,entry_id,account_id)=(p_company,opening_id,acc) AND validation_status='validated' AND deleted_at IS NULL;
 IF book_open<>(prior->>'book_closing')::numeric THEN RAISE EXCEPTION 'Book opening differs from approved closing'; END IF;
 RETURN jsonb_build_object('source_year_id',src,'opening_entry_id',opening_id,'previous_end',previous_end,'prior',prior);
END $$;
CREATE FUNCTION cloud4.bank_reconciliation_report(p_company bigint,p_bank bigint,p_year bigint,p_asof date) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE fy core.fiscal_year%ROWTYPE; stmt treasury.bank_statement%ROWTYPE; acc bigint; first_open numeric; last_close numeric; next_date date; book jsonb; result jsonb; n integer:=0; book_close numeric; evidence jsonb; prior jsonb; book_open numeric; opening_id bigint; carry_bank numeric; carry_book numeric;
BEGIN
 PERFORM cloud4.actor(p_company,ARRAY['analyst','reviewer','director','auditor']); PERFORM cloud4.lock_company(p_company); PERFORM cloud4.actor(p_company,ARRAY['analyst','reviewer','director','auditor']);
 SELECT * INTO fy FROM core.fiscal_year WHERE (company_id,id)=(p_company,p_year) FOR SHARE;
 IF NOT FOUND OR p_asof IS NULL OR p_asof NOT BETWEEN fy.start_date AND fy.end_date OR p_asof NOT BETWEEN DATE '1900-01-01' AND DATE '2199-12-31' THEN RAISE EXCEPTION 'Invalid bank report cutoff' USING ERRCODE='22023'; END IF;
 evidence:=cloud4.bank_carry_evidence(p_company,p_bank,p_year);
 IF evidence IS NULL THEN RETURN cloud4.bank_reconciliation_report_legacy(p_company,p_bank,p_year,p_asof); END IF;
 prior:=evidence->'prior'; book_open:=(prior->>'book_closing')::numeric; opening_id:=(evidence->>'opening_entry_id')::bigint;
 carry_bank:=(prior->>'bank_unmatched_net')::numeric; carry_book:=(prior->>'book_unmatched_net')::numeric;
 acc:=cloud4.bank_account_scope(p_company,p_bank);
 PERFORM cloud4.bank_projection_check(p_company,p_bank,acc);
 next_date:=fy.start_date;
 FOR stmt IN SELECT * FROM treasury.bank_statement WHERE (company_id,bank_account_id)=(p_company,p_bank) AND deleted_at IS NULL AND start_date<=p_asof AND end_date>=fy.start_date ORDER BY start_date,id LOOP
  n:=n+1;
  IF n>366 OR stmt.start_date<>next_date OR stmt.end_date>p_asof OR (last_close IS NOT NULL AND stmt.opening_balance<>last_close) THEN RAISE EXCEPTION 'Missing, overlapping or discontinuous statement coverage' USING ERRCODE='23514'; END IF;
  PERFORM cloud4.bank_statement_check(p_company,stmt.id,p_bank);
  first_open:=coalesce(first_open,stmt.opening_balance); last_close:=stmt.closing_balance; next_date:=stmt.end_date+1;
 END LOOP;
 IF first_open IS DISTINCT FROM (prior->>'bank_closing')::numeric THEN RAISE EXCEPTION 'Statement opening differs from approved previous closing'; END IF;
 IF n=0 OR next_date<>p_asof+1 THEN RAISE EXCEPTION 'Report requires continuous statements from fiscal year start to cutoff' USING ERRCODE='23514'; END IF;
 IF (SELECT count(*) FROM treasury.bank_transaction t JOIN treasury.bank_statement s ON (s.company_id,s.id)=(t.company_id,t.statement_id) WHERE t.company_id=p_company AND s.bank_account_id=p_bank AND s.deleted_at IS NULL AND s.start_date>=fy.start_date AND s.end_date<=p_asof)>10000 OR (SELECT count(*) FROM cloud4.bank_active(p_company,p_bank,p_asof) WHERE fiscal_year_id=p_year)>10000 THEN RAISE EXCEPTION 'Alpha bank report capacity exceeded' USING ERRCODE='54000'; END IF;
 -- Refuse rounding on raw book lines before using the existing ledger report.
 IF EXISTS(SELECT 1 FROM accounting.journal_line l JOIN accounting.journal_entry e ON (e.company_id,e.id)=(l.company_id,l.entry_id)
 WHERE l.company_id=p_company AND l.account_id=acc AND e.accounting_date BETWEEN fy.start_date AND p_asof AND e.posting_state='posted' AND e.validation_status='validated'
 AND (l.debit<>round(l.debit,2) OR l.credit<>round(l.credit,2) OR (l.debit>0)=(l.credit>0))) THEN RAISE EXCEPTION 'Non-centime or invalid bank accounting line' USING ERRCODE='23514'; END IF;
 book:=cloud4.ledger_report(p_company,p_year,fy.start_date,p_asof);
 SELECT (b->>'closing_debit')::numeric-(b->>'closing_credit')::numeric INTO book_close FROM jsonb_array_elements(book->'balance') b WHERE (b->>'account_id')::bigint=acc;
 IF book_close IS NULL THEN RAISE EXCEPTION 'Bank ledger account unavailable' USING ERRCODE='23514'; END IF;
 WITH active AS MATERIALIZED(SELECT * FROM cloud4.bank_active(p_company,p_bank,p_asof) WHERE fiscal_year_id=p_year),
 bank_used AS (SELECT bank_transaction_id,sum(amount) AS allocated FROM active GROUP BY bank_transaction_id),
 book_used AS (SELECT journal_line_id,sum(amount) AS allocated FROM active GROUP BY journal_line_id),
 bank_rows AS MATERIALIZED (
 SELECT t.id AS id,t.statement_id,t.operation_date AS day,t.value_date,t.original_label AS label,t.bank_reference,t.cheque_number,t.credit::numeric-t.debit::numeric AS signed_amount,
 coalesce(u.allocated,0) AS allocated,abs(t.credit-t.debit)-coalesce(u.allocated,0) AS residual
 FROM treasury.bank_transaction t JOIN treasury.bank_statement s ON (s.company_id,s.id)=(t.company_id,t.statement_id) LEFT JOIN bank_used u ON u.bank_transaction_id=t.id
 WHERE t.company_id=p_company AND s.bank_account_id=p_bank AND s.deleted_at IS NULL AND s.start_date>=fy.start_date AND s.end_date<=p_asof
 UNION ALL
 SELECT (x->>'id')::bigint,(x->>'statement_id')::bigint,(x->>'date')::date,(x->>'value_date')::date,x->>'label',x->>'bank_reference',x->>'cheque_number',
 sign((x->>'signed_amount')::numeric)*(x->>'residual')::numeric,coalesce(u.allocated,0),(x->>'residual')::numeric-coalesce(u.allocated,0)
 FROM jsonb_array_elements(prior->'bank_lines') x LEFT JOIN bank_used u ON u.bank_transaction_id=(x->>'id')::bigint
 WHERE (x->>'residual')::numeric>0
 ), book_rows AS MATERIALIZED (
 SELECT l.id AS id,e.id AS entry_id,e.accounting_date AS day,l.label,e.entry_number,l.debit::numeric-l.credit::numeric AS signed_amount,
 coalesce(u.allocated,0) AS allocated,abs(l.debit-l.credit)-coalesce(u.allocated,0) AS residual,
 CASE WHEN l.foreign_currency_code IS NOT NULL OR l.foreign_amount IS NOT NULL OR l.fx_rate IS NOT NULL OR nullif(btrim(l.matching_code),'') IS NOT NULL THEN 'blocked'
 WHEN EXISTS(SELECT 1 FROM cloud4.reversal_link r WHERE r.company_id=p_company AND (r.original_entry_id=e.id OR r.reversal_entry_id=e.id)) THEN 'blocked' ELSE 'eligible' END AS eligibility
 FROM accounting.journal_line l JOIN accounting.journal_entry e ON (e.company_id,e.id)=(l.company_id,l.entry_id) LEFT JOIN book_used u ON u.journal_line_id=l.id
 WHERE l.company_id=p_company AND l.account_id=acc AND e.accounting_date BETWEEN fy.start_date AND p_asof AND e.posting_state='posted' AND e.validation_status='validated' AND e.deleted_at IS NULL AND l.deleted_at IS NULL AND l.validation_status='validated' AND e.id<>opening_id
 UNION ALL
 SELECT (x->>'id')::bigint,(x->>'entry_id')::bigint,(x->>'date')::date,x->>'label',x->>'entry_number',
 sign((x->>'signed_amount')::numeric)*(x->>'residual')::numeric,coalesce(u.allocated,0),(x->>'residual')::numeric-coalesce(u.allocated,0),x->>'eligibility'
 FROM jsonb_array_elements(prior->'book_lines') x LEFT JOIN book_used u ON u.journal_line_id=(x->>'id')::bigint
 WHERE (x->>'residual')::numeric>0
 )
 SELECT jsonb_build_object('recipe_only',true,'company_id',p_company,'bank_account_id',p_bank,'account_id',acc,'fiscal_year_id',p_year,'as_of',p_asof,'fiscal_year_start',fy.start_date,'currency','MAD',
 'source_year_id',(evidence->>'source_year_id')::bigint,'opening_entry_id',opening_id,'book_opening',book_open::numeric(24,2)::text,'carry_bank_net',carry_bank::numeric(24,2)::text,'carry_book_net',carry_book::numeric(24,2)::text,
 'statement_count',n,'bank_opening',first_open::numeric(24,2)::text,'bank_closing',last_close::numeric(24,2)::text,'book_closing',book_close::numeric(24,2)::text,'difference',(last_close-book_close)::numeric(24,2)::text,
 'bank_unmatched_net',coalesce((SELECT sum(sign(signed_amount)*residual) FROM bank_rows),0)::numeric(24,2)::text,
 'book_unmatched_net',coalesce((SELECT sum(sign(signed_amount)*residual) FROM book_rows),0)::numeric(24,2)::text,
 'invalid',EXISTS(SELECT 1 FROM bank_rows WHERE residual<0) OR EXISTS(SELECT 1 FROM book_rows WHERE residual<0 OR (eligibility='blocked' AND allocated>0))
 OR EXISTS(SELECT 1 FROM active x LEFT JOIN bank_rows b ON b.id=x.bank_transaction_id LEFT JOIN book_rows l ON l.id=x.journal_line_id WHERE b.id IS NULL OR l.id IS NULL OR sign(b.signed_amount)<>sign(l.signed_amount))
 OR first_open+coalesce((SELECT sum(signed_amount) FROM bank_rows WHERE day>=fy.start_date),0)<>last_close
 OR book_open+coalesce((SELECT sum(signed_amount) FROM book_rows WHERE day>=fy.start_date),0)<>book_close
 OR carry_bank<>coalesce((SELECT sum(signed_amount) FROM bank_rows WHERE day<fy.start_date),0)
 OR carry_book<>coalesce((SELECT sum(signed_amount) FROM book_rows WHERE day<fy.start_date),0)
 OR (SELECT count(*) FROM bank_rows)>10000 OR (SELECT count(*) FROM book_rows)>10000
 OR (SELECT count(*) FROM bank_rows)<>(SELECT count(DISTINCT id) FROM bank_rows)
 OR (SELECT count(*) FROM book_rows)<>(SELECT count(DISTINCT id) FROM book_rows),
 'bank_lines',coalesce((SELECT jsonb_agg(jsonb_build_object('id',id,'statement_id',statement_id,'date',day,'value_date',value_date,'label',label,'bank_reference',bank_reference,'cheque_number',cheque_number,'signed_amount',signed_amount::numeric(24,2)::text,'allocated',allocated::numeric(24,2)::text,'residual',residual::numeric(24,2)::text) ORDER BY day,id) FROM bank_rows),'[]'::jsonb),
 'book_lines',coalesce((SELECT jsonb_agg(jsonb_build_object('id',id,'entry_id',entry_id,'date',day,'entry_number',entry_number,'label',label,'eligibility',eligibility,'signed_amount',signed_amount::numeric(24,2)::text,'allocated',allocated::numeric(24,2)::text,'residual',residual::numeric(24,2)::text) ORDER BY day,id) FROM book_rows),'[]'::jsonb),
 'allocations',coalesce((SELECT jsonb_agg(jsonb_build_object('request_id',request_id,'reconciliation_id',reconciliation_id,'bank_transaction_id',bank_transaction_id,'journal_line_id',journal_line_id,'amount',amount::numeric(24,2)::text) ORDER BY request_id COLLATE "C") FROM active),'[]'::jsonb)) INTO result;
 IF (result->>'invalid')::boolean OR (result->>'difference')::numeric<>(result->>'bank_unmatched_net')::numeric-(result->>'book_unmatched_net')::numeric THEN RAISE EXCEPTION 'Bank report residual/projection or ledger reconciliation failed' USING ERRCODE='23514'; END IF;
 RETURN result-'invalid';
END $$;
CREATE FUNCTION cloud4.bank_match_validate(p_company bigint,p_bank bigint,p_tx bigint,p_line bigint,p_amount numeric,p_on date,p_original text)
RETURNS bigint LANGUAGE plpgsql SET search_path=pg_catalog AS $$
DECLARE acc bigint; v record; month_id bigint; used_bank numeric; used_book numeric; target core.fiscal_year%ROWTYPE; evidence jsonb; prior jsonb; old_bank jsonb; old_book jsonb;
BEGIN
 IF p_amount IS NULL OR NOT(p_amount>0 AND p_amount<10000000000000000) OR p_amount<>round(p_amount,2) OR p_on IS NULL OR p_on NOT BETWEEN DATE '1900-01-01' AND DATE '2199-12-31' THEN
  RAISE EXCEPTION 'Invalid bank reconciliation amount/date' USING ERRCODE='22023'; END IF;
 SELECT * INTO STRICT target FROM core.fiscal_year WHERE company_id=p_company AND p_on BETWEEN start_date AND end_date;
 evidence:=cloud4.bank_carry_evidence(p_company,p_bank,target.id);
 IF evidence IS NULL THEN RETURN cloud4.bank_match_validate_legacy(p_company,p_bank,p_tx,p_line,p_amount,p_on,p_original); END IF;
 prior:=evidence->'prior';
 IF NOT EXISTS(SELECT 1 FROM treasury.bank_statement s WHERE (s.company_id,s.bank_account_id)=(p_company,p_bank) AND s.start_date=target.start_date AND s.validation_status='validated' AND s.deleted_at IS NULL AND s.opening_balance=(prior->>'bank_closing')::numeric) THEN RAISE EXCEPTION 'Verified first statement opening required'; END IF;
 SELECT x.value INTO old_bank FROM jsonb_array_elements(prior->'bank_lines') x(value) WHERE (x.value->>'id')::bigint=p_tx AND (x.value->>'residual')::numeric>0;
 SELECT x.value INTO old_book FROM jsonb_array_elements(prior->'book_lines') x(value) WHERE (x.value->>'id')::bigint=p_line AND (x.value->>'residual')::numeric>0 AND x.value->>'eligibility'='eligible';
 acc:=cloud4.bank_account_scope(p_company,p_bank);
 PERFORM cloud4.bank_projection_check(p_company,p_bank,acc);
 SELECT t.statement_id,CASE WHEN old_bank IS NOT NULL THEN (old_bank->>'residual')::numeric ELSE abs(t.credit-t.debit) END AS bank_amount,
 CASE WHEN old_book IS NOT NULL THEN (old_book->>'residual')::numeric ELSE abs(l.debit-l.credit) END AS book_amount,target.id AS year_id INTO v
 FROM treasury.bank_transaction t JOIN treasury.bank_statement s ON (s.company_id,s.id)=(t.company_id,t.statement_id)
 JOIN accounting.journal_line l ON (l.company_id,l.id)=(t.company_id,p_line)
 JOIN accounting.journal_entry e ON (e.company_id,e.id)=(l.company_id,l.entry_id)
 JOIN core.period p ON (p.company_id,p.id)=(e.company_id,e.period_id)
 JOIN core.fiscal_year y ON (y.company_id,y.id)=(p.company_id,p.fiscal_year_id)
 WHERE (t.company_id,t.id,s.bank_account_id,l.account_id)=(p_company,p_tx,p_bank,acc)
 AND t.deleted_at IS NULL AND t.validation_status='validated' AND t.operation_date BETWEEN s.start_date AND s.end_date
 AND l.deleted_at IS NULL AND l.validation_status='validated' AND e.deleted_at IS NULL AND e.validation_status='validated' AND e.posting_state='posted'
 AND ((t.credit>0 AND t.debit=0 AND l.debit>0 AND l.credit=0) OR (t.debit>0 AND t.credit=0 AND l.credit>0 AND l.debit=0))
 AND l.debit=round(l.debit,2) AND l.credit=round(l.credit,2) AND t.credit=round(t.credit,2) AND t.debit=round(t.debit,2)
 AND l.foreign_currency_code IS NULL AND l.foreign_amount IS NULL AND l.fx_rate IS NULL AND nullif(btrim(l.matching_code),'') IS NULL
 AND e.accounting_date BETWEEN p.start_date AND p.end_date AND e.accounting_date BETWEEN y.start_date AND y.end_date
 AND ((y.id=target.id AND e.accounting_date BETWEEN target.start_date AND p_on AND e.id<>(evidence->>'opening_entry_id')::bigint)
 OR (old_book IS NOT NULL AND e.accounting_date<target.start_date AND e.accounting_date=(old_book->>'date')::date AND sign(l.debit-l.credit)=sign((old_book->>'signed_amount')::numeric)))
 AND ((t.operation_date BETWEEN target.start_date AND p_on AND s.start_date>=target.start_date AND s.end_date<=target.end_date)
 OR (old_bank IS NOT NULL AND t.operation_date<target.start_date AND t.operation_date=(old_bank->>'date')::date AND sign(t.credit-t.debit)=sign((old_bank->>'signed_amount')::numeric)))
 AND (old_bank IS NULL OR (old_bank->>'residual')::numeric<=abs(t.credit-t.debit))
 AND (old_book IS NULL OR (old_book->>'residual')::numeric<=abs(l.debit-l.credit))
 AND NOT EXISTS(SELECT 1 FROM cloud4.reversal_link r WHERE r.company_id=p_company AND (r.original_entry_id=e.id OR r.reversal_entry_id=e.id))
 FOR SHARE OF t,s,l,e,p,y;
 IF NOT FOUND THEN RAISE EXCEPTION 'Bank and book sides, dates, currency, posting or scope incompatible' USING ERRCODE='23514'; END IF;
 PERFORM cloud4.bank_statement_check(p_company,v.statement_id,p_bank);
 SELECT id INTO month_id FROM core.period WHERE (company_id,fiscal_year_id)=(p_company,v.year_id) AND period_type='month' AND p_on BETWEEN start_date AND end_date;
 IF NOT FOUND OR EXISTS(SELECT 1 FROM core.fiscal_year y WHERE y.company_id=p_company AND y.id<>v.year_id AND p_on BETWEEN y.start_date AND y.end_date) THEN RAISE EXCEPTION 'Bank reconciliation effective month unavailable or ambiguous' USING ERRCODE='23514'; END IF;
 PERFORM cloud4.require_open(p_company,month_id,p_on);
 IF EXISTS(SELECT 1 FROM cloud4.bank_match_request q JOIN cloud4.bank_match_decision d USING(company_id,request_id) WHERE q.company_id=p_company AND d.decision='approve' AND q.effective_on>p_on AND (q.bank_transaction_id=p_tx OR q.journal_line_id=p_line)) THEN RAISE EXCEPTION 'Bank reconciliation chronology conflict' USING ERRCODE='23514'; END IF;
 IF p_original IS NULL THEN
  SELECT coalesce(sum(amount) FILTER(WHERE bank_transaction_id=p_tx),0),coalesce(sum(amount) FILTER(WHERE journal_line_id=p_line),0)
   INTO used_bank,used_book FROM cloud4.bank_active(p_company,p_bank,p_on) WHERE fiscal_year_id=target.id;
  IF used_bank+p_amount>v.bank_amount OR used_book+p_amount>v.book_amount THEN RAISE EXCEPTION 'Allocation exceeds bank or book residual' USING ERRCODE='23514'; END IF;
 ELSE
  IF NOT EXISTS(SELECT 1 FROM cloud4.bank_active(p_company,p_bank,p_on) a WHERE a.request_id=p_original AND a.fiscal_year_id=v.year_id AND a.bank_transaction_id=p_tx AND a.journal_line_id=p_line AND a.amount=p_amount) THEN RAISE EXCEPTION 'Original allocation is no longer active' USING ERRCODE='23514'; END IF;
 END IF;
 RETURN v.year_id;
END $$;
CREATE OR REPLACE FUNCTION cloud4.opening_preview(p_company bigint,p_source bigint,p_target bigint,p_journal bigint) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE src core.fiscal_year%ROWTYPE; dst core.fiscal_year%ROWTYPE; cr cloud4.closing_request%ROWTYPE;
 first_period bigint; b jsonb; a jsonb; rows jsonb; gross_d numeric; gross_c numeric;
BEGIN
 PERFORM cloud4.actor(p_company,ARRAY['analyst','reviewer','director','auditor']); PERFORM cloud4.lock_company(p_company);
 PERFORM cloud4.actor(p_company,ARRAY['analyst','reviewer','director','auditor']);
 SELECT * INTO STRICT src FROM core.fiscal_year WHERE (company_id,id)=(p_company,p_source) FOR SHARE;
 SELECT * INTO STRICT dst FROM core.fiscal_year WHERE (company_id,id)=(p_company,p_target) FOR SHARE;
 IF NOT src.closed OR dst.closed OR src.end_date+1<>dst.start_date OR src.start_date<DATE '1900-01-01' OR dst.end_date>DATE '2199-12-31'
 OR EXISTS(SELECT 1 FROM core.fiscal_year y WHERE y.company_id=p_company AND y.id NOT IN (p_source,p_target) AND y.start_date<=dst.end_date AND y.end_date>=src.start_date) THEN
  RAISE EXCEPTION 'Consecutive closed/open non-overlapping years required'; END IF;
 SELECT r.* INTO STRICT cr FROM cloud4.closing_request r JOIN cloud4.closing_decision d USING(company_id,request_id)
 WHERE (r.company_id,r.fiscal_year_id)=(p_company,p_source) AND r.period_id IS NULL AND d.decision='approve';
 SELECT id INTO STRICT first_period FROM core.period WHERE (company_id,fiscal_year_id)=(p_company,p_target) AND period_type='month' AND start_date=dst.start_date AND NOT closed;
 PERFORM cloud4.require_open(p_company,first_period,dst.start_date);
 IF (SELECT count(*) FROM core.period WHERE (company_id,fiscal_year_id)=(p_company,p_target)) NOT BETWEEN 1 AND 24
 OR (SELECT max(end_date) FROM core.period WHERE (company_id,fiscal_year_id)=(p_company,p_target)) IS DISTINCT FROM dst.end_date
 OR EXISTS(SELECT 1 FROM (SELECT p.*,lag(end_date,1,dst.start_date-1) OVER(ORDER BY start_date,id) AS prior_end FROM core.period p WHERE (p.company_id,p.fiscal_year_id)=(p_company,p_target)) q
 WHERE q.period_type<>'month' OR q.start_date<>q.prior_end+1 OR q.end_date<>least(dst.end_date,(date_trunc('month',q.start_date::timestamp)+interval '1 month - 1 day')::date)) THEN
  RAISE EXCEPTION 'Complete target monthly calendar required'; END IF;
 IF EXISTS(SELECT 1 FROM core.period WHERE (company_id,fiscal_year_id)=(p_company,p_target) AND closed)
 OR EXISTS(SELECT 1 FROM accounting.journal_entry e JOIN core.period p ON (p.company_id,p.id)=(e.company_id,e.period_id) WHERE (p.company_id,p.fiscal_year_id)=(p_company,p_target))
 OR EXISTS(SELECT 1 FROM accounting.journal_entry e WHERE e.company_id=p_company AND e.accounting_date BETWEEN dst.start_date AND dst.end_date) THEN
  RAISE EXCEPTION 'Target exercise must have no entries or closed periods'; END IF;
 PERFORM 1 FROM accounting.journal WHERE (company_id,id)=(p_company,p_journal) AND journal_type='opening' AND validation_status='validated' AND deleted_at IS NULL FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'Validated opening journal required'; END IF;
 b:=cloud4.ledger_report(p_company,p_source,src.start_date,src.end_date);
 a:=cloud4.aging_report(p_company,p_source,src.end_date);
 IF b IS DISTINCT FROM cr.snapshot->'ledger' OR a IS DISTINCT FROM cr.snapshot->'aging' THEN RAISE EXCEPTION 'Annual evidence changed'; END IF;
 -- Validate the current bank evidence as well, including the scope of active banks.
 IF (SELECT count(*) FROM treasury.bank_account k WHERE k.company_id=p_company AND k.active AND k.deleted_at IS NULL)<>jsonb_array_length(cr.snapshot->'banks')
 OR EXISTS(SELECT 1 FROM jsonb_array_elements(cr.snapshot->'banks') k WHERE NOT EXISTS(SELECT 1 FROM treasury.bank_account t WHERE (t.company_id,t.id)=(p_company,(k->>'bank_account_id')::bigint) AND t.active AND t.deleted_at IS NULL) OR cloud4.bank_reconciliation_report(p_company,(k->>'bank_account_id')::bigint,p_source,src.end_date) IS DISTINCT FROM k) THEN RAISE EXCEPTION 'Annual bank evidence changed'; END IF;
 -- The approved closing must explain the difference completely, including carry items.
 IF EXISTS(SELECT 1 FROM jsonb_array_elements(cr.snapshot->'banks') k WHERE
 (k->>'difference')::numeric<>(k->>'bank_unmatched_net')::numeric-(k->>'book_unmatched_net')::numeric
 OR EXISTS(SELECT 1 FROM jsonb_array_elements(k->'book_lines') x WHERE (x->>'residual')::numeric>0 AND x->>'eligibility'<>'eligible')) THEN
  RAISE EXCEPTION 'Unexplained opening difference or blocked bank carry item'; END IF;
 IF EXISTS(SELECT 1 FROM jsonb_array_elements(b->'balance') x JOIN accounting.account ac ON (ac.company_id,ac.id)=(p_company,(x->>'account_id')::bigint)
 WHERE ((x->>'closing_debit')::numeric<>(x->>'closing_credit')::numeric) AND
 (ac.code !~ '^[1-5][0-9]{3,15}$' OR ac.account_class<>left(ac.code,1) OR ac.nature NOT IN ('asset','liability','equity') OR NOT ac.active OR ac.validation_status<>'validated' OR ac.deleted_at IS NOT NULL OR ac.auxiliary_type='other'
 OR (EXISTS(SELECT 1 FROM treasury.bank_account k WHERE (k.company_id,k.account_id)=(p_company,ac.id) AND k.deleted_at IS NULL) AND NOT EXISTS(SELECT 1 FROM jsonb_array_elements(cr.snapshot->'banks') k WHERE (k->>'account_id')::bigint=ac.id AND ac.auxiliary_type IS NULL)))) THEN
  RAISE EXCEPTION 'Nonzero result, unsupported/inactive account or unverified bank mapping; review closing'; END IF;
 IF EXISTS(SELECT 1 FROM jsonb_array_elements(a->'lines') x WHERE (x->>'residual')::numeric<>0 AND (x->>'eligibility'<>'eligible' OR x->>'due_date' IS NULL AND ((x->>'party_type'='customer' AND (x->>'debit')::numeric>0) OR (x->>'party_type'='supplier' AND (x->>'credit')::numeric>0)))) THEN
  RAISE EXCEPTION 'Unresolved auxiliary line or missing due date'; END IF;
 IF EXISTS(SELECT 1 FROM accounting.journal_line l JOIN accounting.journal_entry e ON (e.company_id,e.id)=(l.company_id,l.entry_id)
 JOIN accounting.account ac ON (ac.company_id,ac.id)=(l.company_id,l.account_id)
 WHERE e.company_id=p_company AND e.accounting_date BETWEEN src.start_date AND src.end_date AND e.posting_state='posted' AND e.validation_status='validated' AND left(ac.code,1) IN ('1','2','3','4','5') AND l.deleted_at IS NULL
 AND (l.foreign_currency_code IS NOT NULL OR l.foreign_amount IS NOT NULL OR l.fx_rate IS NOT NULL OR l.project_id IS NOT NULL OR l.cost_center_id IS NOT NULL OR l.establishment_id IS NOT NULL
 OR (ac.auxiliary_type IS DISTINCT FROM 'customer' AND ac.auxiliary_type IS DISTINCT FROM 'supplier' AND (l.auxiliary_code IS NOT NULL OR l.due_date IS NOT NULL OR l.matching_code IS NOT NULL)))) THEN
  RAISE EXCEPTION 'Unsupported dimensional or foreign currency opening'; END IF;
 WITH proposed AS (
 SELECT ac.id account_id,ac.code account_code,NULL::bigint source_line_id,NULL::bigint party_id,NULL::text auxiliary_code,NULL::date due_date,
 (x->>'closing_debit')::numeric debit,(x->>'closing_credit')::numeric credit
 FROM jsonb_array_elements(b->'balance') x JOIN accounting.account ac ON (ac.company_id,ac.id)=(p_company,(x->>'account_id')::bigint)
 WHERE ac.auxiliary_type IS DISTINCT FROM 'customer' AND ac.auxiliary_type IS DISTINCT FROM 'supplier' AND (x->>'closing_debit')::numeric<>(x->>'closing_credit')::numeric
 UNION ALL
 SELECT ac.id,ac.code,(x->>'line_id')::bigint,(x->>'party_id')::bigint,x->>'auxiliary_code',(x->>'due_date')::date,
 CASE WHEN (x->>'debit')::numeric>0 THEN (x->>'residual')::numeric ELSE 0 END,
 CASE WHEN (x->>'credit')::numeric>0 THEN (x->>'residual')::numeric ELSE 0 END
 FROM jsonb_array_elements(a->'lines') x JOIN accounting.account ac ON (ac.company_id,ac.id)=(p_company,(x->>'account_id')::bigint)
 WHERE (x->>'residual')::numeric>0
 )
 SELECT coalesce(jsonb_agg(jsonb_build_object('account_id',account_id,'account_code',account_code,'source_line_id',source_line_id,'party_id',party_id,'auxiliary_code',auxiliary_code,'due_date',due_date,'debit',debit::numeric(24,2)::text,'credit',credit::numeric(24,2)::text) ORDER BY account_id,source_line_id NULLS FIRST),'[]'::jsonb),coalesce(sum(debit),0),coalesce(sum(credit),0) INTO rows,gross_d,gross_c FROM proposed;
 IF jsonb_array_length(rows) NOT BETWEEN 2 AND 500 OR gross_d<>gross_c OR gross_d<=0 OR (SELECT count(DISTINCT x->>'account_id') FROM jsonb_array_elements(rows) x)<2
 OR EXISTS(SELECT 1 FROM jsonb_array_elements(rows) x JOIN accounting.account ac ON (ac.company_id,ac.id)=(p_company,(x->>'account_id')::bigint) WHERE ac.code !~ '^[1-5][0-9]{3,15}$' OR ac.account_class<>left(ac.code,1) OR ac.nature NOT IN ('asset','liability','equity') OR NOT ac.active OR ac.deleted_at IS NOT NULL OR ac.validation_status<>'validated' OR greatest((x->>'debit')::numeric,(x->>'credit')::numeric)>=10000000000000000 OR (EXISTS(SELECT 1 FROM treasury.bank_account k WHERE (k.company_id,k.account_id)=(p_company,ac.id) AND k.deleted_at IS NULL) AND NOT EXISTS(SELECT 1 FROM jsonb_array_elements(cr.snapshot->'banks') k WHERE (k->>'account_id')::bigint=ac.id AND ac.auxiliary_type IS NULL)))
 OR EXISTS(SELECT 1 FROM jsonb_array_elements(b->'balance') x WHERE (x->>'closing_debit')::numeric-(x->>'closing_credit')::numeric<>coalesce((SELECT sum((r->>'debit')::numeric-(r->>'credit')::numeric) FROM jsonb_array_elements(rows) r WHERE r->>'account_id'=x->>'account_id'),0)) THEN
  RAISE EXCEPTION 'Opening plan not balanced or inconsistent with closing accounts'; END IF;
 RETURN jsonb_build_object('recipe_only',true,'currency','MAD','company_id',p_company,'source_year_id',p_source,'target_year_id',p_target,'closure_request_id',cr.request_id,'journal_id',p_journal,'period_id',first_period,'opening_date',dst.start_date,'total_debit',gross_d::numeric(24,2)::text,'total_credit',gross_c::numeric(24,2)::text,'lines',rows);
END $$;
CREATE FUNCTION cloud4.ledger_report_opening(p_company bigint,p_year bigint,p_start date,p_end date) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE raw jsonb; eid bigint; balance_rows jsonb; detail_rows jsonb;
BEGIN
 raw:=cloud4.ledger_report(p_company,p_year,p_start,p_end);
 IF p_start<>(raw->>'fiscal_year_start')::date THEN RETURN raw; END IF;
 SELECT entry_id INTO eid FROM cloud4.opening_decision WHERE (company_id,target_year_id)=(p_company,p_year) AND decision='approve';
 IF NOT FOUND THEN RETURN raw; END IF;
 IF NOT EXISTS(SELECT 1 FROM jsonb_array_elements(raw->'ledger') x WHERE (x->>'entry_id')::bigint=eid AND (x->>'accounting_date')::date=p_start)
 OR EXISTS(SELECT 1 FROM jsonb_array_elements(raw->'ledger') x WHERE (x->>'entry_id')::bigint=eid AND (x->>'accounting_date')::date<>p_start) THEN RAISE EXCEPTION 'Approved opening entry missing or invalid'; END IF;
 WITH a AS (SELECT (x->>'account_id')::bigint account_id,sum((x->>'debit')::numeric) d,sum((x->>'credit')::numeric) c FROM jsonb_array_elements(raw->'ledger') x WHERE (x->>'entry_id')::bigint=eid GROUP BY 1),
 b AS (SELECT x.value item,coalesce(a.d,0) d,coalesce(a.c,0) c FROM jsonb_array_elements(raw->'balance') x(value) LEFT JOIN a ON a.account_id=(x.value->>'account_id')::bigint)
 SELECT coalesce(jsonb_agg(item||jsonb_build_object('opening_debit',greatest(d-c,0)::numeric(24,2)::text,'opening_credit',greatest(c-d,0)::numeric(24,2)::text,
 'movement_debit',((item->>'movement_debit')::numeric-d)::numeric(24,2)::text,'movement_credit',((item->>'movement_credit')::numeric-c)::numeric(24,2)::text) ORDER BY (item->>'account_code') COLLATE "C",(item->>'account_id')::bigint),'[]'::jsonb) INTO balance_rows FROM b;
 WITH l AS (SELECT value item FROM jsonb_array_elements(raw->'ledger') WHERE (value->>'entry_id')::bigint<>eid),
 detail AS (SELECT l.item, (b->>'opening_debit')::numeric-(b->>'opening_credit')::numeric+sum((l.item->>'debit')::numeric-(l.item->>'credit')::numeric) OVER(PARTITION BY l.item->>'account_id' ORDER BY l.item->>'accounting_date',(l.item->>'entry_id')::bigint,(l.item->>'line_number')::bigint ROWS UNBOUNDED PRECEDING) running
 FROM l JOIN jsonb_array_elements(balance_rows) b ON b->>'account_id'=l.item->>'account_id')
 SELECT coalesce(jsonb_agg(item||jsonb_build_object('running_balance',running::numeric(24,2)::text) ORDER BY (item->>'account_code') COLLATE "C",(item->>'account_id')::bigint,item->>'accounting_date',(item->>'entry_id')::bigint,(item->>'line_number')::bigint),'[]'::jsonb) INTO detail_rows FROM detail;
 RETURN raw||jsonb_build_object('balance',balance_rows,'ledger',detail_rows);
END $$;
REVOKE ALL ON FUNCTION cloud4.bank_carry_evidence(bigint,bigint,bigint),cloud4.bank_match_validate(bigint,bigint,bigint,bigint,numeric,date,text),cloud4.bank_reconciliation_report(bigint,bigint,bigint,date),cloud4.ledger_report_opening(bigint,bigint,date,date) FROM PUBLIC,diavifin_cloud4_operator,diavifin_v5_bank_operator,diavifin_v5_ledger_reader;
GRANT EXECUTE ON FUNCTION cloud4.bank_reconciliation_report(bigint,bigint,bigint,date) TO diavifin_v5_bank_operator;
GRANT EXECUTE ON FUNCTION cloud4.ledger_report_opening(bigint,bigint,date,date) TO diavifin_v5_ledger_reader;
COMMIT;
