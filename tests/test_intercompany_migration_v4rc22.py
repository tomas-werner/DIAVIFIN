"""Synthetic multi-company projection; explicit binding and rollback, no eliminations."""
import copy
import json
import os
import sys
import tempfile
from pathlib import Path
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from backend import intercompany_migration as im, collaboration as c, migration_preservation as mp
from backend.backup import backup
from backend.recovery_drill import fingerprint
from tests.test_records import row, H
from tests.test_operational_bi_v4rc8 import populate


def fixture():
    states={}
    for w,code,currency,token,amount,rate in [('w1','SYN_A','MAD','partner-b','1234.1234','10.1234567890'),('w2','SYN_B','EUR','partner-a','-1234.1234','1')]:
        s=c.empty_state()
        s['rows']={'core.company':[row('co',dict(code=code,legal_name='Synthetic '+code,country_code='MA',currency_code=currency,accounting_standard='CGNC'))],
                   'core.fiscal_year':[row('fy',dict(label='2026',start_date='2026-01-01',end_date='2026-12-31'),'co')],
                   'core.period':[row('p',dict(fiscal_year_id='fy',label='February',period_type='month',start_date='2026-02-01',end_date='2026-02-28'),'co','fy')],
                   im.FORM:[row('tx',dict(period_id='p',counterparty_company_id=token,transaction_type='balance',reference='000012',transaction_date='2026-02-15',amount=amount,currency_code='EUR',fx_rate_to_base=rate),'co','fy')]}
        states[w]={'revision':3,'state':s}
    return states


def binding(states):
    return {'source_sha256':im.digest(states),'scope_reference':'Synthetic operator scope only','links':[
        {'workspace_id':'w1','company_source_id':'co','counterparty_token':'partner-b','counterparty_workspace_id':'w2','counterparty_source_id':'co'},
        {'workspace_id':'w2','company_source_id':'co','counterparty_token':'partner-a','counterparty_workspace_id':'w1','counterparty_source_id':'co'}]}


def reject(fn,*args):
    try:fn(*args)
    except (ValueError,TypeError,KeyError):return
    raise AssertionError('Expected rejection')


