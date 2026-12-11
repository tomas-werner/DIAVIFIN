"""Physical PostgreSQL rehearsal; transaction rolled back, no real data."""
import os
import sys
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
 data2 jsonb; out jsonb; h text; proof text; n integer; k text:='draft-ci-'||txid_current();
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
 proof:=market_draft_rc073.source_context(co,ct,sc,per,actor)->>'source_digest';
 out:=market_draft_rc073.append_snapshot(co,ct,sc,per,actor,0,1,1,proof,data);
 IF out->>'version_no'<>'1' OR out->>'state'<>'draft' OR out->>'approval_authorized'<>'false' THEN RAISE EXCEPTION 'First draft missing'; END IF;
 h:=out->>'snapshot_digest';
 data2:=jsonb_set(data,'{reference}','"Synthetic revised"');
 out:=market_draft_rc073.append_snapshot(co,ct,sc,per,actor,1,1,1,proof,data2);
 IF out->>'version_no'<>'2' OR out->>'snapshot_digest'=h THEN RAISE EXCEPTION 'Version or digest missing'; END IF;
 SELECT count(*) INTO n FROM market_draft_rc073.snapshot WHERE company_id=co AND contract_id=ct;
 IF n<>2 OR NOT EXISTS(SELECT 1 FROM market_draft_rc073.snapshot WHERE company_id=co AND contract_id=ct AND version_no=1 AND payload=data AND snapshot_digest=h)
  OR NOT EXISTS(SELECT 1 FROM market_draft_rc073.snapshot WHERE company_id=co AND contract_id=ct AND version_no=2 AND previous_version=1 AND payload=data2)
 THEN RAISE EXCEPTION 'History not preserved'; END IF;
 out:=market_draft_rc073.list_snapshots(co,ct,sc,per,actor,NULL,1);
 IF out->>'head_version'<>'2' OR out->>'next_before'<>'2'
    OR out->'versions'->0->>'version_no'<>'2' OR out->'versions'->0 ? 'snapshot'
    OR out->'versions'->0->>'source_current'<>'true' THEN RAISE EXCEPTION 'History page invalid'; END IF;
 out:=market_draft_rc073.list_snapshots(co,ct,sc,per,actor,2,1);
 IF out->'versions'->0->>'version_no'<>'1' OR out->>'next_before' IS NOT NULL THEN
  RAISE EXCEPTION 'History cursor invalid'; END IF;
 out:=market_draft_rc073.load_snapshot(co,ct,sc,per,actor,1);
 IF out->'snapshot'<>data OR out->>'snapshot_digest'<>h OR out->>'source_current'<>'true' THEN
  RAISE EXCEPTION 'Old snapshot not preserved'; END IF;
 BEGIN
  PERFORM market_draft_rc073.list_snapshots(co,ct,sc,per,outsider,NULL,25);
  RAISE EXCEPTION 'Unauthorized history accepted';
 EXCEPTION WHEN insufficient_privilege THEN NULL; END;
 BEGIN
  PERFORM market_draft_rc073.load_snapshot(co,ct,sc,per,outsider,1);
  RAISE EXCEPTION 'Unauthorized snapshot accepted';
 EXCEPTION WHEN insufficient_privilege THEN NULL; END;
 BEGIN
  PERFORM market_draft_rc073.load_snapshot(co,ct,sc,per,actor,99);
  RAISE EXCEPTION 'Absent version accepted';
 EXCEPTION WHEN no_data_found THEN NULL; END;
 BEGIN
  PERFORM market_draft_rc073.append_snapshot(co,ct,sc,per,actor,1,1,1,proof,data);
  RAISE EXCEPTION 'Stale version accepted';
 EXCEPTION WHEN serialization_failure THEN NULL; END;
 BEGIN
  PERFORM market_draft_rc073.append_snapshot(co,ct,sc,per,actor,2,2,1,proof,data);
  RAISE EXCEPTION 'Stale source accepted';
 EXCEPTION WHEN serialization_failure THEN NULL; END;
 BEGIN
  PERFORM market_draft_rc073.append_snapshot(co,ct,sc,per,outsider,2,1,1,proof,data);
  RAISE EXCEPTION 'Cross company actor accepted';
 EXCEPTION WHEN insufficient_privilege THEN NULL; END;
 BEGIN
  PERFORM market_draft_rc073.append_snapshot(other_co,ct,sc,per,outsider,0,1,1,proof,data);
  RAISE EXCEPTION 'Cross company market accepted';
 EXCEPTION WHEN check_violation THEN NULL; END;
 BEGIN
  PERFORM market_draft_rc073.append_snapshot(co,ct,sc,per,actor,2,1,1,proof,data||'{"state":"validated"}');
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
 UPDATE planning.scenario SET row_version=row_version+1 WHERE id=sc;
 out:=market_draft_rc073.load_snapshot(co,ct,sc,per,actor,1);
 IF out->>'source_current'<>'false' OR out->'snapshot'<>data THEN
  RAISE EXCEPTION 'Stale source history not flagged'; END IF;
 BEGIN
  PERFORM market_draft_rc073.append_snapshot(co,ct,sc,per,actor,2,1,2,proof,data);
  RAISE EXCEPTION 'Stale digest accepted';
 EXCEPTION WHEN serialization_failure THEN NULL; END;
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
    adapter_roundtrip(expected,pre)

