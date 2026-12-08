-- Synthetic SQL acceptance only. No pilot data, historic approvals or rights
-- are migrated. The dedicated v4-migration profile executes this file.
\set ON_ERROR_STOP on
BEGIN;
SET LOCAL search_path=pg_catalog,public;
DO $$
DECLARE org bigint; co bigint; yr bigint; p bigint; p2 bigint; a bigint; e bigint;
 bal bigint; st bigint; usr bigint; bid bigint; sid bigint; bad boolean;
 stamp text:=txid_current()::text; approval_at timestamptz:='2026-02-28 16:00:00+00';
BEGIN
 IF current_database()<>'diavifin_test_rc301_v4_migration' OR current_user<>'diavifin_test' THEN
   RAISE EXCEPTION 'Dedicated synthetic migration database required';
 END IF;
 INSERT INTO core.organization(code,name) VALUES('RC22-BASIS-'||stamp,'Synthetic analysis selection') RETURNING id INTO org;
 INSERT INTO core.company(organization_id,code,legal_name) VALUES(org,'SYNTHETIC','Synthetic only') RETURNING id INTO co;
 INSERT INTO core.app_user(external_subject,email,display_name) VALUES('rc22-basis-'||stamp,'basis@example.invalid','Synthetic approver') RETURNING id INTO usr;
 INSERT INTO core.organization_member(organization_id,user_id,role_code) VALUES(org,usr,'reviewer');
 INSERT INTO core.company_access(organization_id,company_id,user_id,role_code) VALUES(org,co,usr,'reviewer');
 INSERT INTO core.fiscal_year(company_id,label,start_date,end_date) VALUES(co,'2026','2026-01-01','2026-12-31') RETURNING id INTO yr;
 INSERT INTO core.period(company_id,fiscal_year_id,label,period_type,start_date,end_date) VALUES(co,yr,'February','month','2026-02-01','2026-02-28') RETURNING id INTO p;
 INSERT INTO core.period(company_id,fiscal_year_id,label,period_type,start_date,end_date) VALUES(co,yr,'March','month','2026-03-01','2026-03-31') RETURNING id INTO p2;
 INSERT INTO accounting.account(company_id,code,name,account_class,nature,validation_status) VALUES(co,'51410000','Synthetic bank','5','asset','validated') RETURNING id INTO a;
 INSERT INTO accounting.account(company_id,code,name,account_class,nature,validation_status) VALUES(co,'71110000','Synthetic income','7','income','validated') RETURNING id INTO e;
 INSERT INTO accounting.balance_snapshot(company_id,period_id,revision,label) VALUES(co,p,1,'Synthetic balance') RETURNING id INTO bal;
 INSERT INTO accounting.balance_line(company_id,snapshot_id,account_id,movement_debit,validation_status) VALUES(co,bal,a,100.1234,'draft');
 INSERT INTO accounting.balance_line(company_id,snapshot_id,account_id,movement_credit,validation_status) VALUES(co,bal,e,100.1234,'draft');
 INSERT INTO accounting.mapping_rule(company_id,account_id,statement_type,line_code,sign_multiplier,allocation_ratio,mapping_version,valid_from,validation_status) VALUES
   (co,a,'balance_sheet','SYN_ASSET',1,1,3,'2026-01-01','validated'),
   (co,e,'income_statement','SYN_INCOME',-1,1,3,'2026-01-01','validated');
 bad:=false;
 BEGIN INSERT INTO accounting.analysis_basis(company_id,period_id,balance_snapshot_id,mapping_version,selected_by,selected_at) VALUES(co,p,bal,3,usr,approval_at); EXCEPTION WHEN raise_exception THEN bad:=true; END;
 IF NOT bad THEN RAISE EXCEPTION 'Draft balance accepted'; END IF;
 IF EXISTS (SELECT 1 FROM accounting.mapping_release WHERE company_id=co) THEN RAISE EXCEPTION 'Failed selection froze mapping'; END IF;
 bad:=false;
 BEGIN UPDATE accounting.balance_snapshot SET status='approved',approved_by=usr,approved_at=approval_at WHERE id=bal; EXCEPTION WHEN raise_exception THEN bad:=true; END;
 IF NOT bad THEN RAISE EXCEPTION 'Unvalidated lines accepted'; END IF;
 UPDATE accounting.balance_line SET validation_status='validated' WHERE company_id=co AND snapshot_id=bal;
 UPDATE accounting.balance_snapshot SET status='approved',approved_by=usr,approved_at=approval_at WHERE id=bal;
 INSERT INTO accounting.analysis_basis(company_id,period_id,balance_snapshot_id,mapping_version,selected_by,selected_at) VALUES(co,p,bal,3,usr,approval_at) RETURNING id INTO bid;
 IF NOT EXISTS(SELECT 1 FROM accounting.analysis_basis WHERE id=bid AND company_id=co AND period_id=p AND balance_snapshot_id=bal AND statement_snapshot_id IS NULL AND mapping_version=3 AND selected_by=usr AND selected_at=approval_at) THEN RAISE EXCEPTION 'Balance selection readback mismatch'; END IF;
 IF (SELECT count(*) FROM accounting.mapping_release WHERE company_id=co AND mapping_version=3)<>1 THEN RAISE EXCEPTION 'Mapping not frozen'; END IF;
 IF (SELECT count(*) FROM accounting.v_mapping_basis_control WHERE company_id=co AND period_id=p AND control_status='mapped')<>2 THEN RAISE EXCEPTION 'Complete synthetic mapping not recognized'; END IF;
 IF (SELECT count(*) FROM accounting.v_official_financial_lines WHERE company_id=co AND period_id=p AND amount=100.1234)<>2 THEN RAISE EXCEPTION 'Mapped amounts differ'; END IF;
 bad:=false;
 BEGIN UPDATE accounting.mapping_rule SET allocation_ratio=0.5 WHERE company_id=co AND mapping_version=3; EXCEPTION WHEN raise_exception THEN bad:=true; END;
 IF NOT bad THEN RAISE EXCEPTION 'Frozen mapping modified'; END IF;
 bad:=false;
 BEGIN UPDATE accounting.balance_line SET movement_debit=99 WHERE company_id=co AND snapshot_id=bal AND account_id=a; EXCEPTION WHEN raise_exception THEN bad:=true; END;
 IF NOT bad THEN RAISE EXCEPTION 'Approved balance modified'; END IF;
 bad:=false;
 BEGIN INSERT INTO accounting.analysis_basis(company_id,period_id,balance_snapshot_id,mapping_version) VALUES(co,p2,bal,3); EXCEPTION WHEN foreign_key_violation OR raise_exception THEN bad:=true; END;
 IF NOT bad THEN RAISE EXCEPTION 'Cross-period selection accepted'; END IF;
 bad:=false;
 BEGIN INSERT INTO accounting.analysis_basis(company_id,period_id,balance_snapshot_id,mapping_version) VALUES(co,p,bal,3); EXCEPTION WHEN unique_violation THEN bad:=true; END;
 IF NOT bad THEN RAISE EXCEPTION 'Duplicate source accepted'; END IF;
 INSERT INTO accounting.statement_snapshot(company_id,period_id,revision,label) VALUES(co,p2,1,'Synthetic direct statement') RETURNING id INTO st;
 INSERT INTO accounting.statement_line(company_id,snapshot_id,statement_type,line_code,line_label,amount,unit,validation_status) VALUES(co,st,'balance_sheet','SYN_DIRECT','Synthetic direct amount',123.4567,'MAD','validated');
 UPDATE accounting.statement_snapshot SET status='approved',approved_by=usr,approved_at=approval_at WHERE id=st;
 INSERT INTO accounting.analysis_basis(company_id,period_id,statement_snapshot_id,selected_by,selected_at) VALUES(co,p2,st,usr,approval_at) RETURNING id INTO sid;
 IF NOT EXISTS(SELECT 1 FROM accounting.analysis_basis WHERE id=sid AND company_id=co AND period_id=p2 AND statement_snapshot_id=st AND balance_snapshot_id IS NULL AND mapping_version IS NULL AND selected_by=usr AND selected_at=approval_at) THEN RAISE EXCEPTION 'Direct statement readback mismatch'; END IF;
 IF (SELECT count(*) FROM accounting.v_official_financial_lines WHERE company_id=co AND period_id=p2 AND source_kind='direct_statement' AND amount=123.4567)<>1 THEN RAISE EXCEPTION 'Direct amount differs'; END IF;
 IF (SELECT count(*) FROM accounting.mapping_release WHERE company_id=co)<>1 THEN RAISE EXCEPTION 'Direct source unexpectedly froze mapping'; END IF;
 bad:=false;
 BEGIN UPDATE accounting.analysis_basis SET mapping_version=3 WHERE id=sid; EXCEPTION WHEN check_violation THEN bad:=true; END;
 IF NOT bad THEN RAISE EXCEPTION 'Direct statement with mapping accepted'; END IF;
 RAISE NOTICE 'PASS RC22 synthetic analysis source: balance, direct statement, constraints, exact amounts and mapping freeze; rollback follows';
END $$;
ROLLBACK;
DO $$ BEGIN
 IF EXISTS(SELECT 1 FROM core.organization WHERE code LIKE 'RC22-BASIS-%') THEN RAISE EXCEPTION 'Synthetic fixture persisted'; END IF;
END $$;
