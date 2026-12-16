-- Part of a single, opt-in, disposable projection transaction. No deployment.
DO $guard$
BEGIN
    IF current_database() !~ '^diavifin_test_[A-Za-z0-9_]+$'
       OR to_regclass('pilot_bridge.source_map') IS NULL
       OR to_regclass('public.pilot_records') IS NOT NULL
       OR EXISTS (SELECT 1 FROM pilot_bridge.projection_manifest) THEN
        RAISE EXCEPTION 'A fresh disposable projection is required';
    END IF;
END
$guard$;

CREATE TABLE pilot_bridge.account_code_policy (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    workspace_id text NOT NULL UNIQUE,
    company_id bigint NOT NULL UNIQUE REFERENCES core.company(id),
    projected_revision integer NOT NULL,
    source_id text NOT NULL,
    engine text NOT NULL CHECK (engine = 'diavifin.account-code-policy.pilot.v1'),
    author_id text NOT NULL CHECK (char_length(author_id) BETWEEN 1 AND 128),
    source_reference text NOT NULL CHECK (char_length(source_reference) BETWEEN 1 AND 500),
    source_revision integer NOT NULL CHECK (source_revision >= 0 AND source_revision < projected_revision),
    general_length integer NOT NULL CHECK (general_length BETWEEN 4 AND 16),
    party_length integer NOT NULL CHECK (party_length BETWEEN 1 AND 80),
    preview_digest text NOT NULL CHECK (preview_digest ~ '^[0-9a-f]{64}$'),
    receipt_digest text NOT NULL CHECK (receipt_digest ~ '^[0-9a-f]{64}$'),
    UNIQUE(workspace_id, company_id, projected_revision),
    FOREIGN KEY(workspace_id, company_id)
        REFERENCES pilot_bridge.projection_manifest(workspace_id, company_id) DEFERRABLE INITIALLY DEFERRED,
    FOREIGN KEY(workspace_id, source_id)
        REFERENCES pilot_bridge.source_map(workspace_id, source_id) DEFERRABLE INITIALLY DEFERRED
);

CREATE TABLE pilot_bridge.party_account_link (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    workspace_id text NOT NULL,
    company_id bigint NOT NULL,
    projected_revision integer NOT NULL,
    source_id text NOT NULL,
    engine text NOT NULL CHECK (engine = 'diavifin.party-account-link.v1'),
    author_id text NOT NULL CHECK (char_length(author_id) BETWEEN 1 AND 128),
    source_reference text NOT NULL CHECK (char_length(source_reference) BETWEEN 1 AND 500),
    source_revision integer NOT NULL CHECK (source_revision >= 0 AND source_revision < projected_revision),
    source_party_id text NOT NULL, source_account_id text NOT NULL,
    party_id bigint NOT NULL, account_id bigint NOT NULL,
    party_code text NOT NULL, account_code text NOT NULL,
    purpose text NOT NULL CHECK (purpose IN ('customer_receivable','customer_advance','supplier_payable','supplier_advance')),
    digest text NOT NULL CHECK (digest ~ '^[0-9a-f]{64}$'),
    UNIQUE(company_id, party_id, account_id),
    FOREIGN KEY(workspace_id, company_id, projected_revision)
        REFERENCES pilot_bridge.account_code_policy(workspace_id, company_id, projected_revision),
    FOREIGN KEY(workspace_id, source_id)
        REFERENCES pilot_bridge.source_map(workspace_id, source_id) DEFERRABLE INITIALLY DEFERRED,
    FOREIGN KEY(company_id, party_id) REFERENCES operations.party(company_id, id),
    FOREIGN KEY(company_id, account_id) REFERENCES accounting.account(company_id, id)
);
REVOKE ALL ON pilot_bridge.account_code_policy, pilot_bridge.party_account_link FROM PUBLIC;

