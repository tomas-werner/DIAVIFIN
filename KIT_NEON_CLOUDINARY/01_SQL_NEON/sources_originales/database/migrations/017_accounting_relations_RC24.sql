-- RC24: normalized PostgreSQL target, AFTER 016. Not the pilot database.
-- Historical Sage remains separate from accounting.journal_entry/journal_line.
BEGIN;
SET LOCAL search_path = pg_catalog, public;
DO $$ BEGIN
 IF current_database() !~ '^diavifin_test_[A-Za-z0-9_]+$' THEN RAISE EXCEPTION 'Disposable recipe database required'; END IF;
 IF to_regclass('accounting.mapping_release') IS NULL OR to_regclass('public.pilot_records') IS NOT NULL THEN RAISE EXCEPTION 'Normalized RC12+ target required, not pilot'; END IF;
END $$;
ALTER TABLE core.period ADD CONSTRAINT rc24_period_year_key UNIQUE(company_id,fiscal_year_id,id);
ALTER TABLE imports.batch ADD CONSTRAINT rc24_import_period_key UNIQUE(company_id,period_id,id);

CREATE TABLE accounting.sage_batch (
 company_id bigint NOT NULL,
 batch_id bigint NOT NULL,
 fiscal_year_id bigint NOT NULL,
 period_id bigint NOT NULL,
 source_sha256 text NOT NULL CHECK(source_sha256 ~ '^[0-9a-f]{64}$'),
 source_name text NOT NULL CHECK(btrim(source_name)<>''),
 coverage_start date NOT NULL,
 coverage_end date NOT NULL CHECK(coverage_end>=coverage_start),
 expected_lines integer NOT NULL CHECK(expected_lines>0),
 expected_debit core.nonnegative_money NOT NULL,
 expected_credit core.nonnegative_money NOT NULL,
 sealed_at timestamptz,
 PRIMARY KEY(company_id,batch_id),
 UNIQUE(company_id,source_sha256),
 UNIQUE(company_id,fiscal_year_id,batch_id),
 FOREIGN KEY(company_id,period_id,batch_id) REFERENCES imports.batch(company_id,period_id,id),
 FOREIGN KEY(company_id,fiscal_year_id,period_id) REFERENCES core.period(company_id,fiscal_year_id,id),
 CHECK(expected_debit=expected_credit)
);
CREATE TABLE accounting.sage_line (
 company_id bigint NOT NULL,
 batch_id bigint NOT NULL,
 source_line integer NOT NULL CHECK(source_line>0),
 account_code text NOT NULL,
 journal_code text NOT NULL,
 accounting_date date NOT NULL,
 piece_reference text NOT NULL DEFAULT '',
 label text NOT NULL CHECK(btrim(label)<>''),
 matching_code text NOT NULL DEFAULT '',
 debit core.nonnegative_money NOT NULL DEFAULT 0,
 credit core.nonnegative_money NOT NULL DEFAULT 0,
 reported_balance core.money_amount,
 PRIMARY KEY(company_id,batch_id,source_line),
 FOREIGN KEY(company_id,batch_id) REFERENCES accounting.sage_batch(company_id,batch_id),
 FOREIGN KEY(company_id,account_code) REFERENCES accounting.account(company_id,code),
 FOREIGN KEY(company_id,journal_code) REFERENCES accounting.journal(company_id,code),
 -- Preserve zero lines in source history; they are not valid posting lines.
 CHECK(debit=0 OR credit=0)
);
CREATE INDEX sage_line_account_date_idx ON accounting.sage_line(company_id,batch_id,account_code,accounting_date,source_line);
CREATE INDEX sage_line_piece_idx ON accounting.sage_line(company_id,batch_id,accounting_date,journal_code,piece_reference);
CREATE INDEX sage_line_journal_idx ON accounting.sage_line(company_id,journal_code);
CREATE INDEX sage_line_account_idx ON accounting.sage_line(company_id,account_code);
CREATE INDEX sage_batch_period_idx ON accounting.sage_batch(company_id,period_id);
-- One explicitly selected sealed version per fiscal year; no automatic summing of versions.
CREATE TABLE accounting.sage_selection (
 company_id bigint NOT NULL,
 fiscal_year_id bigint NOT NULL,
 batch_id bigint NOT NULL,
 PRIMARY KEY(company_id,fiscal_year_id),
 FOREIGN KEY(company_id,fiscal_year_id,batch_id) REFERENCES accounting.sage_batch(company_id,fiscal_year_id,batch_id)
);
CREATE FUNCTION accounting.rc24_guard_sage_batch() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog,public AS $$
DECLARE p core.period%ROWTYPE; n bigint; d numeric; c numeric; lo date; hi date;
BEGIN
 IF TG_OP='DELETE' THEN RAISE EXCEPTION 'Sage batch retained; no physical deletion'; END IF;
 IF TG_OP='INSERT' AND NEW.sealed_at IS NOT NULL THEN RAISE EXCEPTION 'Insert unsealed first'; END IF;
 IF TG_OP='UPDATE' THEN
   IF OLD.sealed_at IS NOT NULL THEN RAISE EXCEPTION 'Sealed Sage batch immutable'; END IF;
   IF (NEW.company_id,NEW.batch_id,NEW.fiscal_year_id,NEW.period_id,NEW.source_sha256,NEW.source_name,NEW.coverage_start,NEW.coverage_end,NEW.expected_lines,NEW.expected_debit,NEW.expected_credit) IS DISTINCT FROM (OLD.company_id,OLD.batch_id,OLD.fiscal_year_id,OLD.period_id,OLD.source_sha256,OLD.source_name,OLD.coverage_start,OLD.coverage_end,OLD.expected_lines,OLD.expected_debit,OLD.expected_credit) THEN RAISE EXCEPTION 'Batch manifest immutable'; END IF;
 END IF;
 IF TG_OP='UPDATE' AND NEW.sealed_at IS NULL THEN RETURN NEW; END IF;
 -- Write lock on period, not only a read lock: protects concurrent boundary edits.
 UPDATE core.period SET closed=closed WHERE (company_id,fiscal_year_id,id)=(NEW.company_id,NEW.fiscal_year_id,NEW.period_id) RETURNING * INTO p;
 IF NOT FOUND OR NEW.coverage_start<p.start_date OR NEW.coverage_end>p.end_date THEN RAISE EXCEPTION 'Sage coverage outside period'; END IF;
 IF NEW.sealed_at IS NOT NULL THEN
  SELECT count(*),coalesce(sum(debit),0),coalesce(sum(credit),0),min(accounting_date),max(accounting_date) INTO n,d,c,lo,hi FROM accounting.sage_line WHERE (company_id,batch_id)=(NEW.company_id,NEW.batch_id);
  IF n<>NEW.expected_lines OR d<>NEW.expected_debit OR c<>NEW.expected_credit OR lo IS DISTINCT FROM NEW.coverage_start OR hi IS DISTINCT FROM NEW.coverage_end THEN RAISE EXCEPTION 'Sage manifest mismatch'; END IF;
  NEW.sealed_at:=clock_timestamp();
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER rc24_sage_batch_guard BEFORE INSERT OR UPDATE OR DELETE ON accounting.sage_batch FOR EACH ROW EXECUTE FUNCTION accounting.rc24_guard_sage_batch();
CREATE FUNCTION accounting.rc24_guard_sage_line() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog,public AS $$
DECLARE b accounting.sage_batch%ROWTYPE;
BEGIN
 IF TG_OP<>'INSERT' THEN RAISE EXCEPTION 'Imported source line immutable; create another version'; END IF;
 -- A write lock on the batch serializes insertion and sealing (also at repeatable read).
 UPDATE accounting.sage_batch SET sealed_at=NULL WHERE (company_id,batch_id)=(NEW.company_id,NEW.batch_id) AND sealed_at IS NULL RETURNING * INTO b;
 IF NOT FOUND THEN RAISE EXCEPTION 'Missing or sealed Sage batch'; END IF;
 IF NEW.accounting_date NOT BETWEEN b.coverage_start AND b.coverage_end THEN RAISE EXCEPTION 'Source date outside Sage coverage'; END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER rc24_sage_line_guard BEFORE INSERT OR UPDATE OR DELETE ON accounting.sage_line FOR EACH ROW EXECUTE FUNCTION accounting.rc24_guard_sage_line();
