"""RC31.2: real pilot API on SQLite, exact joint plan, optional isolated PG."""
import copy,json,os,sys,tempfile
from pathlib import Path
from decimal import Decimal
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from fastapi.testclient import TestClient
from sqlalchemy import create_engine,text
from sqlalchemy.engine import URL
from backend.server import app
from backend import collaboration as c,unified_projection as u,accounting_ledger as l,normalized_bridge as b
from tests.test_commercial_projection_rc21 import fixture
from tests.test_records import H


def setup(td):
    os.environ.pop('DIAVIFIN_TEST_DATABASE_URL',None)
    os.environ['DIAVIFIN_DATABASE_URL']='sqlite:///'+str(Path(td)/'source.sqlite3')
    pw='Synthetic-only-312!';clients={}
    for role in ('admin','editor','outside'):
        uid=c.create_account('rc312-'+role,role,pw,role=='admin');client=TestClient(app);client.post('/api/collab/login',headers=H,json={'login':'rc312-'+role,'password':pw}).raise_for_status();clients[role]=(uid,client)
    admin=clients['admin'][1];editor=clients['editor'][1];outside=clients['outside'][1];wid=admin.post('/api/collab/admin/workspaces',headers=H,json={'label':'RC312 Synthetic'}).json()['id'];url='/api/collab/workspaces/'+wid;adm='/api/collab/admin/workspaces/'+wid
    admin.put(adm+'/members',headers=H,json={'user_id':clients['editor'][0],'role':'editor'}).raise_for_status()
    s=fixture('RC312');s['rows'].pop('operations.payment_allocation');s['rows'].pop('operations.credit_allocation')
    for rows in s['rows'].values():
        for r in rows:r['status']='draft'
    r=admin.put(url,headers=H,json={'revision':0,'state':s});assert r.status_code==200,r.text
    for who,stage in [(editor,'submitted'),(admin,'reviewed'),(admin,'approved')]:
        cur=who.get(url).json();changes=[]
        for form in ('operations.invoice','operations.invoice_line','operations.invoice_due','treasury.payment'):
            for row in cur['state']['rows'][form]:
                row['status']=stage;changes.append({'form_code':form,'record':row,'expected_revision':cur['row_revisions'][row['id']]})
        r=who.patch(url+'/records',headers=H,json={'base_revision':cur['revision'],'changes':changes});assert r.status_code==200,r.text
    def rev():return admin.get(url).json()['revision']
    led=url+'/accounting-ledger';pr=url+'/accounting-proposals'
    admin.post(led+'/references',headers=H,json={'revision':rev(),'kind':'starter'}).raise_for_status()
    refs=admin.get(pr).json();ac={r['code']:r['id'] for r in refs['accounts']};j={r['code']:r['id'] for r in refs['journals']}
    req={'revision':rev(),'source_id':'inv-a','source_kind':'invoice','journal_id':j['VT'],'period_id':'period','entry_number':'P-F01','party_account_id':ac['3421'],'base_account_id':ac['7111'],'tax_account_id':ac['4455'],'payment_purpose':'settlement','confirm_single_base':True,'confirm_no_duplicate':True}
    pre=editor.post(pr+'/preview',headers=H,json=req);pre.raise_for_status();saved=editor.post(pr,headers=H,json={**req,'preview_sha256':pre.json()['proof']['sha256']});saved.raise_for_status();eid=saved.json()['id']
    for who,action in [(editor,'submit'),(admin,'review'),(admin,'approve')]:
        who.post(led+'/entries/'+eid+'/action',headers=H,json={'revision':rev(),'action':action}).raise_for_status()
    # Keep one draft in the same source; must not be added to the projected ledger.
    draft={'revision':rev(),'year_id':'fy','period_id':'period','journal_id':j['OD'],'accounting_date':'2026-03-01','entry_number':'DRAFT01','piece_reference':'DRAFT','label':'Non approuvée','lines':[{'account_id':ac['5141'],'label':'Draft','debit':'10','credit':'0'},{'account_id':ac['7111'],'label':'Draft','debit':'0','credit':'10'}]}
    editor.post(led+'/entries',headers=H,json=draft).raise_for_status()
    return admin,editor,outside,wid,url,eid


