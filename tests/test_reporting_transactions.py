"""RC3 adaptation of V0.9 recipe: legacy manifest guards retained; new captures server-only."""
import copy,os,sys,tempfile,json
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
from fastapi.testclient import TestClient
from backend import collaboration as c
from backend.server import app
from tests.test_records import row
H={'X-DIAVIFIN-Request':'workspace'}
T='reporting.dashboard_template';R='reporting.report_snapshot';SCHEMA='diavifin.report.v1'
with tempfile.TemporaryDirectory() as td:
    os.environ['DIAVIFIN_DATABASE_URL']='sqlite:///'+str(Path(td)/'reports.sqlite3')
    c.create_account('rp-admin','Admin','Synthetic-test-1!',True)
    eid=c.create_account('rp-editor','Editor','Synthetic-test-2!')
    vid=c.create_account('rp-viewer','Viewer','Synthetic-test-3!')
    admin=TestClient(app);editor=TestClient(app);viewer=TestClient(app)
    for t,login,pw in [(admin,'rp-admin','Synthetic-test-1!'),(editor,'rp-editor','Synthetic-test-2!'),(viewer,'rp-viewer','Synthetic-test-3!')]:t.post('/api/collab/login',headers=H,json={'login':login,'password':pw}).raise_for_status()
    wid=admin.post('/api/collab/admin/workspaces',headers=H,json={'label':'Synthetic reporting'}).json()['id'];url='/api/collab/workspaces/'+wid
    for u,role in [(eid,'editor'),(vid,'viewer')]:admin.put('/api/collab/admin/workspaces/'+wid+'/members',headers=H,json={'user_id':u,'role':role}).raise_for_status()
    def rr(id,v,y='fy'):return row(id,v,'co',y)
    line=rr('l',dict(snapshot_id='s',statement_type='income_statement',line_code='DF_SALES',line_label='Ventes',side='income',unit='MAD',amount='100'))
    s=c.empty_state();s['rows']={'core.company':[row('co',dict(code='C',legal_name='Synthetic',currency_code='MAD'))],'core.fiscal_year':[rr('fy',dict(label='2025',start_date='2025-01-01',end_date='2025-12-31'),'')],'core.period':[rr('p',dict(fiscal_year_id='fy',period_type='year',label='2025',start_date='2025-01-01',end_date='2025-12-31'))],'accounting.statement_snapshot':[rr('s',dict(period_id='p',label='Situation',revision=1))],'accounting.statement_line':[line]}
    r=editor.put(url,headers=H,json={'revision':0,'state':s});assert r.status_code==200,r.text
    def patch(t,code,record,expected):
        latest=admin.get(url).json();r=t.patch(url+'/records',headers=H,json={'base_revision':latest['revision'],'changes':[{'form_code':code,'record':record,'expected_revision':latest['row_revisions'].get(record['id'])}]});assert r.status_code==expected,(r.status_code,r.text,expected);return r
    cfg=dict(metrics=['SALES'],custom=[]);template=rr('tpl',dict(code='DASH_TEST',label='Model',revision=1,config=json.dumps(cfg)),'')
    patch(editor,T,template,403);patch(admin,T,template,200)
    duplicate=copy.deepcopy(template);duplicate['id']='tpl2';patch(admin,T,duplicate,422)
    changed=copy.deepcopy(template);changed['values']['label']='Rewrite';patch(admin,T,changed,422)
    def report(rid,revision=1,version=1,amount='100'):
        period=dict(snapshot_id='s',snapshot_version=1,period_id='p',year_id='fy',year_label='2025',start='2025-01-01',end='2025-12-31',snapshot_revision='1',snapshot_status='draft',currency='MAD',full=True,snapshot_label='Situation')
        fid=rid+'::s::SALES';fact=dict(id=fid,snapshot_id='s',key='SALES',state='ok',value=float(amount),label='Ventes',unit='MAD',reason='',formula='Rubrique source DF_SALES',kind='standard')
        trace=dict(fact_id=fid,id='l',snapshot='s',period='p',type='income_statement',code='DF_SALES',label='Ventes',amount=amount,unit='MAD',status='draft',version=version)
        p=dict(schema=SCHEMA,capture_id=rid,company_id='co',title='Comité',notes='',config=cfg,periods=[period],facts=[fact],lineage=[trace],engine='0.6.1',report_engine='0.9.1')
        m=dict(schema=SCHEMA,engine=p['engine'],report_engine=p['report_engine'],periods=[{k:period[k] for k in ('snapshot_id','snapshot_version','period_id')}],sources=[dict(snapshot_id='s',mapping={},rows=[dict(id='l',version=version,status='draft',values={k:(amount if k=='amount' else line['values'].get(k)) for k in ('statement_type','line_code','line_label','side','unit','amount','source_document_id','source_type')})])]);p['manifest']=m
        return rr(rid,dict(period_id='p',report_code='DF_REPORT',revision=revision,label=p['title'],input_manifest=json.dumps(m),frozen_payload=json.dumps(p)))
    # Exercise original manifest guard directly: a valid historical capture may be
    # read, but its creation through a raw client PATCH is forbidden in RC3.
    from backend.reporting_controls import validate_capture
    from fastapi import HTTPException
    def legacy_validate(r,valid):
        records=c.record_map(admin.get(url).json()['state'])
        try:validate_capture(r,records)
        except HTTPException as exc:assert not valid and exc.status_code==422
        else:assert valid
    legacy_validate(report('bad',version=0),False)
    legacy_validate(report('legacy'),True)
    patch(viewer,R,report('legacy'),403);patch(editor,R,report('legacy'),422)
    def capture_server():
        revision=admin.get(url).json()['revision'];body=dict(revision=revision,selections=[dict(snapshot_id='s')],currency='MAD',config=cfg,title='Comité',notes='Analyse partielle : contrôles non évalués.',anchor_year='fy')
        response=editor.post(url+'/financial-reports',headers=H,json=body);assert response.status_code==200,response.text
        rid=response.json()['report_id'];return next(r for r in response.json()['state']['rows'][R] if r['id']==rid)
    r=capture_server();assert json.loads(r['values']['frozen_payload'])['facts'][0]['value']==100
    altered=copy.deepcopy(r);altered['values']['frozen_payload']='{}';patch(editor,R,altered,422)
    altered=copy.deepcopy(r);altered['deleted']='2026-01-01';patch(editor,R,altered,422)
    line['values']['amount']='200';line['version']=2;patch(editor,'accounting.statement_line',line,200)
    legacy_validate(report('stale',revision=2),False)
    new=capture_server();assert new['values']['revision']==2 and json.loads(new['values']['frozen_payload'])['facts'][0]['value']==200
    extra=rr('unselected',dict(snapshot_id='s',statement_type='income_statement',line_code='OTHER',line_label='Autre',side='',unit='MAD',amount='0'));patch(editor,'accounting.statement_line',extra,200)
    legacy_validate(report('incomplete',revision=3,version=2,amount='200'),False)
    latest=admin.get(url).json()['state']['rows'][R];assert json.loads(latest[0]['values']['frozen_payload'])['facts'][0]['value']==100
    r['status']='submitted';patch(editor,R,r,409)
    current=capture_server();current['status']='submitted';patch(editor,R,current,200);current['status']='reviewed';patch(editor,R,current,403);patch(admin,R,current,200);current['status']='approved';patch(admin,R,current,422)
    print('PASS RC3 reporting: reviewer-only templates, duplicate revision, frozen content, raw client capture rejected, legacy manifest stale/incomplete guard, server captures and independent workflow.')
