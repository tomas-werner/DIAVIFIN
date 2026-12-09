-- V5 Alpha: automatic numbering of synthetic monthly journal submissions only.
-- Never install on a pilot or production database.
BEGIN;
SET LOCAL search_path=pg_catalog;
SET LOCAL lock_timeout='5s';
DO $$ BEGIN
 IF current_database() !~ '^diavifin_test_normalized_cloud4(_[a-z0-9]+)?$'
 OR current_setting('server_version_num')::int<150000
 OR to_regclass('cloud4.login_scope') IS NULL OR to_regclass('public.pilot_records') IS NOT NULL
 OR to_regprocedure('cloud4.acctreview_create_calendar(bigint,text,date,date)') IS NULL
 OR EXISTS(SELECT 1 FROM core.organization) THEN
  RAISE EXCEPTION 'Fresh isolated Cloud4 recipe required';
 END IF;
END $$;
CREATE ROLE diavifin_v5_number_operator NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
GRANT USAGE ON SCHEMA cloud4 TO diavifin_v5_number_operator;
CREATE FUNCTION cloud4.submit_numbered(p_company bigint,p_request text,p_journal bigint,p_period bigint,p_date date,p_label text,p_lines jsonb)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE who bigint; s cloud4.submission%ROWTYPE; e accounting.journal_entry%ROWTYPE;
        number_text text; next_seq bigint; eid bigint; body jsonb; actual jsonb;
        replayed boolean; expected_status text; expected_posting text;