CREATE FUNCTION accounting.rc24_guard_sage_selection() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog,public AS $$
BEGIN
 IF NOT EXISTS(SELECT 1 FROM accounting.sage_batch b WHERE (b.company_id,b.fiscal_year_id,b.batch_id)=(NEW.company_id,NEW.fiscal_year_id,NEW.batch_id) AND sealed_at IS NOT NULL) THEN RAISE EXCEPTION 'Select sealed Sage batches only'; END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER rc24_sage_selection_guard BEFORE INSERT OR UPDATE ON accounting.sage_selection FOR EACH ROW EXECUTE FUNCTION accounting.rc24_guard_sage_selection();
CREATE FUNCTION accounting.rc24_guard_sage_period() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog,public AS $$
BEGIN
 IF (NEW.company_id,NEW.fiscal_year_id,NEW.id,NEW.start_date,NEW.end_date) IS DISTINCT FROM (OLD.company_id,OLD.fiscal_year_id,OLD.id,OLD.start_date,OLD.end_date) AND EXISTS(SELECT 1 FROM accounting.sage_batch b WHERE (b.company_id,b.period_id)=(OLD.company_id,OLD.id)) THEN RAISE EXCEPTION 'Period bound to historical Sage source'; END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER rc24_sage_period_guard BEFORE UPDATE ON core.period FOR EACH ROW EXECUTE FUNCTION accounting.rc24_guard_sage_period();

