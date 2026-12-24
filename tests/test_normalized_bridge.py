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
assert p['summary']['omitted_nonempty_fields']['core.fiscal_year.closed']==1
for flag in (False,True,'false',0):
    closure=copy.deepcopy(s)
    for form in ('core.fiscal_year','core.period'):closure['rows'][form][0]['values']['closed']=flag
    result=prepare(closure,'wid',3)
    for form in ('core.fiscal_year','core.period'):
        assert (form+'.closed' in result['summary']['omitted_nonempty_fields']) is (flag is not False)
        assert next(r for r in result['rows'] if r['table']==form)['values']['closed'] is False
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
# RC11: accounts, parent-before-child ordering and balance generated columns.
from tests.test_sage_intake_rc11 import RAW
from backend.sage_intake import plan as sage_plan,make_rows
b=copy.deepcopy(s);b['rows']['core.fiscal_year'][0]['values']['closed']=False
# Reuse the source schema with an independent synthetic 2025 fixture.
raw=RAW.replace(b'010126',b'010125').replace(b'150226',b'150225').replace(b'160226',b'160225')
summary,lines=sage_plan(b,1,raw,'cp850','p','RAN');assert summary['eligible']
sid,bid=make_rows(b,summary,lines,True)
p8=prepare(b,'wid',4);assert len(p8['rows'])==12 and p8['summary']['eligible']['accounting.balance_line']==3 and p8['summary']['excluded_forms']['imports.batch']==1
for z in p8['rows']:
    if z['table']=='accounting.balance_line':assert 'closing_debit' not in z['values'] and 'closing_credit' not in z['values']
for kind in ('closing','parent','cycle','duplicate','missing'):
    broken=copy.deepcopy(b)
    if kind=='closing':broken['rows']['accounting.balance_line'][0]['values']['closing_credit']='999'
    if kind=='parent':broken['rows']['accounting.account'][0]['values']['parent_id']='absent'
    if kind=='cycle':broken['rows']['accounting.account'][0]['values']['parent_id']=broken['rows']['accounting.account'][0]['id']
    if kind=='duplicate':broken['rows']['accounting.account'][1]['values']['code']=broken['rows']['accounting.account'][0]['values']['code']
    if kind=='missing':del broken['rows']['accounting.balance_line'][0]['values']['opening_debit']
    try:prepare(broken,'wid',4);raise AssertionError(kind+' accepted')
    except ValueError:pass

# Use actual verified SQLite source; no database production data in recipe.
with tempfile.TemporaryDirectory() as td:
    src=Path(td)/'source.sqlite3';os.environ['DIAVIFIN_DATABASE_URL']='sqlite:///'+str(src);c.create_account('bridge-admin','Synthetic','Synthetic-test-1!',True);t=TestClient(app);t.post('/api/collab/login',headers=H,json={'login':'bridge-admin','password':'Synthetic-test-1!'}).raise_for_status();wid=t.post('/api/collab/admin/workspaces',headers=H,json={'label':'Synthetic bridge'}).json()['id'];s['rows']['accounting.statement_line'][0]['status']='draft';s['rows']['core.fiscal_year'][0]['values']['closed']=False
    t.put('/api/collab/workspaces/'+wid,headers=H,json={'revision':0,'state':s}).raise_for_status()
    # Create the Sage batch through the actual server endpoint, not by forging a receipt.
    from tests.test_sage_intake_rc11 import request
    ep='/api/collab/workspaces/'+wid
    q=request(t,ep,raw=raw,period_id='p');q.raise_for_status();pv=q.json()['summary'];assert pv['eligible']
    q=request(t,ep,'commit',raw=raw,period_id='p',preview_id=pv['preview_id'],revision=str(pv['workspace_revision']),confirm_coverage='true',confirm_opening='true',provisional='true');q.raise_for_status()
    plan=read_plan(src,wid);assert len(plan['rows'])==12 and plan['source_revision']==2
    pg=os.getenv('DIAVIFIN_TEST_DATABASE_URL')
    if pg:
        r=apply_test(plan,pg,'RC4_RECIPE');assert r['mapped']==12
        e=create_engine(pg)
        with e.connect() as conn:
            assert conn.execute(text('SELECT amount FROM accounting.statement_line')).scalar_one()==Decimal('1000.1234')
            assert conn.execute(text('SELECT count(*) FROM pilot_bridge.source_map')).scalar_one()==12
            assert conn.execute(text('SELECT count(*) FROM accounting.balance_line')).scalar_one()==3
            assert conn.execute(text('SELECT sum(closing_debit) FROM accounting.balance_line')).scalar_one()==Decimal('1000.0000')
        e.dispose()
        print('PASS actual PostgreSQL bridge')
    else:print('SKIP PostgreSQL apply: no disposable server configured')
print('PASS RC11 normalized bridge: exact decimal, 8 tables, omitted scope, approval reset, references/duplicates/period/unit rejected, verified source.')
