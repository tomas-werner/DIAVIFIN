"""Physical PostgreSQL rehearsal; transaction rolled back, no real data."""
import os
from pathlib import Path
import subprocess

ROOT=Path(__file__).resolve().parents[1]
SQL=ROOT/'docs'/'v5_rc073'/'10_PERSISTANCE_SIMULATION_PROPOSITION.sql'
CASES=r"""
SET LOCAL statement_timeout='45s';
DO $test$
DECLARE org bigint; co bigint; other_co bigint; actor bigint; outsider bigint;
 fy bigint; per bigint; prj bigint; party bigint; ct bigint; sc bigint;
 data jsonb:='{"reference":"Synthetic","revisions":[{"revision_no":1}],"certificates":[],"advances":[]}'::jsonb;
 data2 jsonb; out jsonb; h text; n integer; k text:='draft-ci-'||txid_current();
BEGIN
 INSERT INTO core.organization(code,name) VALUES(k,'Synthetic') RETURNING id INTO org;
 INSERT INTO core.company(organization_id,code,legal_name) VALUES(org,'D1','Synthetic A') RETURNING id INTO co;
 INSERT INTO core.company(organization_id,code,legal_name) VALUES(org,'D2','Synthetic B') RETURNING id INTO other_co;
 INSERT INTO core.app_user(external_subject,email,display_name) VALUES(k||'-a',k||'-a@example.invalid','Synthetic actor') RETURNING id INTO actor;
 INSERT INTO core.app_user(external_subject,email,display_name) VALUES(k||'-b',k||'-b@example.invalid','Synthetic outsider') RETURNING id INTO outsider;
 INSERT INTO core.organization_member VALUES(org,actor,'analyst',true),(org,outsider,'analyst',true);
 INSERT INTO core.company_access VALUES(org,co,actor,'analyst'),(org,other_co,outsider,'analyst');
 INSERT INTO core.fiscal_year(company_id,label,start_date,end_date) VALUES(co,'2027','2027-01-01','2027-12-31') RETURNING id INTO fy;
 INSERT INTO core.period(company_id,fiscal_year_id,label,period_type,start_date,end_date) VALUES(co,fy,'Jan','month','2027-01-01','2027-01-31') RETURNING id INTO per;
 INSERT INTO core.project(company_id,code,name,validation_status) VALUES(co,'P','Synthetic','validated') RETURNING id INTO prj;
 INSERT INTO operations.party(company_id,code,legal_name,is_supplier,validation_status) VALUES(co,'0000000001','Synthetic supplier',true,'validated') RETURNING id INTO party;
 INSERT INTO operations.contract(company_id,party_id,reference,contract_type,start_date,currency_code,project_id,validation_status)
 VALUES(co,party,'M1','purchase','2027-01-01','MAD',prj,'validated') RETURNING id INTO ct;
 INSERT INTO planning.scenario(company_id,code,label,scenario_type,start_date,end_date)
 VALUES(co,'B','Synthetic','base','2027-01-01','2027-12-31') RETURNING id INTO sc;
 out:=market_draft_rc073.append_snapshot(co,ct,sc,per,actor,0,1,1,repeat('a',64),data);
 IF out->>'version_no'<>'1' OR out->>'state'<>'draft' OR out->>'approval_authorized'<>'false' THEN RAISE EXCEPTION 'First draft missing'; END IF;
 h:=out->>'snapshot_digest';
 data2:=jsonb_set(data,'{reference}','"Synthetic revised"');
 out:=market_draft_rc073.append_snapshot(co,ct,sc,per,actor,1,1,1,repeat('a',64),data2);
 IF out->>'version_no'<>'2' OR out->>'snapshot_digest'=h THEN RAISE EXCEPTION 'Version or digest missing'; END IF;
 SELECT count(*) INTO n FROM market_draft_rc073.snapshot WHERE company_id=co AND contract_id=ct;
 IF n<>2 OR NOT EXISTS(SELECT 1 FROM market_draft_rc073.snapshot WHERE company_id=co AND contract_id=ct AND version_no=1 AND payload=data AND snapshot_digest=h)
  OR NOT EXISTS(SELECT 1 FROM market_draft_rc073.snapshot WHERE company_id=co AND contract_id=ct AND version_no=2 AND previous_version=1 AND payload=data2)
 THEN RAISE EXCEPTION 'History not preserved'; END IF;
 BEGIN
  PERFORM market_draft_rc073.append_snapshot(co,ct,sc,per,actor,1,1,1,repeat('a',64),data);
  RAISE EXCEPTION 'Stale version accepted';
 EXCEPTION WHEN serialization_failure THEN NULL; END;
 BEGIN
  PERFORM market_draft_rc073.append_snapshot(co,ct,sc,per,actor,2,2,1,repeat('a',64),data);
  RAISE EXCEPTION 'Stale source accepted';
 EXCEPTION WHEN serialization_failure THEN NULL; END;
 BEGIN
  PERFORM market_draft_rc073.append_snapshot(co,ct,sc,per,outsider,2,1,1,repeat('a',64),data);
  RAISE EXCEPTION 'Cross company actor accepted';
 EXCEPTION WHEN insufficient_privilege THEN NULL; END;
 BEGIN
  PERFORM market_draft_rc073.append_snapshot(other_co,ct,sc,per,outsider,0,1,1,repeat('a',64),data);
  RAISE EXCEPTION 'Cross company market accepted';
 EXCEPTION WHEN check_violation THEN NULL; END;
 BEGIN
  PERFORM market_draft_rc073.append_snapshot(co,ct,sc,per,actor,2,1,1,repeat('a',64),data||'{"state":"validated"}');
  RAISE EXCEPTION 'Client validation accepted';
 EXCEPTION WHEN invalid_parameter_value THEN NULL; END;
 BEGIN
  UPDATE market_draft_rc073.snapshot SET payload=data2 WHERE company_id=co AND contract_id=ct AND version_no=1;
  RAISE EXCEPTION 'History update accepted';
 EXCEPTION WHEN object_not_in_prerequisite_state THEN NULL; END;
 BEGIN
  DELETE FROM market_draft_rc073.snapshot WHERE company_id=co AND contract_id=ct AND version_no=2;
  RAISE EXCEPTION 'History deletion accepted';
 EXCEPTION WHEN object_not_in_prerequisite_state THEN NULL; END;
 BEGIN
  TRUNCATE market_draft_rc073.snapshot;
  RAISE EXCEPTION 'History truncation accepted';
 EXCEPTION WHEN object_not_in_prerequisite_state THEN NULL; END;
 IF (SELECT count(*) FROM market_draft_rc073.snapshot WHERE company_id=co AND contract_id=ct)<>2 THEN RAISE EXCEPTION 'Unexpected write'; END IF;
 RAISE NOTICE 'PASS versioned draft SQL storage, stale source/version, scope, immutable history';
END $test$;
ROLLBACK;
SELECT 1 / CASE WHEN to_regnamespace('market_draft_rc073') IS NULL THEN 1 ELSE 0 END AS rollback_verified;
"""

def main():
    env=os.environ
    expected={'PGHOST':'127.0.0.1','PGPORT':'5432','PGUSER':'diavifin_test',
              'PGDATABASE':'diavifin_test_normalized','PGPASSWORD':'synthetic-ci-only'}
    if env.get('GITHUB_ACTIONS')!='true' or env.get('DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST')!='1' or any(env.get(k)!=v for k,v in expected.items()):
        raise RuntimeError('Disposable CI only')
    pre=SQL.read_text(encoding='utf-8').rstrip()
    if not pre.endswith('\nROLLBACK;'):raise RuntimeError('Rollback-only proposal required')
    subprocess.run(['psql','-X','-v','ON_ERROR_STOP=1','-f','-'],input=pre[:-len('ROLLBACK;')]+'\n'+CASES,
                   text=True,env={'PATH':env.get('PATH','/usr/bin:/bin'),**expected},check=True,timeout=120)

if __name__=='__main__':main()