def local_transaction_adapter(state,wid,rev):
    """Exercise the shared extension with real SQLite transactions and toy target schema.
    Only the outer PG base loader is substituted, not the journal publisher/readback.
    This does NOT test PostgreSQL DDL, RLS or constraint triggers.
    """
    from tests.test_ledger_bridge_rc26 import sqlite_target
    engine=sqlite_target()
    with engine.begin() as conn:
        for schema in ('pilot_bridge','reporting'):conn.exec_driver_sql(f"ATTACH DATABASE ':memory:' AS {schema}")
        for ddl in ('ALTER TABLE core.company ADD COLUMN group_id INTEGER','ALTER TABLE core.company ADD COLUMN local_sector_id INTEGER','ALTER TABLE accounting.journal ADD COLUMN name TEXT','ALTER TABLE accounting.journal ADD COLUMN journal_type TEXT','ALTER TABLE accounting.journal ADD COLUMN source_type TEXT','ALTER TABLE accounting.journal ADD COLUMN validation_status TEXT','CREATE TABLE accounting.journal_entry(company_id INTEGER)','CREATE TABLE reporting.v_group_elimination_control(company_id INTEGER,within_limit BOOLEAN)','CREATE TABLE pilot_bridge.source_map(workspace_id TEXT,source_revision INTEGER,source_id TEXT,target_table TEXT,target_id INTEGER,source_status TEXT,row_sha256 TEXT,PRIMARY KEY(workspace_id,source_id))'):
            conn.exec_driver_sql(ddl)
    def outer(plans,url,org_code,*,_extension):
        base=plans[0];ids={r['source_id']:i for i,r in enumerate(base['rows'],1)};company=ids['co']
        with engine.begin() as conn:
            for r in base['rows']:
                t=r['table'];v=r['values'];sid=r['source_id'];tid=ids[sid]
                if t=='core.company':conn.execute(text('INSERT INTO core.company(id,code,legal_name,currency_code,active) VALUES(:id,:code,:legal_name,:currency_code,:active)'),{**v,'id':tid})
                elif t=='core.fiscal_year':conn.execute(text('INSERT INTO core.fiscal_year(id,company_id,label,start_date,end_date) VALUES(:id,:company_id,:label,:start_date,:end_date)'),{**v,'id':tid,'company_id':company})
                elif t=='core.period':conn.execute(text('INSERT INTO core.period(id,company_id,fiscal_year_id,start_date,end_date,period_type) VALUES(:id,:company_id,:fy,:start_date,:end_date,:period_type)'),{**v,'id':tid,'company_id':company,'fy':ids[r['references']['fiscal_year_id']]})
                elif t=='accounting.account':conn.execute(text('INSERT INTO accounting.account(id,company_id,code) VALUES(:id,:company_id,:code)'),{**v,'id':tid,'company_id':company})
                conn.execute(text('INSERT INTO pilot_bridge.source_map VALUES(:w,:r,:s,:t,:i,:status,:sha)'),{'w':wid,'r':rev,'s':sid,'t':t,'i':tid,'status':r['source_status'],'sha':r['sha256']})
            _extension(conn,base,ids,1,company)
        return [{'status':'synthetic_import_committed'}]
    publish=u.ledger.publish
    def fail_after(*args,**kwargs):publish(*args,**kwargs);raise ValueError('Synthetic rollback')
    with patch.object(b,'apply_many_test',side_effect=outer):
        with patch.object(u.ledger,'publish',side_effect=fail_after):
            try:u.apply_synthetic(state,wid,rev,'sqlite://');raise AssertionError('Expected rollback')
            except ValueError as ex:assert 'Synthetic rollback' in str(ex)
        with engine.connect() as conn:
            for t in ('core.company','pilot_bridge.source_map','accounting.journal','ledger_projection.snapshot','ledger_projection.line','ledger_projection.seal'):
                assert conn.execute(text('SELECT count(*) FROM '+t)).scalar_one()==0,t
        result=u.apply_synthetic(state,wid,rev,'sqlite://');assert result['status']=='synthetic_import_committed'
        with engine.connect() as conn:
            assert conn.execute(text('SELECT count(*) FROM ledger_projection.line')).scalar_one()==3
            assert conn.execute(text('SELECT count(*) FROM ledger_projection.seal')).scalar_one()==1
            assert conn.execute(text('SELECT count(*) FROM accounting.journal_entry')).scalar_one()==0
    engine.dispose()
    print('PASS SQLite adapter: actual extension and ledger readback, forced rollback, no official entry')