-- Historical source views: batch-specific, no official entry creation.
CREATE VIEW accounting.v_sage_batch_control AS
 SELECT b.company_id,b.fiscal_year_id,b.batch_id,b.period_id,b.source_name,b.coverage_start,b.coverage_end,b.sealed_at,
 count(l.source_line) AS line_count,coalesce(sum(l.debit),0) AS debit,coalesce(sum(l.credit),0) AS credit,
 coalesce(sum(l.debit-l.credit),0) AS difference,
 count(l.source_line) FILTER(WHERE upper(l.journal_code)='RAN') AS ran_lines,
 count(l.source_line) FILTER(WHERE btrim(l.piece_reference)='') AS missing_piece,
 b.expected_lines,b.expected_debit,b.expected_credit
 FROM accounting.sage_batch b LEFT JOIN accounting.sage_line l USING(company_id,batch_id)
 GROUP BY b.company_id,b.batch_id;
CREATE VIEW accounting.v_sage_ledger AS
 SELECT b.fiscal_year_id,b.period_id,l.*,a.id AS account_id,j.id AS journal_id,a.name AS current_account_label,
 CASE WHEN upper(l.journal_code)='RAN' THEN true ELSE false END AS is_opening
 FROM accounting.sage_batch b JOIN accounting.sage_line l USING(company_id,batch_id)
 JOIN accounting.account a ON (a.company_id,a.code)=(l.company_id,l.account_code)
 JOIN accounting.journal j ON (j.company_id,j.code)=(l.company_id,l.journal_code)
 WHERE b.sealed_at IS NOT NULL;
CREATE VIEW accounting.v_sage_balance AS
 WITH agg AS (SELECT company_id,fiscal_year_id,batch_id,account_id,account_code,
 coalesce(sum(debit-credit) FILTER(WHERE is_opening),0) AS opening_net,
 coalesce(sum(debit) FILTER(WHERE NOT is_opening),0) AS movement_debit,
 coalesce(sum(credit) FILTER(WHERE NOT is_opening),0) AS movement_credit
 FROM accounting.v_sage_ledger GROUP BY company_id,fiscal_year_id,batch_id,account_id,account_code)
 SELECT *,greatest(opening_net,0) AS opening_debit,greatest(-opening_net,0) AS opening_credit,
 greatest(opening_net+movement_debit-movement_credit,0) AS closing_debit,
 greatest(-opening_net-movement_debit+movement_credit,0) AS closing_credit FROM agg;
