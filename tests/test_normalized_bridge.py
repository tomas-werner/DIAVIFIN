"""Verify mapping and rejection rules; optional actual PostgreSQL recipe in CI."""
import copy,os,sys,tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
from backend.normalized_bridge import prepare,read_plan,apply_test
from backend.server import app
from backend import collaboration as c
from fastapi.testclient import TestClient
from tests.test_records import row
from decimal import Decimal
from sqlalchemy import create_engine,text
H={'X-DIAVIFIN-Request':'workspace'}
s=c.empty_state();s['rows']={'core.company':[row('co',dict(code='RECIPE',legal_name='Synthetic',country_code='MA',currency_code='MAD',accounting_standard='CGNC',active=True))], 'core.fiscal_year':[row('fy',dict(label='2025',start_date='2025-01-01',end_date='2025-12-31',closed=True),'co')], 'core.period':[row('p',dict(fiscal_year_id='fy',label='2025',period_type='year',start_date='2025-01-01',end_date='2025-12-31'),'co','fy')], 'accounting.statement_snapshot':[row('snap',dict(period_id='p',label='Bilan',revision=1),'co','fy')], 'accounting.statement_line':[row('sales',dict(snapshot_id='snap',statement_type='income_statement',line_code='DF_SALES',line_label='CA',side='income',amount='1000.1234',unit='MAD'),'co','fy')], 'core.establishment':[row('extra',dict(code='EX',name='Excluded'),'co')]}
# All approved source statuses become draft for review in target.
s['rows']['accounting.statement_line'][0]['status']='approved';p=prepare(s,'wid',3);assert len(p['rows'])==5 and p['summary']['excluded_forms']=={'core.establishment':1};assert p['rows'][-1]['values']['amount']==Decimal('1000.1234') and p['rows'][-1]['values']['validation_status']=='draft' and p['rows'][-1]['source_status']=='approved';assert p['rows'][1]['values']['closed'] is False
for kind in ['amount','reference','duplicate','date','unit','missing_country']:
    bad=copy.deepcopy(s);l=bad['rows']['accounting.statement_line'][0]
    if kind=='amount':l['values']['amount']='100.12345'
    elif kind=='reference':l['values']['snapshot_id']='outside'
    elif kind=='duplicate':r=copy.deepcopy(l);r['id']='other';bad['rows']['accounting.statement_line'].append(r)
    elif kind=='date':bad['rows']['core.period'][0]['values']['end_date']='2026-01-01'
    elif kind=='unit':l['values']['unit']='USD'
    else:del bad['rows']['core.company'][0]['values']['country_code']
    try:prepare(bad,'wid',3);raise AssertionError(kind+' accepted')
    except ValueError:pass
# Use actual verified SQLite source; no database production data in recipe.
with tempfile.TemporaryDirectory() as td:
    src=Path(td)/'source.sqlite3';os.environ['DIAVIFIN_DATABASE_URL']='sqlite:///'+str(src);c.create_account('bridge-admin','Synthetic','Synthetic-test-1!',True);t=TestClient(app);t.post('/api/collab/login',headers=H,json={'login':'bridge-admin','password':'Synthetic-test-1!'}).raise_for_status();wid=t.post('/api/collab/admin/workspaces',headers=H,json={'label':'Synthetic bridge'}).json()['id'];s['rows']['accounting.statement_line'][0]['status']='draft';s['rows']['core.fiscal_year'][0]['values']['closed']=False
    t.put('/api/collab/workspaces/'+wid,headers=H,json={'revision':0,'state':s}).raise_for_status();plan=read_plan(src,wid);assert len(plan['rows'])==5 and plan['source_revision']==1
    pg=os.getenv('DIAVIFIN_TEST_DATABASE_URL')
    if pg:
        r=apply_test(plan,pg,'RC4_RECIPE');assert r['mapped']==5
        e=create_engine(pg)
        with e.connect() as conn:
            assert conn.execute(text('SELECT amount FROM accounting.statement_line')).scalar_one()==Decimal('1000.1234')
            assert conn.execute(text('SELECT count(*) FROM pilot_bridge.source_map')).scalar_one()==5
        e.dispose()
        print('PASS actual PostgreSQL bridge')
    else:print('SKIP PostgreSQL apply: no disposable server configured')
print('PASS RC4 normalized bridge: exact decimal, 5 tables, omitted scope, approval reset, references/duplicates/period/unit rejected, verified source.')
