"""Shared synthetic anchors and atomic rollback of four business tables."""
import copy, os, sys, tempfile
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from sqlalchemy import create_engine,text
from sqlalchemy.engine import URL
from backend import (global_transaction_rehearsal as g, migration_preservation as mp,
                     intercompany_migration as im, reference_migration as ref,
                     report_snapshot_migration as rm)
from tests.test_report_snapshot_migration_v4rc22 import fixture
from tests.test_intercompany_migration_v4rc22 import fixture as inter_fixture
from tests.test_reference_migration_v4rc22 import data as ref_data


def reject(fn,*args):
    try:fn(*args)
    except ValueError:return
    raise AssertionError('Expected refusal')


def source(td):
    dest,wid,*_=fixture(td); snap=mp.full_snapshot(dest)
    # Real server report proofs in a synthetic source; additional workspaces and
    # global rows here are a test overlay, not a real frozen database migration.
    other='other-synthetic-workspace'; states=snap['workspaces']; states[other]=inter_fixture()['w2']
    for w,source in ((wid,'w1'),(other,'w2')):
        states[w]['state']['rows'].update(copy.deepcopy(ref_data()[source]['state']['rows']))
    a=copy.deepcopy(inter_fixture()['w1']['state']['rows'][im.FORM]);a[0]['values']['period_id']='period'
    states[wid]['state']['rows'][im.FORM]=a
    binding={'source_sha256':im.digest(states),'scope_reference':'Synthetic common scope only','links':[
        {'workspace_id':wid,'company_source_id':'co','counterparty_token':'partner-b','counterparty_workspace_id':other,'counterparty_source_id':'co'},
        {'workspace_id':other,'company_source_id':'co','counterparty_token':'partner-a','counterparty_workspace_id':wid,'counterparty_source_id':'co'}]}
    return snap,binding


def ddl(conn):
    for schema in ('core','reference','sector','reporting'):
        conn.execute(text(f"ATTACH DATABASE ':memory:' AS {schema}"))
    for sql in (
        'CREATE TABLE core.organization(id INTEGER PRIMARY KEY,code TEXT UNIQUE,name TEXT)',
        'CREATE TABLE core.company(id INTEGER PRIMARY KEY,organization_id INTEGER,code TEXT,legal_name TEXT,country_code TEXT,currency_code TEXT,accounting_standard TEXT,active INTEGER)',
        'CREATE TABLE core.fiscal_year(id INTEGER PRIMARY KEY,company_id INTEGER,label TEXT,start_date TEXT,end_date TEXT,closed INTEGER)',
        'CREATE TABLE core.period(id INTEGER PRIMARY KEY,company_id INTEGER,fiscal_year_id INTEGER,label TEXT,period_type TEXT,start_date TEXT,end_date TEXT,closed INTEGER)',
        'CREATE TABLE reference.currency(code TEXT PRIMARY KEY)',
        'CREATE TABLE reference.sector(code TEXT PRIMARY KEY)',
        "INSERT INTO reference.currency VALUES ('MAD'),('EUR')",
        "INSERT INTO reference.sector VALUES ('TRADE')",
        'CREATE TABLE reference.exchange_rate(id INTEGER PRIMARY KEY,base_currency TEXT,quote_currency TEXT,rate_date TEXT,rate TEXT,source_reference TEXT)',
        'CREATE TABLE reference.economic_observation(id INTEGER PRIMARY KEY,indicator_code TEXT,indicator_label TEXT,country_code TEXT,sector_code TEXT,observed_on TEXT,value TEXT,unit TEXT,source_reference TEXT,population_description TEXT,sample_size INTEGER,statistic TEXT,published_on TEXT,retrieved_at TEXT)',
        'CREATE TABLE sector.intercompany_transaction(id INTEGER PRIMARY KEY,company_id INTEGER,period_id INTEGER,counterparty_company_id INTEGER,transaction_type TEXT,reference TEXT,transaction_date TEXT,amount TEXT,currency_code TEXT,fx_rate_to_base TEXT,elimination_reference TEXT,source_type TEXT,source_document_id INTEGER,validation_status TEXT,created_by INTEGER,updated_by INTEGER,deleted_at TEXT,row_version INTEGER,CHECK(company_id<>counterparty_company_id))',
        'CREATE TABLE reporting.report_snapshot(id INTEGER PRIMARY KEY,company_id INTEGER,period_id INTEGER,scenario_id INTEGER,report_code TEXT,revision INTEGER,label TEXT,status TEXT,input_manifest TEXT,frozen_payload TEXT,export_document_id INTEGER,approved_by INTEGER,approved_at TEXT,created_at TEXT,UNIQUE(company_id,period_id,report_code,revision))',
        "INSERT INTO core.organization VALUES (99,'EXISTING','Existing synthetic anchor')"):
        conn.execute(text(sql))


