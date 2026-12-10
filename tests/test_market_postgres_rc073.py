"""Physical PostgreSQL 16+ lifecycle rehearsal, isolated GitHub CI service.

Runs both committed rollback-only proposals together, then exercises the actual
triggers, foreign keys and deferred constraints. No Neon or production access.
This is a structural/lifecycle test as owner of a disposable fixture, NOT a
test of runtime actor authentication or real project calculations.
"""
import os
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / 'docs' / 'v5_rc073'

CASES = r"""
SET LOCAL search_path=pg_catalog,public;
SET LOCAL statement_timeout='45s';
SET LOCAL lock_timeout='5s';

CREATE FUNCTION pg_temp.rc073_expect_fail(commands text[], expected text)
RETURNS void LANGUAGE plpgsql AS $test$
DECLARE command text; actual text;
BEGIN
 BEGIN
  FOREACH command IN ARRAY commands LOOP EXECUTE command; END LOOP;
  SET CONSTRAINTS ALL IMMEDIATE;
 EXCEPTION WHEN OTHERS THEN
  GET STACKED DIAGNOSTICS actual=RETURNED_SQLSTATE;
  IF actual<>expected THEN
   RAISE EXCEPTION 'Unexpected SQLSTATE %, expected %',actual,expected;
  END IF;
  RETURN;
 END;
 RAISE EXCEPTION 'Invalid operation accepted; expected %',expected;
END $test$;

DO $test$
DECLARE org bigint; co bigint; other_co bigint; fy bigint; per bigint;
        supplier bigint; prj bigint; ct bigint; doc bigint; other_doc bigint;
        author bigint; reviewer bigint; proof text:=repeat('a',64);
        k text:='rc073-ci-'||txid_current()::text;
        h text; r text; e text; material text; n integer;
BEGIN
 IF current_database()<>'diavifin_test_normalized' OR
    inet_server_addr() IS NULL OR NOT inet_server_addr() << '0.0.0.0/0'::inet THEN
  RAISE EXCEPTION 'Dedicated IPv4 CI fixture required';
 END IF;
 INSERT INTO core.organization(code,name) VALUES(k,'Synthetic RC07.3') RETURNING id INTO org;
 INSERT INTO core.company(organization_id,code,legal_name) VALUES(org,'A','Synthetic A') RETURNING id INTO co;
 INSERT INTO core.company(organization_id,code,legal_name) VALUES(org,'B','Synthetic B') RETURNING id INTO other_co;
 INSERT INTO core.app_user(external_subject,email,display_name)
 VALUES(k||'-author',k||'-author@example.invalid','Synthetic author') RETURNING id INTO author;
 INSERT INTO core.app_user(external_subject,email,display_name)
 VALUES(k||'-reviewer',k||'-reviewer@example.invalid','Synthetic reviewer') RETURNING id INTO reviewer;
 INSERT INTO core.fiscal_year(company_id,label,start_date,end_date)
 VALUES(co,'2027','2027-01-01','2027-12-31') RETURNING id INTO fy;
 INSERT INTO core.period(company_id,fiscal_year_id,label,period_type,start_date,end_date)
 VALUES(co,fy,'January','month','2027-01-01','2027-01-31') RETURNING id INTO per;
 INSERT INTO core.project(company_id,code,name,validation_status)
 VALUES(co,'P','Synthetic project','validated') RETURNING id INTO prj;
 INSERT INTO operations.party(company_id,code,legal_name,is_supplier,validation_status)
 VALUES(co,'F','Synthetic supplier',true,'validated') RETURNING id INTO supplier;
 INSERT INTO documents.document(company_id,document_type,title,file_name,storage_key,sha256)
 VALUES(co,'contract','Synthetic evidence','test.txt',k,proof) RETURNING id INTO doc;
 INSERT INTO documents.document(company_id,document_type,title,file_name,storage_key,sha256)
 VALUES(other_co,'contract','Other company fixture','test.txt',k,proof) RETURNING id INTO other_doc;
 INSERT INTO operations.contract(company_id,party_id,reference,contract_type,start_date,currency_code,project_id,source_document_id,validation_status)
 VALUES(co,supplier,'M-01','purchase','2027-01-01','MAD',prj,doc,'validated') RETURNING id INTO ct;

 INSERT INTO market_rc073.item VALUES(co,ct,'A','Synthetic works','m2');
 INSERT INTO market_rc073.revision(company_id,contract_id,revision_no,effective_on,reference,document_id,state)
 VALUES(co,ct,1,'2027-01-01','M-01',doc,'validated');
 INSERT INTO market_rc073.revision_item VALUES(co,ct,1,'A',1000,1000,0.2);
 SET CONSTRAINTS ALL IMMEDIATE;
 SET CONSTRAINTS ALL DEFERRED;

 h:=format(' WHERE company_id=%s AND contract_id=%s AND certificate_no=1',co,ct);
 r:='UPDATE market_rc073.certificate_review SET submitted_sha256='||quote_literal(proof)||h;
 e:=format('INSERT INTO market_rc073.certificate_event(company_id,contract_id,certificate_no,version,action,author_id,actor_id,reason,source_sha256) VALUES(%s,%s,1,2,''submit'',%s,%s,''Synthetic submit'',%L)',co,ct,author,author,proof);
 material:='UPDATE market_rc073.certificate_line SET period_quantity=201'||h;

 -- 1: invalid initial state (before FK/constraint evaluation).
 PERFORM pg_temp.rc073_expect_fail(ARRAY[format(
 'INSERT INTO market_rc073.certificate(company_id,contract_id,certificate_no,revision_no,period_id,measured_on,reference,document_id,state,row_version) VALUES(%s,%s,1,1,%s,''2027-01-31'',''D-1'',%s,''submitted'',2)',co,ct,per,doc)],'23514');
 -- 2: same-company document FK.
 PERFORM pg_temp.rc073_expect_fail(ARRAY[format(
 'INSERT INTO market_rc073.certificate(company_id,contract_id,certificate_no,revision_no,period_id,measured_on,reference,document_id) VALUES(%s,%s,1,1,%s,''2027-01-31'',''D-1'',%s)',co,ct,per,other_doc)],'23503');
 -- 3: a draft without author binding must fail at constraint check.
 PERFORM pg_temp.rc073_expect_fail(ARRAY[format(
 'INSERT INTO market_rc073.certificate(company_id,contract_id,certificate_no,revision_no,period_id,measured_on,reference,document_id) VALUES(%s,%s,1,1,%s,''2027-01-31'',''D-1'',%s)',co,ct,per,doc)],'23514');

 INSERT INTO market_rc073.certificate(company_id,contract_id,certificate_no,revision_no,period_id,measured_on,reference,document_id)
 VALUES(co,ct,1,1,per,'2027-01-31','D-1',doc);
 INSERT INTO market_rc073.certificate_review(company_id,contract_id,certificate_no,author_id)
 VALUES(co,ct,1,author);
 INSERT INTO market_rc073.certificate_line VALUES(co,ct,1,1,'A',200);
 INSERT INTO market_rc073.adjustment(company_id,contract_id,certificate_no,line_no,kind,settlement_ttc,reason,document_id)
 VALUES(co,ct,1,1,'retention_withheld',10000,'Synthetic withholding',doc);
 SET CONSTRAINTS ALL IMMEDIATE;
 SET CONSTRAINTS ALL DEFERRED;

 -- 4-6: illegal jump, bare header, bare proof.
 PERFORM pg_temp.rc073_expect_fail(ARRAY['UPDATE market_rc073.certificate SET state=''validated'',row_version=3'||h],'55000');
 PERFORM pg_temp.rc073_expect_fail(ARRAY['UPDATE market_rc073.certificate SET state=''submitted'',row_version=2'||h],'23514');
 PERFORM pg_temp.rc073_expect_fail(ARRAY[r],'23514');
 -- 7: actor must be the bound author at submission.
 PERFORM pg_temp.rc073_expect_fail(ARRAY[r,
 'UPDATE market_rc073.certificate SET state=''submitted'',row_version=2'||h,
 format('INSERT INTO market_rc073.certificate_event(company_id,contract_id,certificate_no,version,action,author_id,actor_id,reason,source_sha256) VALUES(%s,%s,1,2,''submit'',%s,%s,''Wrong actor'',%L)',co,ct,author,reviewer,proof)],'23514');

 EXECUTE r;
 EXECUTE 'UPDATE market_rc073.certificate SET state=''submitted'',row_version=2'||h;
 EXECUTE e;
 SET CONSTRAINTS ALL IMMEDIATE;
 SET CONSTRAINTS ALL DEFERRED;

 -- 8-12: frozen financial details, header, author proof and audit history.
 PERFORM pg_temp.rc073_expect_fail(ARRAY[material],'55000');
 PERFORM pg_temp.rc073_expect_fail(ARRAY['UPDATE market_rc073.adjustment SET settlement_ttc=10001'||h],'55000');
 PERFORM pg_temp.rc073_expect_fail(ARRAY['UPDATE market_rc073.certificate SET reference=''Changed'''||h],'55000');
 PERFORM pg_temp.rc073_expect_fail(ARRAY['UPDATE market_rc073.certificate_review SET submitted_sha256=repeat(''b'',64)'||h],'55000');
 PERFORM pg_temp.rc073_expect_fail(ARRAY['UPDATE market_rc073.certificate_event SET reason=''Changed'''||h],'55000');
 -- 13-14: missing approval event and self-approval.
 PERFORM pg_temp.rc073_expect_fail(ARRAY['UPDATE market_rc073.certificate SET state=''validated'',row_version=3'||h],'23514');
 PERFORM pg_temp.rc073_expect_fail(ARRAY['UPDATE market_rc073.certificate SET state=''validated'',row_version=3'||h,
 format('INSERT INTO market_rc073.certificate_event(company_id,contract_id,certificate_no,version,action,author_id,actor_id,reason,source_sha256) VALUES(%s,%s,1,3,''approve'',%s,%s,''Self approval'',%L)',co,ct,author,author,proof)],'23514');

 EXECUTE 'UPDATE market_rc073.certificate SET state=''validated'',row_version=3'||h;
 INSERT INTO market_rc073.certificate_event(company_id,contract_id,certificate_no,version,action,author_id,actor_id,reason,source_sha256)
 VALUES(co,ct,1,3,'approve',author,reviewer,'Synthetic approval',proof);
 SET CONSTRAINTS ALL IMMEDIATE;
 SET CONSTRAINTS ALL DEFERRED;
 -- 15-17: terminal state and immutable approved material/event.
 PERFORM pg_temp.rc073_expect_fail(ARRAY['UPDATE market_rc073.certificate SET state=''draft'',row_version=1'||h],'55000');
 PERFORM pg_temp.rc073_expect_fail(ARRAY[material],'55000');
 PERFORM pg_temp.rc073_expect_fail(ARRAY['DELETE FROM market_rc073.certificate_event'||h],'55000');

 -- Independent readback; no actual journal entries created.
 SELECT count(*) INTO n FROM market_rc073.certificate c
 JOIN market_rc073.certificate_event v ON (c.company_id,c.contract_id,c.certificate_no)=(v.company_id,v.contract_id,v.certificate_no)
 WHERE (c.company_id,c.contract_id)=(co,ct) AND c.state='validated' AND c.row_version=3
 AND ((v.version=2 AND v.action='submit' AND v.actor_id=author) OR (v.version=3 AND v.action='approve' AND v.actor_id=reviewer));
 IF n<>2 OR EXISTS(SELECT 1 FROM accounting.journal_entry WHERE company_id=co)
 OR NOT EXISTS(SELECT 1 FROM market_rc073.certificate_line WHERE company_id=co AND contract_id=ct AND period_quantity=200)
 THEN RAISE EXCEPTION 'Lifecycle readback divergent'; END IF;

 -- Separate rejected path on a second certificate.
 INSERT INTO market_rc073.certificate(company_id,contract_id,certificate_no,revision_no,period_id,measured_on,reference,document_id)
 VALUES(co,ct,2,1,per,'2027-01-31','D-2',doc);
 INSERT INTO market_rc073.certificate_review(company_id,contract_id,certificate_no,author_id)
 VALUES(co,ct,2,author);
 UPDATE market_rc073.certificate_review SET submitted_sha256=proof WHERE (company_id,contract_id,certificate_no)=(co,ct,2);
 UPDATE market_rc073.certificate SET state='submitted',row_version=2 WHERE (company_id,contract_id,certificate_no)=(co,ct,2);
 INSERT INTO market_rc073.certificate_event(company_id,contract_id,certificate_no,version,action,author_id,actor_id,reason,source_sha256)
 VALUES(co,ct,2,2,'submit',author,author,'Synthetic submission',proof);
 SET CONSTRAINTS ALL IMMEDIATE;
 SET CONSTRAINTS ALL DEFERRED;
 UPDATE market_rc073.certificate SET state='rejected',row_version=3 WHERE (company_id,contract_id,certificate_no)=(co,ct,2);
 INSERT INTO market_rc073.certificate_event(company_id,contract_id,certificate_no,version,action,author_id,actor_id,reason,source_sha256)
 VALUES(co,ct,2,3,'reject',author,reviewer,'Synthetic rejection',proof);
 SET CONSTRAINTS ALL IMMEDIATE;
 SET CONSTRAINTS ALL DEFERRED;
 -- 18: rejected certificate is terminal as well.
 PERFORM pg_temp.rc073_expect_fail(ARRAY[format('UPDATE market_rc073.certificate SET state=''validated'',row_version=3 WHERE (company_id,contract_id,certificate_no)=(%s,%s,2)',co,ct)],'55000');
 IF NOT EXISTS(SELECT 1 FROM market_rc073.certificate WHERE (company_id,contract_id,certificate_no)=(co,ct,2) AND state='rejected' AND row_version=3)
 THEN RAISE EXCEPTION 'Rejected state missing'; END IF;
 RAISE NOTICE 'PASS RC07.3: 18 negative SQL cases, approval and rejection, immutable history, no journal posting';
END $test$;
ROLLBACK;
SELECT 1 / CASE WHEN to_regnamespace('market_rc073') IS NULL THEN 1 ELSE 0 END AS rollback_verified;
"""