-- Validate the projected rows themselves, including groups and explicit links.
-- No normalization, padding, implicit party matching or default for a missing rule.
CREATE FUNCTION pilot_bridge.verify_account_codes(c bigint)
RETURNS void LANGUAGE plpgsql SET search_path = pg_catalog AS $verify$
DECLARE g integer; t integer;
BEGIN
    SELECT general_length, party_length INTO STRICT g, t
    FROM pilot_bridge.account_code_policy WHERE company_id = c;
    IF EXISTS (
        SELECT 1 FROM accounting.account a
        LEFT JOIN accounting.account parent ON parent.company_id=c AND parent.id=a.parent_id AND parent.deleted_at IS NULL
        WHERE a.company_id=c AND a.deleted_at IS NULL AND (
            a.code COLLATE "C" !~ '^[1-8][0-9]*$' OR left(a.code,1) <> a.account_class
            OR length(a.code)>g OR (length(a.code)<g AND NOT EXISTS (
                SELECT 1 FROM accounting.account child WHERE child.company_id=c AND child.deleted_at IS NULL
                AND child.parent_id=a.id AND length(child.code)>length(a.code) AND starts_with(child.code,a.code)))
            OR (a.parent_id IS NOT NULL AND (parent.id IS NULL OR length(parent.code)>=length(a.code)
                OR NOT starts_with(a.code,parent.code)))
        )
    ) THEN RAISE EXCEPTION 'Invalid general account or hierarchy' USING ERRCODE='23514'; END IF;
    IF EXISTS (
        SELECT 1 FROM operations.party p LEFT JOIN accounting.account a
          ON a.company_id=c AND a.id=p.account_id AND a.deleted_at IS NULL
        WHERE p.company_id=c AND p.deleted_at IS NULL AND (
            p.code COLLATE "C" !~ '^[0-9]+$' OR length(p.code)<>t OR a.id IS NULL
            OR NOT a.active OR length(a.code)<>g OR (a.auxiliary_type='customer' AND NOT p.is_customer)
            OR (a.auxiliary_type='supplier' AND NOT p.is_supplier))
    ) THEN RAISE EXCEPTION 'Invalid party or control account' USING ERRCODE='23514'; END IF;
    IF EXISTS (
        SELECT 1 FROM pilot_bridge.party_account_link x
        JOIN accounting.account a ON a.company_id=c AND a.id=x.account_id
        JOIN operations.party p ON p.company_id=c AND p.id=x.party_id
        WHERE x.company_id=c AND (
            p.deleted_at IS NOT NULL OR a.deleted_at IS NOT NULL OR NOT a.active OR length(a.code)<>g
            OR p.code<>x.party_code OR a.code<>x.account_code OR p.account_id=a.id
            OR left(a.code,4)<>CASE x.purpose WHEN 'customer_receivable' THEN '3421'
                WHEN 'customer_advance' THEN '4421' WHEN 'supplier_payable' THEN '4411' ELSE '3411' END
            OR (starts_with(x.purpose,'customer_') AND (NOT p.is_customer OR coalesce(a.auxiliary_type,'customer')<>'customer'))
            OR (starts_with(x.purpose,'supplier_') AND (NOT p.is_supplier OR coalesce(a.auxiliary_type,'supplier')<>'supplier')))
    ) THEN RAISE EXCEPTION 'Invalid additional party link' USING ERRCODE='23514'; END IF;
    IF EXISTS (
        WITH lines AS (
            SELECT account_id, account_code, auxiliary_code FROM ledger_projection.line WHERE company_id=c
            UNION ALL
            SELECT account_id, NULL, auxiliary_code FROM accounting.journal_line WHERE company_id=c AND deleted_at IS NULL
        )
        SELECT 1 FROM lines l
        LEFT JOIN accounting.account a ON a.company_id=c AND a.id=l.account_id AND a.deleted_at IS NULL
        LEFT JOIN operations.party p ON p.company_id=c AND p.code=l.auxiliary_code AND p.deleted_at IS NULL
        WHERE a.id IS NULL OR length(a.code)<>g OR a.code<>l.account_code
           OR (coalesce(l.auxiliary_code,'')='' AND a.auxiliary_type IN ('customer','supplier'))
           OR (coalesce(l.auxiliary_code,'')<>'' AND (p.id IS NULL OR (
               p.account_id IS DISTINCT FROM a.id AND NOT EXISTS (
                   SELECT 1 FROM pilot_bridge.party_account_link x
                   WHERE x.company_id=c AND x.party_id=p.id AND x.account_id=a.id))))
    ) THEN RAISE EXCEPTION 'Invalid journal account or auxiliary' USING ERRCODE='23514'; END IF;
END
$verify$;
REVOKE ALL ON FUNCTION pilot_bridge.verify_account_codes(bigint) FROM PUBLIC;

-- Install only after all rows of this one-company fixture have been inserted.
CREATE FUNCTION pilot_bridge.check_projected_codes()
RETURNS trigger LANGUAGE plpgsql SET search_path = pg_catalog AS $check$
BEGIN
    PERFORM pilot_bridge.verify_account_codes(company_id) FROM pilot_bridge.account_code_policy;
    RETURN NULL;
END
$check$;
CREATE FUNCTION pilot_bridge.keep_projected_code()
RETURNS trigger LANGUAGE plpgsql SET search_path = pg_catalog AS $keep$
BEGIN
    IF (OLD.company_id,OLD.code) IS DISTINCT FROM (NEW.company_id,NEW.code)
       AND EXISTS (SELECT 1 FROM pilot_bridge.account_code_policy WHERE company_id IN (OLD.company_id, NEW.company_id))
    THEN RAISE EXCEPTION 'Projected business code is immutable' USING ERRCODE='23514'; END IF;
    RETURN NEW;
END
$keep$;
REVOKE ALL ON FUNCTION pilot_bridge.check_projected_codes(), pilot_bridge.keep_projected_code() FROM PUBLIC;
CREATE TRIGGER keep_account_code BEFORE UPDATE ON accounting.account
    FOR EACH ROW EXECUTE FUNCTION pilot_bridge.keep_projected_code();
CREATE TRIGGER keep_party_code BEFORE UPDATE ON operations.party
    FOR EACH ROW EXECUTE FUNCTION pilot_bridge.keep_projected_code();
CREATE TRIGGER check_account_codes AFTER INSERT OR UPDATE OR DELETE ON accounting.account
    FOR EACH STATEMENT EXECUTE FUNCTION pilot_bridge.check_projected_codes();
CREATE TRIGGER check_party_codes AFTER INSERT OR UPDATE OR DELETE ON operations.party
    FOR EACH STATEMENT EXECUTE FUNCTION pilot_bridge.check_projected_codes();
CREATE TRIGGER check_projection_codes AFTER INSERT ON ledger_projection.line
    FOR EACH STATEMENT EXECUTE FUNCTION pilot_bridge.check_projected_codes();
CREATE TRIGGER check_journal_codes AFTER INSERT OR UPDATE ON accounting.journal_line
    FOR EACH STATEMENT EXECUTE FUNCTION pilot_bridge.check_projected_codes();
