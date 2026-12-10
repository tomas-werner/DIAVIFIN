-- RC07.3 PROPOSITION: marche, BPU, avenants, decompte detaille.
-- Review-only DDL, NOT an installed migration. Run only in a disposable test DB.
-- This transaction ALWAYS rolls back on successful completion.
-- Existing operations.contract / sector.project_progress remain untouched.
-- No legacy amounts are guessed or backfilled; no accounting postings.
BEGIN;
DO $guard$ BEGIN
 IF current_database() !~ '^diavifin_test_[a-zA-Z0-9_]+$' THEN
  RAISE EXCEPTION 'Dedicated test database required';
 END IF;
END $guard$;
CREATE SCHEMA market_rc073;
REVOKE ALL ON SCHEMA market_rc073 FROM PUBLIC;

-- Stable BOQ identity across full signed contract revisions (not delta rows).
CREATE TABLE market_rc073.item (
 company_id bigint NOT NULL, contract_id bigint NOT NULL,
 item_code text NOT NULL CHECK (length(btrim(item_code)) BETWEEN 1 AND 80),
 label text NOT NULL CHECK (length(btrim(label)) BETWEEN 1 AND 500),
 unit_code text NOT NULL CHECK (length(btrim(unit_code)) BETWEEN 1 AND 30),
 PRIMARY KEY(company_id,contract_id,item_code),
 FOREIGN KEY(company_id,contract_id) REFERENCES operations.contract(company_id,id)
);
CREATE TABLE market_rc073.revision (
 company_id bigint NOT NULL, contract_id bigint NOT NULL,
 revision_no integer NOT NULL CHECK(revision_no>=1),
 previous_revision_no integer,
 effective_on date NOT NULL,
 reference text NOT NULL CHECK(length(btrim(reference)) BETWEEN 1 AND 120),
 document_id bigint NOT NULL,
 state text NOT NULL DEFAULT 'draft' CHECK(state IN ('draft','submitted','validated','rejected')),
 row_version integer NOT NULL DEFAULT 1 CHECK(row_version>=1),
 PRIMARY KEY(company_id,contract_id,revision_no),
 UNIQUE(company_id,contract_id,reference),
 FOREIGN KEY(company_id,contract_id) REFERENCES operations.contract(company_id,id),
 FOREIGN KEY(company_id,contract_id,previous_revision_no)
  REFERENCES market_rc073.revision(company_id,contract_id,revision_no),
 FOREIGN KEY(company_id,document_id) REFERENCES documents.document(company_id,id),
 CHECK ((revision_no=1 AND previous_revision_no IS NULL) OR
        (revision_no>1 AND previous_revision_no IS NOT NULL AND previous_revision_no=revision_no-1))
);
CREATE TABLE market_rc073.revision_item (
 company_id bigint NOT NULL, contract_id bigint NOT NULL, revision_no integer NOT NULL,
 item_code text NOT NULL,
 contracted_quantity numeric(18,6) NOT NULL CHECK(contracted_quantity>=0),
 unit_price_ht numeric(18,4) NOT NULL CHECK(unit_price_ht>=0),
 tax_fraction numeric(9,6) NOT NULL CHECK(tax_fraction BETWEEN 0 AND 1),
 PRIMARY KEY(company_id,contract_id,revision_no,item_code),
 FOREIGN KEY(company_id,contract_id,revision_no) REFERENCES market_rc073.revision(company_id,contract_id,revision_no),
 FOREIGN KEY(company_id,contract_id,item_code) REFERENCES market_rc073.item(company_id,contract_id,item_code)
);
-- One certificate sequence per market; quantities represent the current period,
-- never a cumulative input. Validated cumulative figures will be derived later.
CREATE TABLE market_rc073.certificate (
 company_id bigint NOT NULL, contract_id bigint NOT NULL,
 certificate_no integer NOT NULL CHECK(certificate_no>=1), revision_no integer NOT NULL,
 period_id bigint NOT NULL, measured_on date NOT NULL,
 reference text NOT NULL CHECK(length(btrim(reference)) BETWEEN 1 AND 120),
 document_id bigint NOT NULL,
 legacy_progress_id bigint,
 physical_fraction numeric(9,6) CHECK(physical_fraction BETWEEN 0 AND 1),
 state text NOT NULL DEFAULT 'draft' CHECK(state IN ('draft','submitted','validated','rejected')),
 row_version integer NOT NULL DEFAULT 1 CHECK(row_version>=1),
 PRIMARY KEY(company_id,contract_id,certificate_no),
 UNIQUE(company_id,contract_id,certificate_no,revision_no),
 UNIQUE(company_id,contract_id,reference),
 UNIQUE(company_id,legacy_progress_id),
 FOREIGN KEY(company_id,contract_id,revision_no) REFERENCES market_rc073.revision(company_id,contract_id,revision_no),
 FOREIGN KEY(company_id,period_id) REFERENCES core.period(company_id,id),
 FOREIGN KEY(company_id,document_id) REFERENCES documents.document(company_id,id),
 FOREIGN KEY(company_id,legacy_progress_id) REFERENCES sector.project_progress(company_id,id)
);
CREATE TABLE market_rc073.certificate_line (
 company_id bigint NOT NULL, contract_id bigint NOT NULL, certificate_no integer NOT NULL,
 revision_no integer NOT NULL, item_code text NOT NULL,
 period_quantity numeric(18,6) NOT NULL CHECK(period_quantity>0),
 PRIMARY KEY(company_id,contract_id,certificate_no,item_code),
 FOREIGN KEY(company_id,contract_id,certificate_no,revision_no)
  REFERENCES market_rc073.certificate(company_id,contract_id,certificate_no,revision_no),
 FOREIGN KEY(company_id,contract_id,revision_no,item_code)
  REFERENCES market_rc073.revision_item(company_id,contract_id,revision_no,item_code)
);
-- Advances are actual disbursements with explicit TTC/cash amount. First scope:
-- one advance payment assigned to one market, no implicit allocation.
CREATE TABLE market_rc073.advance (
 company_id bigint NOT NULL, contract_id bigint NOT NULL, advance_no integer NOT NULL CHECK(advance_no>=1),
 payment_id bigint NOT NULL, document_id bigint NOT NULL,
 amount_ttc numeric(18,2) NOT NULL CHECK(amount_ttc>0),
 PRIMARY KEY(company_id,contract_id,advance_no),
 UNIQUE(company_id,payment_id),
 FOREIGN KEY(company_id,contract_id) REFERENCES operations.contract(company_id,id),
 FOREIGN KEY(company_id,payment_id) REFERENCES treasury.payment(company_id,id),
 FOREIGN KEY(company_id,document_id) REFERENCES documents.document(company_id,id)
);
-- Positive monetary inputs; kind determines deduction/addition. Price revision
-- changes HT and tax separately. All other kinds affect settlement TTC only in
-- this initial model, with explicitly reviewed treatment (not a tax rule).
CREATE TABLE market_rc073.adjustment (
 company_id bigint NOT NULL, contract_id bigint NOT NULL, certificate_no integer NOT NULL,
 line_no integer NOT NULL CHECK(line_no>=1),
 kind text NOT NULL CHECK(kind IN ('price_increase','price_decrease','retention_withheld','retention_released','advance_recovery','penalty','other_deduction','other_addition')),
 advance_no integer,
 amount_ht numeric(18,2), amount_tax numeric(18,2), settlement_ttc numeric(18,2),
 reason text NOT NULL CHECK(length(btrim(reason)) BETWEEN 1 AND 500),
 document_id bigint NOT NULL,
 PRIMARY KEY(company_id,contract_id,certificate_no,line_no),
 FOREIGN KEY(company_id,contract_id,certificate_no) REFERENCES market_rc073.certificate(company_id,contract_id,certificate_no),
 FOREIGN KEY(company_id,contract_id,advance_no) REFERENCES market_rc073.advance(company_id,contract_id,advance_no),
 FOREIGN KEY(company_id,document_id) REFERENCES documents.document(company_id,id),
 CHECK ((kind IN ('price_increase','price_decrease') AND amount_ht IS NOT NULL AND amount_ht>0
    AND amount_tax IS NOT NULL AND amount_tax>=0 AND settlement_ttc IS NULL)
 OR (kind NOT IN ('price_increase','price_decrease') AND amount_ht IS NULL AND amount_tax IS NULL
    AND settlement_ttc IS NOT NULL AND settlement_ttc>0)),
 CHECK ((kind='advance_recovery' AND advance_no IS NOT NULL) OR (kind<>'advance_recovery' AND advance_no IS NULL))
);
-- Traceability only. Actual paid balances remain in operations.payment_allocation.
-- Allocated TTC is an explicitly reviewed link amount, not a second invoice.
CREATE TABLE market_rc073.certificate_invoice (
 company_id bigint NOT NULL, contract_id bigint NOT NULL, certificate_no integer NOT NULL,
 invoice_id bigint NOT NULL,
 linked_ttc numeric(18,2) NOT NULL CHECK(linked_ttc>0),
 PRIMARY KEY(company_id,contract_id,certificate_no,invoice_id),
 FOREIGN KEY(company_id,contract_id,certificate_no) REFERENCES market_rc073.certificate(company_id,contract_id,certificate_no),
 FOREIGN KEY(company_id,invoice_id) REFERENCES operations.invoice(company_id,id)
);