def main():
    # Never use a remote DSN, local service outside CI, or real credentials.
    env = os.environ
    if env.get('GITHUB_ACTIONS') != 'true' or env.get('DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST') != '1':
        raise RuntimeError('Disposable GitHub CI only')
    expected = {'PGHOST':'127.0.0.1','PGPORT':'5432','PGUSER':'diavifin_test',
                'PGDATABASE':'diavifin_test_normalized','PGPASSWORD':'synthetic-ci-only'}
    if any(env.get(k)!=v for k,v in expected.items()):
        raise RuntimeError('Unexpected CI connection')
    pre = (DOCS/'01_MODELE_MARCHES_DECOMPTES_PROPOSITION.sql').read_text(encoding='utf-8').rstrip()
    if not pre.endswith('\nROLLBACK;'):
        raise RuntimeError('Proposal is not rollback-only')
    controls = (DOCS/'02_CONTROLES_VALIDATION_PROPOSITION.sql').read_text(encoding='utf-8')
    sql = pre[:-len('ROLLBACK;')] + '\n' + controls + '\n' + CASES
    child_env = {'PATH':env.get('PATH','/usr/bin:/bin'), **expected}
    subprocess.run(['psql','-X','-v','ON_ERROR_STOP=1','-f','-'],input=sql,
                   text=True,env=child_env,check=True,timeout=120)


if __name__ == '__main__':
    main()