BEGIN
 who:=cloud4.actor(p_company,ARRAY['analyst']);
 PERFORM cloud4.lock_company(p_company);
 who:=cloud4.actor(p_company,ARRAY['analyst']);
 IF p_request IS NULL OR p_request !~ '^v5auto_[A-Za-z0-9_-]{1,73}$'
 OR p_journal IS NULL OR p_journal NOT BETWEEN 1 AND 999999999999999999
 OR p_period IS NULL OR p_period NOT BETWEEN 1 AND 999999999999999999
 OR p_date IS NULL OR p_date NOT BETWEEN DATE '1900-01-01' AND DATE '2199-12-31'
 OR p_label IS NULL OR length(btrim(p_label)) NOT BETWEEN 1 AND 240 OR length(p_label)>240
 OR jsonb_typeof(p_lines) IS DISTINCT FROM 'array' THEN
   RAISE EXCEPTION 'Invalid numbered submission' USING ERRCODE='22023';
 END IF;
 IF jsonb_array_length(p_lines) NOT BETWEEN 2 AND 500 THEN
   RAISE EXCEPTION 'Invalid numbered line count' USING ERRCODE='22023';
 END IF;
 SELECT * INTO s FROM cloud4.submission WHERE (company_id,request_id)=(p_company,p_request) FOR UPDATE;
 replayed:=FOUND;
 IF replayed THEN
  IF s.author_id<>who THEN RAISE EXCEPTION 'Numbered request author conflict' USING ERRCODE='42501'; END IF;
  number_text:=s.payload->>'entry_number';
  IF number_text IS NULL OR number_text !~ '^V5A-[0-9]{12}$' OR number_text='V5A-000000000000' THEN
   RAISE EXCEPTION 'Numbered request conflicts with legacy submission' USING ERRCODE='23505';
  END IF;
 ELSE
  -- A monthly period is explicit. No arbitrary choice among overlapping months.
  PERFORM cloud4.require_open(p_company,p_period,p_date);
  PERFORM 1 FROM core.period p JOIN core.fiscal_year y ON (y.company_id,y.id)=(p.company_id,p.fiscal_year_id)
   WHERE (p.company_id,p.id)=(p_company,p_period) AND p.period_type='month'
   AND NOT p.closed AND NOT y.closed AND p_date BETWEEN p.start_date AND p.end_date
   AND p.start_date>=y.start_date AND p.end_date<=y.end_date FOR SHARE OF p,y;
  IF NOT FOUND OR (SELECT count(*) FROM core.period WHERE company_id=p_company AND period_type='month' AND p_date BETWEEN start_date AND end_date)<>1 THEN
   RAISE EXCEPTION 'One open monthly period required' USING ERRCODE='23514';
  END IF;
  -- Includes rejected and soft-deleted entries. All supported writers share
  -- the company lock; the existing compound unique key is a second safeguard.
  SELECT coalesce(max(CASE WHEN entry_number ~ '^V5A-[0-9]{12}$' THEN substring(entry_number from 5)::bigint END),0)+1
   INTO next_seq FROM accounting.journal_entry WHERE (company_id,journal_id,period_id)=(p_company,p_journal,p_period);
  IF next_seq>999999999999 THEN RAISE EXCEPTION 'Number range exhausted' USING ERRCODE='55000'; END IF;
  number_text:='V5A-'||lpad(next_seq::text,12,'0');
 END IF;
 body:=jsonb_build_object('journal_id',p_journal,'period_id',p_period,'accounting_date',p_date,'entry_number',number_text,'label',p_label,'lines',p_lines);
 IF replayed AND s.payload IS DISTINCT FROM body THEN
  RAISE EXCEPTION 'Numbered request payload conflict' USING ERRCODE='23505';
 END IF;
 -- Reuse the authoritative submission contract, including decimal/line checks,
 -- account/journal permissions, idempotency, and existing audit triggers.
 eid:=cloud4.submit(p_company,p_request,p_journal,p_period,p_date,number_text,p_label,p_lines);
 SELECT * INTO STRICT s FROM cloud4.submission WHERE (company_id,request_id)=(p_company,p_request);
 SELECT * INTO STRICT e FROM accounting.journal_entry WHERE (company_id,id)=(p_company,eid) FOR SHARE;
 expected_status:=CASE s.state WHEN 'submitted' THEN 'submitted' WHEN 'approved' THEN 'validated' WHEN 'rejected' THEN 'rejected' END;
 expected_posting:=CASE s.state WHEN 'approved' THEN 'posted' ELSE 'draft' END;
 SELECT jsonb_build_object('journal_id',e.journal_id,'period_id',e.period_id,'accounting_date',e.accounting_date,
   'entry_number',e.entry_number,'label',e.label,
   'lines',jsonb_agg(jsonb_build_object('account_id',l.account_id,'label',l.label,'debit',l.debit,'credit',l.credit) ORDER BY l.line_number))
  INTO actual FROM accounting.journal_line l WHERE (l.company_id,l.entry_id)=(p_company,eid);
 IF s.entry_id<>eid OR s.author_id<>who OR s.payload IS DISTINCT FROM body OR actual IS DISTINCT FROM body
 OR e.deleted_at IS NOT NULL OR e.source_type::text<>'manual' OR e.created_by IS DISTINCT FROM who
 OR e.validation_status::text IS DISTINCT FROM expected_status OR e.posting_state IS DISTINCT FROM expected_posting
 OR EXISTS(SELECT 1 FROM accounting.journal_line l WHERE (l.company_id,l.entry_id)=(p_company,eid)
 AND (l.deleted_at IS NOT NULL OR l.validation_status::text IS DISTINCT FROM expected_status OR l.source_type::text<>'manual'))
 OR (NOT replayed AND (s.state<>'submitted' OR e.row_version<>1)) THEN
  RAISE EXCEPTION 'Numbered submission readback mismatch' USING ERRCODE='55000';
 END IF;
 RETURN jsonb_build_object('entry_id',eid,'request_id',p_request,'entry_number',number_text,'version',e.row_version,
   'state',s.state,'replayed',replayed,'payload',actual,'recipe_only',true);
END $$;
REVOKE ALL ON FUNCTION cloud4.submit_numbered(bigint,text,bigint,bigint,date,text,jsonb) FROM PUBLIC,diavifin_cloud4_operator;
GRANT EXECUTE ON FUNCTION cloud4.submit_numbered(bigint,text,bigint,bigint,date,text,jsonb) TO diavifin_v5_number_operator;
COMMIT;