CREATE VIEW accounting.v_sage_active_balance AS
 SELECT v.* FROM accounting.v_sage_balance v JOIN accounting.sage_selection s USING(company_id,fiscal_year_id,batch_id);
-- Candidate grouping: date+journal+piece within ONE import, not a proven entry ID.
CREATE VIEW accounting.v_sage_piece_control AS
 SELECT company_id,batch_id,accounting_date,journal_code,piece_reference,
 count(*) AS line_count,count(DISTINCT account_code) AS accounts,
 sum(debit) AS debit,sum(credit) AS credit,
 (sum(debit)=sum(credit) AND sum(debit)>0 AND count(DISTINCT account_code)>1) AS eligible_candidate
 FROM accounting.v_sage_ledger WHERE NOT is_opening AND btrim(piece_reference)<>''
 GROUP BY company_id,batch_id,accounting_date,journal_code,piece_reference;
CREATE VIEW accounting.v_sage_counterpart_candidates AS
 SELECT l.company_id,l.batch_id,l.source_line,l.account_code,
 array_agg(DISTINCT r.account_code ORDER BY r.account_code) AS candidate_accounts,
 'candidate_only'::text AS relation_status
 FROM accounting.v_sage_ledger l JOIN accounting.v_sage_piece_control p USING(company_id,batch_id,accounting_date,journal_code,piece_reference)
 JOIN accounting.v_sage_ledger r ON (r.company_id,r.batch_id,r.accounting_date,r.journal_code,r.piece_reference)=(l.company_id,l.batch_id,l.accounting_date,l.journal_code,l.piece_reference)
 WHERE p.eligible_candidate AND r.account_code<>l.account_code AND ((l.debit>0 AND r.credit>0) OR (l.credit>0 AND r.debit>0))
 GROUP BY l.company_id,l.batch_id,l.source_line,l.account_code;
-- Actual counterparty membership for controlled entries: opposite side within same entry.
-- For compound entries this is NOT a monetary allocation between two lines.
CREATE VIEW accounting.v_entry_counterparts AS
 SELECT l.company_id,l.entry_id,l.id AS line_id,l.account_id,
 array_agg(DISTINCT r.account_id ORDER BY r.account_id) AS opposite_account_ids,
 e.posting_state
 FROM accounting.journal_line l JOIN accounting.journal_entry e ON (e.company_id,e.id)=(l.company_id,l.entry_id)
 JOIN accounting.journal_line r ON (r.company_id,r.entry_id)=(l.company_id,l.entry_id)
 WHERE l.deleted_at IS NULL AND e.deleted_at IS NULL AND r.deleted_at IS NULL
 AND r.id<>l.id AND ((l.debit>0 AND r.credit>0) OR (l.credit>0 AND r.debit>0))
 GROUP BY l.company_id,l.entry_id,l.id,l.account_id,e.posting_state;
-- Deliberately no application/BI grants. Existing RC13/21 reader must NOT
-- access owner-executed views without a separate tested scoped read contract.
REVOKE ALL ON accounting.sage_batch,accounting.sage_line,accounting.sage_selection,accounting.v_sage_batch_control,accounting.v_sage_ledger,accounting.v_sage_balance,accounting.v_sage_active_balance,accounting.v_sage_piece_control,accounting.v_sage_counterpart_candidates,accounting.v_entry_counterparts FROM PUBLIC;
REVOKE ALL ON FUNCTION accounting.rc24_guard_sage_batch(),accounting.rc24_guard_sage_line(),accounting.rc24_guard_sage_selection(),accounting.rc24_guard_sage_period() FROM PUBLIC;
COMMENT ON TABLE accounting.sage_line IS 'Immutable historical import; never an official posting or a confirmed counterpart allocation';
COMMIT;