def sql_recipe(plan):
    e=create_engine('sqlite://')
    try:
        with e.begin() as conn:
            for schema in ('core','sector'):conn.execute(text(f"ATTACH DATABASE ':memory:' AS {schema}"))
            conn.execute(text('CREATE TABLE core.organization(id INTEGER PRIMARY KEY,code TEXT UNIQUE,name TEXT)'))
            conn.execute(text('CREATE TABLE core.company(id INTEGER PRIMARY KEY,organization_id INTEGER,code TEXT,legal_name TEXT,currency_code TEXT,country_code TEXT,accounting_standard TEXT,active INTEGER)'))
            conn.execute(text('CREATE TABLE core.fiscal_year(id INTEGER PRIMARY KEY,company_id INTEGER,label TEXT,start_date TEXT,end_date TEXT,closed INTEGER)'))
            conn.execute(text('CREATE TABLE core.period(id INTEGER PRIMARY KEY,company_id INTEGER,fiscal_year_id INTEGER,label TEXT,period_type TEXT,start_date TEXT,end_date TEXT,closed INTEGER)'))
            conn.execute(text('CREATE TABLE sector.intercompany_transaction(id INTEGER PRIMARY KEY,company_id INTEGER,period_id INTEGER,counterparty_company_id INTEGER,transaction_type TEXT,reference TEXT,transaction_date TEXT,amount TEXT,currency_code TEXT,fx_rate_to_base TEXT,elimination_reference TEXT,source_type TEXT,source_document_id INTEGER,validation_status TEXT,created_by INTEGER,updated_by INTEGER,deleted_at TEXT,row_version INTEGER,CHECK(company_id<>counterparty_company_id))'))
        with e.connect() as conn:
            tx=conn.begin()
            try:
                org,companies,periods=im._synthetic_targets(conn,plan)
                assert companies['w1']!=companies['w2'] and periods['w1','p']!=periods['w2','p']
                values=im._expected(conn,plan,org,companies,periods)
                assert values[0]['company_id']==companies['w1'] and values[0]['counterparty_company_id']==companies['w2']
                assert values[1]['company_id']==companies['w2'] and values[1]['counterparty_company_id']==companies['w1']
                assert all(x['validation_status']=='draft' and x['elimination_reference'] is None for x in values)
                reject(im._expected,conn,plan,org,{'w1':companies['w1'],'w2':companies['w1']},periods)
                reject(im._expected,conn,plan,org,{'w1':companies['w2'],'w2':companies['w1']},periods)
                reject(im._expected,conn,plan,org,companies,{**periods,('w1','p'):periods['w2','p']})
                for sql in ("UPDATE core.company SET organization_id=99 WHERE id=:id", "UPDATE core.company SET currency_code='USD' WHERE id=:id", "UPDATE core.company SET active=0 WHERE id=:id", "UPDATE core.company SET code='WRONG' WHERE id=:id", "UPDATE core.period SET closed=1", "UPDATE core.period SET label='Wrong period'", "UPDATE core.fiscal_year SET end_date='2026-01-01'"):
                    with conn.begin_nested() as sp:
                        conn.execute(text(sql),{'id':companies['w2']});reject(im._expected,conn,plan,org,companies,periods);sp.rollback()
                expected={im._insert(conn,im.FORM,v):v for v in values}
                assert im.verify(conn,org,expected)=={'rows_checked':2,'fields_checked':2*len(im.COLS)}
                for sql in ("UPDATE sector.intercompany_transaction SET amount='1234.1235'", "UPDATE sector.intercompany_transaction SET fx_rate_to_base='10.1234567891'", "UPDATE sector.intercompany_transaction SET reference='12'", "UPDATE sector.intercompany_transaction SET period_id=999", "UPDATE sector.intercompany_transaction SET validation_status='approved'", "UPDATE sector.intercompany_transaction SET elimination_reference='not-approved'", "UPDATE sector.intercompany_transaction SET source_document_id=999", "DELETE FROM sector.intercompany_transaction WHERE id=(SELECT min(id) FROM sector.intercompany_transaction)"):
                    with conn.begin_nested() as sp:
                        conn.execute(text(sql));reject(im.verify,conn,org,expected);sp.rollback()
                assert im.verify(conn,org,expected)['rows_checked']==2
            finally:tx.rollback()
        with e.connect() as conn:
            for table in ('core.organization','core.company','core.fiscal_year','core.period',im.FORM):assert conn.execute(text(f'SELECT count(*) FROM {table}')).scalar_one()==0
    finally:e.dispose()


