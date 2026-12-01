-- PostgreSQL only. Negative and positive fixtures; no persisted data.
BEGIN;
SET LOCAL search_path=pg_catalog,public;
CREATE FUNCTION pg_temp.expect_fail(command text, expected text) RETURNS void LANGUAGE plpgsql AS $$
DECLARE actual text;
BEGIN
 BEGIN EXECUTE command;
 EXCEPTION WHEN OTHERS THEN GET STACKED DIAGNOSTICS actual=RETURNED_SQLSTATE;
  IF actual<>expected THEN RAISE EXCEPTION 'Unexpected state: %, expected %',actual,expected; END IF; RETURN;
 END;
 RAISE EXCEPTION 'Invalid operation accepted: %',expected;
END $$;
DO $$
DECLARE org bigint; co bigint; other_co bigint; fy bigint; per bigint; acc1 bigint; acc2 bigint; acc3 bigint; j bigint; e bigint; party bigint; inv bigint; inv2 bigint; due bigint; pay bigint; prj bigint; program bigint; unit bigint; sale bigint; w text:='rc261-synthetic-'||txid_current()::text; rejected boolean;
BEGIN
 IF current_database() !~ '^diavifin_test_[A-Za-z0-9_]+$' THEN RAISE EXCEPTION 'Disposable target required'; END IF;
 INSERT INTO core.organization(code,name) VALUES(w,'Synthetic RC26.1') RETURNING id INTO org;
 INSERT INTO core.company(organization_id,code,legal_name) VALUES(org,'A','Synthetic A') RETURNING id INTO co;
 INSERT INTO core.company(organization_id,code,legal_name) VALUES(org,'B','Synthetic B') RETURNING id INTO other_co;
 INSERT INTO core.fiscal_year(company_id,label,start_date,end_date) VALUES(co,'2026','2026-01-01','2026-12-31') RETURNING id INTO fy;
 INSERT INTO core.period(company_id,fiscal_year_id,label,period_type,start_date,end_date) VALUES(co,fy,'2026','year','2026-01-01','2026-12-31') RETURNING id INTO per;
 INSERT INTO core.period(company_id,fiscal_year_id,label,period_type,start_date,end_date) VALUES(co,fy,'Jan','month','2026-01-01','2026-01-31'),(co,fy,'Q1','quarter','2026-01-01','2026-03-31'),(co,fy,'custom','custom','2026-01-01','2026-01-15');
 PERFORM pg_temp.expect_fail(format('INSERT INTO core.period(company_id,fiscal_year_id,label,period_type,start_date,end_date) VALUES(%s,%s,''Overlap'',''month'',''2026-01-15'',''2026-02-15'')',co,fy),'P0001');
 INSERT INTO accounting.account(company_id,code,name,account_class,nature) VALUES(co,'5','Parent','5','asset') RETURNING id INTO acc1;
 INSERT INTO accounting.account(company_id,code,name,account_class,nature,parent_id) VALUES(co,'51','Child','5','asset',acc1) RETURNING id INTO acc2;
 INSERT INTO accounting.account(company_id,code,name,account_class,nature,parent_id) VALUES(co,'5141','Grandchild','5','asset',acc2) RETURNING id INTO acc3;
 PERFORM pg_temp.expect_fail(format('UPDATE accounting.account SET parent_id=%s WHERE id=%s',acc3,acc1),'P0001');
 INSERT INTO accounting.journal(company_id,code,name,journal_type) VALUES(co,'OD','General','general') RETURNING id INTO j;
 INSERT INTO accounting.journal_entry(company_id,journal_id,period_id,entry_number,accounting_date,label,validation_status) VALUES(co,j,per,'001','2026-03-01','Synthetic','validated') RETURNING id INTO e;
 INSERT INTO accounting.journal_line(company_id,entry_id,line_number,account_id,label,debit,credit,validation_status) VALUES(co,e,1,acc2,'L1',100,0,'validated'),(co,e,3,acc3,'L2',0,100,'validated');
 PERFORM pg_temp.expect_fail(format('UPDATE accounting.journal_entry SET posting_state=''posted'' WHERE id=%s',e),'P0001');
 UPDATE accounting.journal_line SET line_number=2 WHERE entry_id=e AND line_number=3;
 UPDATE accounting.account SET active=false WHERE id=acc3;
 PERFORM pg_temp.expect_fail(format('UPDATE accounting.journal_entry SET posting_state=''posted'' WHERE id=%s',e),'P0001');
 UPDATE accounting.account SET active=true WHERE id=acc3;
 UPDATE accounting.journal_entry SET posting_state='posted' WHERE id=e;
 INSERT INTO operations.party(company_id,code,legal_name,is_customer) VALUES(co,'C','Buyer',true) RETURNING id INTO party;
 INSERT INTO operations.invoice(company_id,party_id,period_id,direction,invoice_number,invoice_date,currency_code) VALUES(co,party,per,'sale','F1','2026-03-01','MAD') RETURNING id INTO inv;
 INSERT INTO operations.invoice(company_id,party_id,period_id,direction,invoice_number,invoice_date,currency_code) VALUES(co,party,per,'sale','F2','2026-03-01','MAD') RETURNING id INTO inv2;
 INSERT INTO operations.invoice_due(company_id,invoice_id,due_date,amount,sequence_no) VALUES(co,inv,'2026-04-01',100,1) RETURNING id INTO due;
 INSERT INTO treasury.payment(company_id,party_id,period_id,payment_date,direction,method,amount,currency_code) VALUES(co,party,per,'2026-03-02','incoming','transfer',100,'MAD') RETURNING id INTO pay;
 INSERT INTO operations.payment_allocation(company_id,invoice_id,payment_id,invoice_due_id,allocated_on,invoice_amount,payment_amount) VALUES(co,inv,pay,due,'2026-03-02',100,100);
 PERFORM pg_temp.expect_fail(format('UPDATE operations.invoice_due SET invoice_id=%s WHERE id=%s',inv2,due),'23503');
 INSERT INTO core.project(company_id,code,name) VALUES(co,'P','Project') RETURNING id INTO prj;
 INSERT INTO sector.property_program(company_id,project_id,program_code,name) VALUES(co,prj,'P','Program') RETURNING id INTO program;
 INSERT INTO sector.property_unit(company_id,program_id,unit_code,label) VALUES(co,program,'U','Unit') RETURNING id INTO unit;
 INSERT INTO sector.property_sale(company_id,unit_id,buyer_party_id,agreed_price) VALUES(co,unit,party,1000) RETURNING id INTO sale;
 PERFORM pg_temp.expect_fail(format('INSERT INTO sector.property_sale(company_id,unit_id,buyer_party_id,agreed_price) VALUES(%s,%s,%s,1000)',co,unit,party),'23505');
 INSERT INTO sector.property_payment(company_id,sale_id,payment_id,payment_category) VALUES(co,sale,pay,'advance');
 PERFORM pg_temp.expect_fail(format('INSERT INTO sector.property_payment(company_id,sale_id,payment_id,payment_category) VALUES(%s,%s,%s,''advance'')',co,sale,pay),'23505');
 PERFORM pg_temp.expect_fail(format('INSERT INTO sector.property_payment(company_id,sale_id,payment_category,notary_received_amount,notary_remitted_amount) VALUES(%s,%s,''advance'',100,101)',co,sale),'23514');
 UPDATE sector.property_sale SET state='cancelled' WHERE id=sale;
 INSERT INTO sector.property_sale(company_id,unit_id,buyer_party_id,agreed_price) VALUES(co,unit,party,1000);
 INSERT INTO ledger_projection.binding(workspace_id,source_company_id,company_id) VALUES(w,'synthetic',co);
 -- The early constraint verification must fail on an otherwise empty unsealed manifest.
 rejected:=false;
 BEGIN
  INSERT INTO ledger_projection.snapshot(workspace_id,company_id,revision,source_sha256,entry_count,line_count,total_debit,total_credit) VALUES(w,co,0,repeat('a',64),0,0,0,0);
  SET CONSTRAINTS ALL IMMEDIATE;
 EXCEPTION WHEN raise_exception THEN rejected:=true; END;
 IF NOT rejected THEN RAISE EXCEPTION 'Early validation accepted unsealed manifest'; END IF;
 SET CONSTRAINTS ALL DEFERRED;
 -- A balanced but false reversal is rejected by the seal, not by a Python-only check.
 rejected:=false;
 BEGIN
  INSERT INTO ledger_projection.snapshot(workspace_id,company_id,revision,source_sha256,entry_count,line_count,total_debit,total_credit) VALUES(w,co,1,repeat('b',64),2,4,200,200);
  INSERT INTO ledger_projection.entry(workspace_id,company_id,revision,source_entry_id,journal_id,period_id,journal_code,fiscal_year_label,accounting_date,entry_number,piece_reference,label,reversal_of) VALUES(w,co,1,'original',j,per,'OD','2026','2026-03-01','1','P1','Original',NULL),(w,co,1,'reverse',j,per,'OD','2026','2026-03-02','2','P2','False reversal','original');
  INSERT INTO ledger_projection.line(workspace_id,company_id,revision,source_entry_id,source_line_id,line_number,account_id,account_code,account_name,label,debit,credit,auxiliary_code,cheque_number,matching_code) VALUES(w,co,1,'original','1',1,acc2,'51','A','A',100,0,'','',''),(w,co,1,'original','2',2,acc3,'5141','B','B',0,100,'','',''),(w,co,1,'reverse','3',1,acc2,'51','A','A',100,0,'','',''),(w,co,1,'reverse','4',2,acc3,'5141','B','B',0,100,'','','');
  INSERT INTO ledger_projection.seal(workspace_id,company_id,revision) VALUES(w,co,1);
 EXCEPTION WHEN raise_exception THEN rejected:=true; END;
 IF NOT rejected THEN RAISE EXCEPTION 'False reversal accepted'; END IF;
 INSERT INTO ledger_projection.snapshot(workspace_id,company_id,revision,source_sha256,entry_count,line_count,total_debit,total_credit) VALUES(w,co,2,repeat('c',64),1,2,100,100);
 INSERT INTO ledger_projection.entry(workspace_id,company_id,revision,source_entry_id,journal_id,period_id,journal_code,fiscal_year_label,accounting_date,entry_number,piece_reference,label) VALUES(w,co,2,'valid',j,per,'OD','2026','2026-03-01','1','P1','Valid');
 INSERT INTO ledger_projection.line(workspace_id,company_id,revision,source_entry_id,source_line_id,line_number,account_id,account_code,account_name,label,debit,credit,auxiliary_code,cheque_number,matching_code) VALUES(w,co,2,'valid','1',1,acc2,'51','A','A',100,0,'','',''),(w,co,2,'valid','2',2,acc3,'5141','B','B',0,100,'','','');
 INSERT INTO ledger_projection.seal(workspace_id,company_id,revision) VALUES(w,co,2);
 SET CONSTRAINTS ALL IMMEDIATE;
 PERFORM pg_temp.expect_fail(format('INSERT INTO ledger_projection.line(workspace_id,company_id,revision,source_entry_id,source_line_id,line_number,account_id,account_code,account_name,label,debit,credit,auxiliary_code,cheque_number,matching_code) VALUES(%L,%s,2,''valid'',''3'',3,%s,''51'',''A'',''A'',1,0,'''','''','''')',w,co,acc2),'P0001');
 PERFORM pg_temp.expect_fail(format('DELETE FROM ledger_projection.seal WHERE workspace_id=%L',w),'P0001');
 PERFORM pg_temp.expect_fail(format('INSERT INTO ledger_projection.snapshot(workspace_id,company_id,revision,source_sha256,entry_count,line_count,total_debit,total_credit) VALUES(%L,%s,1,repeat(''d'',64),0,0,0,0)',w,co),'P0001');
 RAISE NOTICE 'RC26.1 SQL fixtures PASSED';
END $$;
ROLLBACK;