def main():
    pg='--postgres' in sys.argv
    if pg:
        assert os.getenv('DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST')=='1' and os.getenv('PGDATABASE','').startswith('diavifin_test_')
        target=URL.create('postgresql+psycopg',username=os.environ['PGUSER'],password=os.environ['PGPASSWORD'],host=os.environ['PGHOST'],port=int(os.environ['PGPORT']),database=os.environ['PGDATABASE'])
    with tempfile.TemporaryDirectory() as td:
        a,e,o,wid,url,eid=setup(td);path=url+'/unified-projection';raw=a.get(url).json();s=raw['state'];rev=raw['revision'];p=u.prepare(s,wid,rev);r=p['report'];assert r['approved_entries']==1 and r['approved_lines']==3 and r['journal_references']==1 and r['explicit_proposal_links']==1 and r['ledger_excluded_entries']==1 and r['ledger_excluded_lines']==2,r
        assert Decimal(r['total_debit'])==Decimal(r['total_credit'])==Decimal('1200') and r['coverage']['projected']==r['commercial_and_directory_rows']+5
        assert p['links']==[{'source_id':'inv-a','source_form':'operations.invoice','entry_id':eid}] and not r['production_authorized'] and not r['full_migration']
        q=a.get(path);assert q.status_code==200 and q.json()==r and q.headers['cache-control']=='no-store',q.text
        assert e.get(path).status_code==403 and o.get(path).status_code==404 and TestClient(app).get(path).status_code==401
        assert a.get(url).json()['revision']==rev
        # Any source mutation after capture must return 409, even for an authorized controller.
        original=u.prepare
        def stale(state,wid_,revision):
            plan=original(state,wid_,revision);cur=a.get(url).json();cur['state']['rows']['core.company'][0]['values']['trade_name']='Synthetic changed';a.put(url,headers=H,json={'revision':cur['revision'],'state':cur['state']}).raise_for_status();return plan
        with patch.object(u,'prepare',side_effect=stale):assert a.get(path).status_code==409
        raw=a.get(url).json();s=raw['state'];rev=raw['revision'];p=u.prepare(s,wid,rev)
        for change in (lambda s: next(x for x in s['rows'][l.ENTRY] if x['id']==eid)['rc27_proposal'].update(source_id='inv-b'),lambda s:next(x for x in s['rows'][l.LINE] if x['values']['entry_id']==eid)['values'].update(debit='999999'),lambda s:next(x for x in s['rows'][l.JOURNAL] if x['values']['code']=='VT')['values'].update(journal_type='unknown')):
            bad=copy.deepcopy(s);change(bad)
            try:u.prepare(bad,wid,rev);raise AssertionError('Invalid source accepted')
            except ValueError:pass
        try:b.apply_test(p['legacy']['base'],'sqlite://','REFUSE');raise AssertionError('Extension dropped')
        except ValueError as ex:assert 'Extension RC31.1' in str(ex)
        local_transaction_adapter(s,wid,rev)
        if pg:
            # Inject an exception AFTER all ledger inserts, before commit; both parts must roll back.
            eng=create_engine(target,hide_parameters=True)
            publish=u.ledger.publish
            def fail_after(*args,**kwargs):publish(*args,**kwargs);raise ValueError('Synthetic rollback')
            with patch.object(u.ledger,'publish',side_effect=fail_after):
                try:u.apply_synthetic(s,wid,rev,target);raise AssertionError('Expected rollback')
                except ValueError as ex:assert 'Synthetic rollback' in str(ex)
            with eng.connect() as conn:
                assert conn.execute(text('SELECT count(*) FROM core.organization')).scalar_one()==0
                assert conn.execute(text('SELECT count(*) FROM ledger_projection.snapshot')).scalar_one()==0
                assert conn.execute(text("SELECT to_regclass('pilot_bridge.projection_manifest') IS NULL")).scalar_one()
            u.apply_synthetic(s,wid,rev,target)
            with eng.connect() as conn:
                assert conn.execute(text('SELECT count(*) FROM ledger_projection.seal')).scalar_one()==1
                assert conn.execute(text('SELECT count(*) FROM accounting.journal_entry')).scalar_one()==0
                assert conn.execute(text('SELECT count(*) FROM ledger_projection.line')).scalar_one()==3
                assert conn.execute(text('SELECT count(*) FROM operations.invoice')).scalar_one()==4
                m=conn.execute(text('SELECT summary,source_state_sha256 FROM pilot_bridge.projection_manifest')).one();assert m[1]==p['report']['source_state_sha256'] and m[0]['rc312_lineage']==p['links']
            eng.dispose();print('PASS actual PostgreSQL atomic combined projection and forced rollback')
        else:print('SKIP PostgreSQL combined transaction: run isolated unified profile')
        print('PASS RC31.2 API, single source revision, exact proposal provenance, exclusion of draft, no duplicate IDs, stale and authorization controls')
if __name__=='__main__':main()