def main():
    states=fixture();bind=binding(states);p=im.prepare(states,bind)
    assert p['report']['counts']=={'source_rows':2,'candidate_rows':2},p['report']
    assert im.inventory(states)['counts']=={'source_rows':2,'binding_required_preserve':2}
    assert not p['report']['scope_legally_verified'] and not p['report']['reciprocal_matching_certified']
    assert '000012' not in json.dumps(p['report']) and 'partner-a' not in json.dumps(p['report']) and 'SYN_A' not in json.dumps(p['report'])
    assert im.inventory({})['counts']=={}
    for mutate in (lambda x:x.update(source_sha256='0'*64),lambda x:x.update(scope_reference=''),lambda x:x['links'][0].update(counterparty_workspace_id='w1'),lambda x:x['links'][0].update(counterparty_source_id='wrong'),lambda x:x['links'][0].update(counterparty_token='co'),lambda x:x['links'][0].update(company_source_id='wrong'),lambda x:x['links'].append(copy.deepcopy(x['links'][0])),lambda x:x['links'][0].update(extra=True)):
        bad=copy.deepcopy(bind);mutate(bad);reject(im.prepare,states,bad)
    cases=[({'period_id':'missing'},'invalid_preserve'),({'transaction_date':'2026-03-01'},'invalid_preserve'),({'transaction_date':'2026-02-30'},'invalid_preserve'),({'amount':'1.12345'},'invalid_preserve'),({'amount':True},'invalid_preserve'),({'currency_code':'BAD'},'invalid_preserve'),({'fx_rate_to_base':'0'},'invalid_preserve'),({'fx_rate_to_base':'10.12345678901'},'invalid_preserve'),({'fx_rate_to_base':None},'invalid_preserve'),({'currency_code':'MAD','fx_rate_to_base':'2'},'invalid_preserve'),({'counterparty_company_id':'co'},'invalid_preserve'),({'reference':''},'invalid_preserve'),({'source_document_id':'missing'},'document_or_elimination_preserve'),({'elimination_reference':'ELIM-1'},'document_or_elimination_preserve'),({'unknown':'x'},'invalid_preserve'),({'counterparty_company_id':'other-token'},'binding_required_preserve')]
    for changes,reason in cases:
        bad=copy.deepcopy(states);bad['w1']['state']['rows'][im.FORM][0]['values'].update(changes)
        counts=im.prepare(bad,binding(bad))['report']['counts'];assert counts[reason]==1 and counts['candidate_rows']==1,(changes,counts)
    bad=copy.deepcopy(states);bad['w1']['revision']+=1;reject(im.prepare,bad,bind)
    bad=copy.deepcopy(states);bad['w1']['state']['rows'][im.FORM][0]['deleted']=True;assert im.prepare(bad,binding(bad))['report']['counts']['archived_preserve']==1
    bad=copy.deepcopy(states);bad['w1']['state']['rows'][im.FORM][0]['status']='approved';assert im.prepare(bad,binding(bad))['rows'][0]['source_status']=='approved'
    bad=copy.deepcopy(states);bad['w1']['state']['rows'][im.FORM].append({**copy.deepcopy(bad['w1']['state']['rows'][im.FORM][0]),'id':'tx2'});assert im.prepare(bad,binding(bad))['report']['counts']['duplicate_reference_preserve']==2
    for field in ('code','ice'):
        bad=copy.deepcopy(states)
        for item in bad.values():item['state']['rows']['core.company'][0]['values'][field]='123456789012345'
        assert im.inventory(bad)['counts']['company_preserve']==2;reject(im.prepare,bad,binding(bad))
    sql_recipe(p)
    # Exercise an actual frozen pilot with two dossiers and repeated local IDs.
    with tempfile.TemporaryDirectory() as td:
        db,_,clients,wid,url,_=populate(td);admin=clients['admin'];old=admin.get(url).raise_for_status().json();s=old['state']
        # The existing pilot has a February period, whose identity is read from the source.
        period=next(r for r in s['rows']['core.period'] if r['values']['start_date']=='2026-02-01')
        s['rows'][im.FORM]=[row('ic-source',dict(period_id=period['id'],counterparty_company_id='partner-b',transaction_type='balance',reference='000012',transaction_date='2026-02-15',amount='1234.1234',currency_code='MAD'),'co','fy')]
        admin.put(url,headers=H,json={'revision':old['revision'],'state':s}).raise_for_status()
        other=admin.post('/api/collab/admin/workspaces',headers=H,json={'label':'Other synthetic entity'}).raise_for_status().json()['id']
        admin.put('/api/collab/workspaces/'+other,headers=H,json={'revision':0,'state':states['w2']['state']}).raise_for_status()
        c._engine.dispose();c._engine=None
        dest=Path(td)/'frozen.sqlite3';backup(db,dest);before=fingerprint(dest);snap=mp.full_snapshot(dest)
        report=mp.report(snap,'0'*64)['intercompany_inventory']
        assert report['counts']=={'source_rows':2,'binding_required_preserve':2},report
        assert fingerprint(dest)==before and '000012' not in json.dumps(report)
    reject(im.postgres_synthetic,states,bind,'postgresql+psycopg://user:pass@remote.example/diavifin_test_fake')
    if '--postgres' in sys.argv:
        assert os.getenv('PGHOST')=='127.0.0.1' and os.getenv('PGDATABASE')=='diavifin_test_rc301_v4_migration'
        target=URL.create('postgresql+psycopg',username=os.environ['PGUSER'],password=os.environ['PGPASSWORD'],host=os.environ['PGHOST'],port=int(os.environ['PGPORT']),database=os.environ['PGDATABASE'])
        proof=im.postgres_synthetic(states,bind,target);assert proof['rows_checked']==2 and proof['rolled_back']
        e=create_engine(target,hide_parameters=True)
        try:
            with e.connect() as conn:assert conn.execute(text("SELECT count(*) FROM core.organization WHERE code='RC22_INTERCO_RECIPE'")).scalar_one()==0
        finally:e.dispose()
        print('PASS physical PostgreSQL intercompany recipe and rollback')
    else:print('SKIP PostgreSQL intercompany recipe: run isolated v4-migration profile')
    print('PASS multisociety explicit binding, 16 invalid/preserved values, 10 SQL target scope checks, 8 readback alterations, frozen-source inventory and rollback; no eliminations')


if __name__=='__main__':main()