def exercise(conn,snap,binding,*,faults=True):
    original=copy.deepcopy(snap); baseline=g._baseline(conn)
    result=g.rehearse(conn,snap,binding)
    assert result['staged_tables']==4 and result['anchor_tables']==4 and result['companies_staged']==2
    assert result['rollback_verified'] and result['normalized_rows_persisted']==0 and not result['production_authorized']
    assert result['components']['references']['rows_checked']==2 and result['components']['references']['origins_preserved_in_plan']==4
    assert result['components']['intercompany']['rows_checked']==2 and result['components']['reports']['rows_checked']==2,result
    assert g._baseline(conn)==baseline and snap==original
    if faults:
        bad=copy.deepcopy(binding);bad['source_sha256']='0'*64
        reject(g.rehearse,conn,snap,bad)
        # Both reports must use the same company anchor as one of the
        # intercompany transactions, not a duplicate fixture organization.
        verify=rm.verify
        def corrupt(connection,org,expected):
            assert all(connection.execute(text('SELECT count(*) FROM '+t)).scalar_one()>0 for t in g.TABLES)
            count=connection.execute(text('SELECT count(*) FROM reporting.report_snapshot r JOIN sector.intercompany_transaction i ON i.company_id=r.company_id AND i.period_id=r.period_id')).scalar_one()
            assert count==2,count
            connection.execute(text("UPDATE reporting.report_snapshot SET label='corrupt'"))
            return verify(connection,org,expected)
        with patch.object(rm,'verify',side_effect=corrupt):reject(g.rehearse,conn,snap,binding)
        assert g._baseline(conn)==baseline
        # A late change to a shared anchor must invalidate the proof even if
        # every dependent row still references the original primary key.
        for table,field in zip(g.ANCHORS,('name','legal_name','label','label')):
            def change_anchor(connection,org,expected):
                checked=verify(connection,org,expected)
                scope=('id=:org' if table=='core.organization' else 'organization_id=:org'
                       if table=='core.company' else
                       'company_id IN (SELECT id FROM core.company WHERE organization_id=:org)')
                affected=connection.execute(text(f"UPDATE {table} SET {field}='altered' WHERE "+scope),{'org':org})
                assert affected.rowcount>0
                return checked
            with patch.object(rm,'verify',side_effect=change_anchor):
                try:g.rehearse(conn,snap,binding)
                except ValueError as exc:assert 'Shared anchor changed: '+table in str(exc),exc
                else:raise AssertionError('Undetected change in '+table)
            assert g._baseline(conn)==baseline and snap==original
        insert=im._insert
        def fail(connection,t,v):
            value=insert(connection,t,v)
            if t==im.FORM:raise ValueError('Injected intercompany failure')
            return value
        with patch.object(im,'_insert',side_effect=fail):reject(g.rehearse,conn,snap,binding)
        assert g._baseline(conn)==baseline
        # Reject occupied global target rather than overwrite any reference.
        sp=conn.begin_nested()
        try:
            conn.execute(text("INSERT INTO reference.exchange_rate(base_currency,quote_currency,rate_date,rate,source_reference) VALUES ('EUR','MAD','2026-01-02','10','occupied')"))
            reject(g.rehearse,conn,snap,binding)
        finally:sp.rollback()
        # A report-only workspace still gets an explicit non-aliased anchor.
        only=copy.deepcopy(snap)
        for item in only['workspaces'].values():item['state']['rows'][im.FORM]=[]
        b=copy.deepcopy(binding);b['source_sha256']=im.digest(only['workspaces']);b['links']=[]
        report_only=g.rehearse(conn,only,b)
        assert report_only['companies_staged']==1 and report_only['components']['reports']['rows_checked']==2 and report_only['components']['intercompany']['rows_checked']==0
        assert g.rehearse(conn,snap,binding)==result
        assert g._baseline(conn)==baseline and snap==original
    return result


def main():
    with tempfile.TemporaryDirectory() as td:
        snap,binding=source(td);e=create_engine('sqlite://')
        try:
            with e.begin() as conn:ddl(conn)
            with e.begin() as conn:assert not exercise(conn,snap,binding)['postgresql_executed']
        finally:e.dispose()
        if '--postgres' in sys.argv:
            url=URL.create('postgresql+psycopg',username=os.environ['PGUSER'],password=os.environ['PGPASSWORD'],host=os.environ['PGHOST'],port=int(os.environ['PGPORT']),database=os.environ['PGDATABASE'])
            e=create_engine(url,isolation_level='REPEATABLE READ',hide_parameters=True)
            try:
                with e.connect() as conn:
                    tx=conn.begin()
                    try:assert exercise(conn,snap,binding,faults=True)['postgresql_executed']
                    finally:tx.rollback()
            finally:e.dispose()
        else:print('SKIP PostgreSQL global combined transaction: run isolated v4-migration profile')
    print('PASS late changes rejected in all four shared anchors, rollback and retry verified')
    print('PASS global reference, intercompany and report shared anchors; four business tables, four anchor tables; late and mid-stage failures rolled back; report-only and occupied-target controls.')

if __name__=='__main__':main()
