-- DIAVIFIN 0.1: smoke test. Run AFTER DIAVIFIN_database.sql, with psql.
-- No persistent demo records. Any failing assertion aborts the transaction.
BEGIN;
DO $$
DECLARE
 org bigint; usr bigint; co bigint; co_other bigint; fy bigint; per bigint;
 a_client bigint; a_equity bigint; snap bigint; party bigint; inv bigint; pay bigint;
 val numeric; blocked boolean;
 stamp text := txid_current()::text;
BEGIN
 INSERT INTO core.organization(name,code) VALUES ('Smoke test','SMOKE-'||stamp) RETURNING id INTO org;
 INSERT INTO core.app_user(external_subject,email,display_name) VALUES ('smoke-'||stamp,'test@example.invalid','Test') RETURNING id INTO usr;
 PERFORM set_config('app.user_id',usr::text,true);
 INSERT INTO core.organization_member VALUES (org,usr,'analyst',true);
 INSERT INTO core.company(organization_id,code,legal_name) VALUES (org,'C01','Demo A') RETURNING id INTO co;
 INSERT INTO core.company(organization_id,code,legal_name) VALUES (org,'C02','Demo B') RETURNING id INTO co_other;
 INSERT INTO core.company_access VALUES (org,co,usr,'analyst');
 IF NOT core.has_company_access(usr,co,'analyst') OR core.has_company_access(usr,co_other) THEN RAISE EXCEPTION 'Access helper failed'; END IF;
 INSERT INTO core.fiscal_year(company_id,label,start_date,end_date) VALUES (co,'2026','2026-01-01','2026-12-31') RETURNING id INTO fy;
 INSERT INTO core.period(company_id,fiscal_year_id,label,period_type,start_date,end_date) VALUES (co,fy,'2026','year','2026-01-01','2026-12-31') RETURNING id INTO per;
 INSERT INTO accounting.account(company_id,code,name,account_class,nature,validation_status) VALUES (co,'3421','Clients','3','asset','validated') RETURNING id INTO a_client;
 INSERT INTO accounting.account(company_id,code,name,account_class,nature,validation_status) VALUES (co,'1111','Capital','1','equity','validated') RETURNING id INTO a_equity;
 INSERT INTO accounting.balance_snapshot(company_id,period_id,revision,label) VALUES (co,per,1,'Test balance') RETURNING id INTO snap;
 INSERT INTO accounting.balance_line(company_id,snapshot_id,account_id,opening_debit,validation_status) VALUES (co,snap,a_client,1000,'validated');
 blocked:=false;
 BEGIN
   UPDATE accounting.balance_snapshot SET status='approved',approved_by=usr,approved_at=now() WHERE id=snap;
 EXCEPTION WHEN raise_exception THEN blocked:=true;
 END;
 IF NOT blocked THEN RAISE EXCEPTION 'Unbalanced approval should have failed'; END IF;
 INSERT INTO accounting.balance_line(company_id,snapshot_id,account_id,opening_credit,validation_status) VALUES (co,snap,a_equity,1000,'validated');
 UPDATE accounting.balance_snapshot SET status='approved',approved_by=usr,approved_at=now() WHERE id=snap;
 SELECT closing_difference INTO val FROM accounting.v_balance_control WHERE snapshot_id=snap;
 IF val IS DISTINCT FROM 0::numeric THEN RAISE EXCEPTION 'Balance control failed'; END IF;
 blocked:=false;
 BEGIN
   UPDATE accounting.balance_line SET opening_debit=999 WHERE company_id=co AND snapshot_id=snap AND account_id=a_client;
 EXCEPTION WHEN raise_exception THEN blocked:=true;
 END;
 IF NOT blocked THEN RAISE EXCEPTION 'Approved snapshot line was mutable'; END IF;
 INSERT INTO accounting.mapping_rule(company_id,account_id,statement_type,line_code,sign_multiplier,mapping_version,valid_from,validation_status)
 VALUES (co,a_client,'balance_sheet','DEMO_RECEIVABLE',1,1,'2026-01-01','validated'),(co,a_equity,'balance_sheet','DEMO_EQUITY',-1,1,'2026-01-01','validated');
 INSERT INTO accounting.analysis_basis(company_id,period_id,balance_snapshot_id,mapping_version) VALUES (co,per,snap,1);
 SELECT amount INTO val FROM accounting.v_official_financial_lines WHERE company_id=co AND period_id=per AND line_code='DEMO_RECEIVABLE';
 IF val IS DISTINCT FROM 1000::numeric THEN RAISE EXCEPTION 'Mapping failed'; END IF;
 INSERT INTO operations.party(company_id,code,legal_name,is_customer,validation_status) VALUES (co,'CLI-01','Demo client',true,'validated') RETURNING id INTO party;
 INSERT INTO operations.invoice(company_id,party_id,period_id,direction,invoice_number,invoice_date,due_date,currency_code,validation_status) VALUES (co,party,per,'sale','F001','2026-01-01','2026-02-01','MAD','validated') RETURNING id INTO inv;
 INSERT INTO operations.invoice_line(company_id,invoice_id,line_number,label,quantity,unit_price,tax_rate,validation_status) VALUES (co,inv,1,'Service',1,1000,0.20,'validated');
 SELECT gross_amount INTO val FROM operations.v_invoice_totals WHERE invoice_id=inv;
 IF val IS DISTINCT FROM 1200::numeric THEN RAISE EXCEPTION 'Invoice calculation failed'; END IF;
 INSERT INTO treasury.payment(company_id,party_id,period_id,payment_date,cleared_on,direction,method,amount,currency_code,payment_state,validation_status) VALUES (co,party,per,'2026-02-10','2026-02-12','incoming','transfer',400,'MAD','cleared','validated') RETURNING id INTO pay;
 INSERT INTO operations.payment_allocation(company_id,invoice_id,payment_id,allocated_on,invoice_amount,payment_amount,validation_status) VALUES (co,inv,pay,'2026-02-10',400,400,'validated');
 SELECT open_amount INTO val FROM operations.invoice_open_as_of(co,'2026-02-11') WHERE invoice_id=inv;
 IF val IS DISTINCT FROM 1200::numeric THEN RAISE EXCEPTION 'Pre-clearance aging failed'; END IF;
 SELECT open_amount INTO val FROM operations.invoice_open_as_of(co,'2026-02-13') WHERE invoice_id=inv;
 IF val IS DISTINCT FROM 800::numeric THEN RAISE EXCEPTION 'Partial payment failed'; END IF;
 blocked:=false;
 BEGIN
   INSERT INTO operations.invoice(company_id,party_id,period_id,direction,invoice_number,invoice_date,currency_code) VALUES (co_other,party,per,'sale','F002','2026-01-01','MAD');
 EXCEPTION WHEN foreign_key_violation THEN blocked:=true;
 END;
 IF NOT blocked THEN RAISE EXCEPTION 'Cross-company foreign key should have failed'; END IF;
 IF NOT EXISTS (SELECT 1 FROM audit.change_log WHERE company_id=co AND actor_id=usr AND table_name='invoice') THEN RAISE EXCEPTION 'Audit trail failed'; END IF;
 IF (SELECT count(*) FROM configuration.v_data_dictionary) <> (SELECT count(*) FROM configuration.form_field) THEN RAISE EXCEPTION 'UI dictionary mismatch'; END IF;
 RAISE NOTICE 'DIAVIFIN smoke test PASSED. Demo rows will be rolled back.';
END $$;
ROLLBACK;
