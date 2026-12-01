-- PostgreSQL recipe only. Synthetic rows, rolled back at end.
BEGIN;
SET LOCAL search_path=pg_catalog,public;
DO $$
DECLARE org bigint; co bigint; other_co bigint; fy bigint; per bigint; bid bigint; other_fy bigint; other_per bigint; other_bid bigint; a bigint; z bigint; j bigint; e bigint; n bigint; x numeric; flag boolean; candidates text[]; ids bigint[];
BEGIN
 INSERT INTO core.organization(code,name) VALUES('RC24-test-'||txid_current(),'Synthetic RC24') RETURNING id INTO org;
 INSERT INTO core.company(organization_id,code,legal_name) VALUES(org,'A','Synthetic A') RETURNING id INTO co;
 INSERT INTO core.company(organization_id,code,legal_name) VALUES(org,'B','Synthetic B') RETURNING id INTO other_co;
 INSERT INTO core.fiscal_year(company_id,label,start_date,end_date) VALUES(co,'2026','2026-01-01','2026-12-31') RETURNING id INTO fy;
 INSERT INTO core.fiscal_year(company_id,label,start_date,end_date) VALUES(other_co,'2026','2026-01-01','2026-12-31') RETURNING id INTO other_fy;
 INSERT INTO core.period(company_id,fiscal_year_id,label,period_type,start_date,end_date) VALUES(co,fy,'2026','year','2026-01-01','2026-12-31') RETURNING id INTO per;
 INSERT INTO core.period(company_id,fiscal_year_id,label,period_type,start_date,end_date) VALUES(other_co,other_fy,'2026','year','2026-01-01','2026-12-31') RETURNING id INTO other_per;
 INSERT INTO accounting.account(company_id,code,name,account_class,nature,validation_status) VALUES(co,'5141','Bank','5','asset','validated') RETURNING id INTO a;
 INSERT INTO accounting.account(company_id,code,name,account_class,nature,validation_status) VALUES(co,'4421','Advance','4','liability','validated') RETURNING id INTO z;
 INSERT INTO accounting.account(company_id,code,name,account_class,nature) VALUES(other_co,'9999','Other tenant','9','other');
 INSERT INTO accounting.journal(company_id,code,name,journal_type) VALUES(co,'BQ','Bank','bank') RETURNING id INTO j;
 INSERT INTO accounting.journal(company_id,code,name,journal_type) VALUES(co,'RAN','Opening','opening');
 INSERT INTO accounting.journal(company_id,code,name,journal_type) VALUES(other_co,'ZZ','Other tenant','general');
 INSERT INTO imports.batch(company_id,period_id,format,target_code) VALUES(co,per,'other','accounting.sage_line') RETURNING id INTO bid;
 INSERT INTO imports.batch(company_id,period_id,format,target_code) VALUES(other_co,other_per,'other','accounting.sage_line') RETURNING id INTO other_bid;
 INSERT INTO accounting.sage_batch(company_id,batch_id,fiscal_year_id,period_id,source_sha256,source_name,coverage_start,coverage_end,expected_lines,expected_debit,expected_credit)
 VALUES(co,bid,fy,per,repeat('a',64),'synthetic.txt','2026-01-01','2026-09-30',4,300,300);
 flag:=false; BEGIN INSERT INTO accounting.sage_selection VALUES(co,fy,bid); EXCEPTION WHEN raise_exception THEN flag:=true; END; IF NOT flag THEN RAISE EXCEPTION 'Unsealed selection accepted'; END IF;
 flag:=false; BEGIN UPDATE accounting.sage_batch SET sealed_at=now() WHERE company_id=co AND batch_id=bid; EXCEPTION WHEN raise_exception THEN flag:=true; END; IF NOT flag THEN RAISE EXCEPTION 'Empty batch sealed'; END IF;
 flag:=false; BEGIN INSERT INTO accounting.sage_line(company_id,batch_id,source_line,account_code,journal_code,accounting_date,label,debit) VALUES(co,bid,1,'9999','BQ','2026-01-01','wrong',1); EXCEPTION WHEN foreign_key_violation THEN flag:=true; END; IF NOT flag THEN RAISE EXCEPTION 'Cross-tenant account accepted'; END IF;
 flag:=false; BEGIN INSERT INTO accounting.sage_line(company_id,batch_id,source_line,account_code,journal_code,accounting_date,label,debit) VALUES(co,bid,1,'5141','ZZ','2026-01-01','wrong',1); EXCEPTION WHEN foreign_key_violation THEN flag:=true; END; IF NOT flag THEN RAISE EXCEPTION 'Cross-tenant journal accepted'; END IF;
 flag:=false; BEGIN INSERT INTO accounting.sage_line(company_id,batch_id,source_line,account_code,journal_code,accounting_date,label,debit) VALUES(co,bid,1,'5141','BQ','2026-10-01','wrong',1); EXCEPTION WHEN raise_exception THEN flag:=true; END; IF NOT flag THEN RAISE EXCEPTION 'Out-of-coverage date accepted'; END IF;
 INSERT INTO accounting.sage_line(company_id,batch_id,source_line,account_code,journal_code,accounting_date,piece_reference,label,debit,credit) VALUES
 (co,bid,1,'5141','RAN','2026-01-01','','Opening bank',100,0),
 (co,bid,2,'4421','RAN','2026-01-01','','Opening advance',0,100),
 (co,bid,3,'5141','BQ','2026-09-30','P1','Bank',200,0),
 (co,bid,4,'4421','BQ','2026-09-30','P1','Advance',0,200);
 flag:=false; BEGIN INSERT INTO accounting.sage_line SELECT * FROM accounting.sage_line WHERE company_id=co AND batch_id=bid AND source_line=1; EXCEPTION WHEN unique_violation THEN flag:=true; END; IF NOT flag THEN RAISE EXCEPTION 'Duplicate source line accepted'; END IF;
 UPDATE accounting.sage_batch SET sealed_at=now() WHERE company_id=co AND batch_id=bid;
 INSERT INTO accounting.sage_selection VALUES(co,fy,bid);
 SELECT closing_debit INTO x FROM accounting.v_sage_active_balance WHERE company_id=co AND account_code='5141'; IF x IS DISTINCT FROM 300::numeric THEN RAISE EXCEPTION 'Opening + movements invalid'; END IF;
 SELECT movement_debit INTO x FROM accounting.v_sage_active_balance WHERE company_id=co AND account_code='5141'; IF x IS DISTINCT FROM 200::numeric THEN RAISE EXCEPTION 'Opening included in movements'; END IF;
 SELECT candidate_accounts INTO candidates FROM accounting.v_sage_counterpart_candidates WHERE company_id=co AND batch_id=bid AND source_line=3; IF candidates IS DISTINCT FROM ARRAY['4421']::text[] THEN RAISE EXCEPTION 'Candidate counterpart invalid'; END IF;
 SELECT count(*) INTO n FROM accounting.v_sage_counterpart_candidates WHERE company_id=co AND batch_id=bid AND source_line IN (1,2); IF n<>0 THEN RAISE EXCEPTION 'RAN counterpart inferred'; END IF;
 flag:=false; BEGIN UPDATE accounting.sage_line SET debit=1 WHERE company_id=co AND batch_id=bid AND source_line=3; EXCEPTION WHEN raise_exception THEN flag:=true; END; IF NOT flag THEN RAISE EXCEPTION 'Source update accepted'; END IF;
 flag:=false; BEGIN INSERT INTO accounting.sage_line(company_id,batch_id,source_line,account_code,journal_code,accounting_date,label,debit) VALUES(co,bid,5,'5141','BQ','2026-09-30','late',1); EXCEPTION WHEN raise_exception THEN flag:=true; END; IF NOT flag THEN RAISE EXCEPTION 'Insert into sealed batch accepted'; END IF;
 flag:=false; BEGIN UPDATE core.period SET end_date='2026-09-29' WHERE id=per; EXCEPTION WHEN raise_exception THEN flag:=true; END; IF NOT flag THEN RAISE EXCEPTION 'Referenced period changed'; END IF;
 flag:=false; BEGIN INSERT INTO accounting.sage_batch(company_id,batch_id,fiscal_year_id,period_id,source_sha256,source_name,coverage_start,coverage_end,expected_lines,expected_debit,expected_credit) VALUES(co,other_bid,fy,per,repeat('b',64),'cross','2026-01-01','2026-09-30',1,0,0); EXCEPTION WHEN foreign_key_violation THEN flag:=true; END; IF NOT flag THEN RAISE EXCEPTION 'Cross-tenant import accepted'; END IF;
 INSERT INTO imports.batch(company_id,period_id,format,target_code) VALUES(co,per,'other','accounting.sage_line') RETURNING id INTO other_bid;
 flag:=false; BEGIN INSERT INTO accounting.sage_batch(company_id,batch_id,fiscal_year_id,period_id,source_sha256,source_name,coverage_start,coverage_end,expected_lines,expected_debit,expected_credit) VALUES(co,other_bid,fy,per,repeat('a',64),'duplicate','2026-01-01','2026-09-30',1,0,0); EXCEPTION WHEN unique_violation THEN flag:=true; END; IF NOT flag THEN RAISE EXCEPTION 'Duplicate hash accepted'; END IF;
 IF EXISTS(SELECT 1 FROM accounting.journal_entry WHERE company_id=co) THEN RAISE EXCEPTION 'Historical Sage posted automatically'; END IF;
 INSERT INTO accounting.journal_entry(company_id,journal_id,period_id,entry_number,accounting_date,piece_reference,label,validation_status) VALUES(co,j,per,'NEW-1','2026-09-30','P2','Controlled entry','validated') RETURNING id INTO e;
 INSERT INTO accounting.journal_line(company_id,entry_id,line_number,account_id,label,debit,credit,validation_status) VALUES(co,e,1,a,'Bank',50,0,'validated'),(co,e,2,z,'Advance',0,50,'validated');
 UPDATE accounting.journal_entry SET posting_state='posted' WHERE id=e;
 SELECT opposite_account_ids INTO ids FROM accounting.v_entry_counterparts WHERE company_id=co AND entry_id=e AND account_id=a;
 IF ids IS DISTINCT FROM ARRAY[z]::bigint[] THEN RAISE EXCEPTION 'Controlled entry counterpart invalid'; END IF;
 SELECT closing_debit INTO x FROM accounting.v_sage_active_balance WHERE company_id=co AND account_code='5141'; IF x IS DISTINCT FROM 300::numeric THEN RAISE EXCEPTION 'Posted ledger mixed with historical Sage'; END IF;
 RAISE NOTICE 'RC24 synthetic relational assertions passed';
END $$;
ROLLBACK;