def adapter_roundtrip(expected,pre):
    """Actual Python -> SQL -> Python using a second rollback-only fixture."""
    import psycopg
    from fastapi import HTTPException
    sys.path.insert(0,str(ROOT))
    from backend import market_draft_recipe as adapter
    conn_args=dict(host=expected['PGHOST'],port=int(expected['PGPORT']),user=expected['PGUSER'],
                   password=expected['PGPASSWORD'],dbname=expected['PGDATABASE'])
    with psycopg.connect(**conn_args) as conn:
        with conn.transaction(force_rollback=True):
            conn.execute(pre[pre.index('BEGIN;')+len('BEGIN;'): -len('ROLLBACK;')],prepare=False)
            def ident(q,args=()):
                return conn.execute(q,args).fetchone()[0]
            key=ident("SELECT 'draft-adapter-'||txid_current()")
            org=ident("INSERT INTO core.organization(code,name) VALUES(%s,'Synthetic') RETURNING id",(key,))
            co=ident("INSERT INTO core.company(organization_id,code,legal_name) VALUES(%s,'A','Synthetic') RETURNING id",(org,))
            actor=ident("INSERT INTO core.app_user(external_subject,email,display_name) VALUES(%s,%s,'Synthetic') RETURNING id",(key,key+'@example.invalid'))
            conn.execute("INSERT INTO core.organization_member VALUES(%s,%s,'analyst',true)",(org,actor))
            conn.execute("INSERT INTO core.company_access VALUES(%s,%s,%s,'analyst')",(org,co,actor))
            fy=ident("INSERT INTO core.fiscal_year(company_id,label,start_date,end_date) VALUES(%s,'2027','2027-01-01','2027-12-31') RETURNING id",(co,))
            per=ident("INSERT INTO core.period(company_id,fiscal_year_id,label,period_type,start_date,end_date) VALUES(%s,%s,'Jan','month','2027-01-01','2027-01-31') RETURNING id",(co,fy))
            prj=ident("INSERT INTO core.project(company_id,code,name,validation_status) VALUES(%s,'P','Synthetic','validated') RETURNING id",(co,))
            party=ident("INSERT INTO operations.party(company_id,code,legal_name,is_supplier,validation_status) VALUES(%s,'0000000001','Synthetic',true,'validated') RETURNING id",(co,))
            ct=ident("INSERT INTO operations.contract(company_id,party_id,reference,contract_type,start_date,currency_code,project_id,validation_status) VALUES(%s,%s,'M1','purchase','2027-01-01','MAD',%s,'validated') RETURNING id",(co,party,prj))
            sc=ident("INSERT INTO planning.scenario(company_id,code,label,scenario_type,start_date,end_date) VALUES(%s,'B','Synthetic','base','2027-01-01','2027-12-31') RETURNING id",(co,))
            scope=adapter.Scope(co,ct,sc,per,actor)
            source=adapter.context(conn,scope)
            payload=dict(reference='Synthetic',revisions=[dict(revision_no=1,effective_on='2027-01-01',reference='M1',document_id=1,
                        items=[dict(item_code='A',contracted_quantity='100',unit_price_ht='1000',tax_fraction='0.2')])],
                        certificates=[dict(certificate_no=1,revision_no=1,measured_on='2027-01-31',period_start='2027-01-01',period_end='2027-01-31',
                         reference='D1',document_id=2,lines=[dict(item_code='A',period_quantity='20')],adjustments=[])],advances=[])
            first=adapter.save(conn,scope,payload,0,source['source_digest'])
            assert first['receipt']['version_no']==1
            assert first['report']['cumulative_certified_ht']=='20000.00'
            assert first['report']['remaining_quantity_estimate_ht']=='80000.00'
            second=dict(payload,reference='Revised')
            assert adapter.save(conn,scope,second,1,source['source_digest'])['receipt']['version_no']==2
            assert adapter.history(conn,scope,limit=1)['next_before']==2
            assert adapter.load(conn,scope,1)['snapshot']==payload
            assert adapter.load(conn,scope,2)['snapshot']==second
            invalid=dict(payload,certificates=[dict(payload['certificates'][0],lines=[dict(item_code='A',period_quantity='101')])])
            try:adapter.save(conn,scope,invalid,2,source['source_digest'])
            except HTTPException:pass
            else:raise AssertionError('Invalid financial calculation saved')
            assert adapter.history(conn,scope)['head_version']==2
        assert conn.execute("SELECT to_regnamespace('market_draft_rc073') IS NULL").fetchone()[0]
    print('PASS actual Python/PostgreSQL draft calculation, save, history, load and rollback')

if __name__=='__main__':main()