-- Fail closed: no runtime role grants or policies at this design stage.
ALTER TABLE market_rc073.item ENABLE ROW LEVEL SECURITY;
ALTER TABLE market_rc073.revision ENABLE ROW LEVEL SECURITY;
ALTER TABLE market_rc073.revision_item ENABLE ROW LEVEL SECURITY;
ALTER TABLE market_rc073.certificate ENABLE ROW LEVEL SECURITY;
ALTER TABLE market_rc073.certificate_line ENABLE ROW LEVEL SECURITY;
ALTER TABLE market_rc073.advance ENABLE ROW LEVEL SECURITY;
ALTER TABLE market_rc073.adjustment ENABLE ROW LEVEL SECURITY;
ALTER TABLE market_rc073.certificate_invoice ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON ALL TABLES IN SCHEMA market_rc073 FROM PUBLIC;

-- REQUIRED BEFORE INSTALLATION (not implemented by these structural constraints):
-- 1. Validate same-contract project, supplier, invoice, progress, payment and MAD.
-- 2. Serialize by company/contract; enforce revision chronology, validated prior
--    revisions/certificates, open periods and signed documents; freeze approved rows.
-- 3. Reject quantities exceeding approved BOQ, advance over-recovery and retention
--    over-release; establish policy for overrun, cancellation and correction.
-- 4. Validate line taxes, negative net payable and deduction tax treatment; round
--    per line with exact decimal amounts, reconcile invoice allocations by basis.
-- 5. Add actor authorization, separation of duties, audit events and scoped RLS.
-- 6. Test concurrent submissions, historical cutoffs, budget and ledger linkage.
-- 7. Update catalogue, contract manifests, migration and packaging only after review.
-- This file intentionally has no COMMIT; no production or runtime authorization.
ROLLBACK;
