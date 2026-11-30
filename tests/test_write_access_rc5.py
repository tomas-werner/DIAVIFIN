"""Synthetic per-family action ACL; full and differential writes, reports, vault, strict defaults."""
import os,sys,tempfile,copy,json
from pathlib import Path
from urllib.parse import quote
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
from fastapi.testclient import TestClient
from backend.server import app
from backend import collaboration as c
from backend.deployment import settings
from backend.archive_key import init_key
from backend.restore_copy import restore_copy
from tests.test_records import row
from sqlalchemy import select
H={'X-DIAVIFIN-Request':'workspace'};BASE='/api/collab';PW='Synthetic-only-1!'
with tempfile.TemporaryDirectory() as td:
    root=Path(td);src=root/'access.sqlite3';os.environ['DIAVIFIN_DATABASE_URL']='sqlite:///'+str(src);os.environ['DIAVIFIN_ARCHIVE_KEY_FILE']=str(root/'archive.key');init_key()
    admin=c.create_account('acl-admin','Synthetic admin',PW,True);editor=c.create_account('acl-editor','Synthetic editor',PW);reviewer=c.create_account('acl-reviewer','Synthetic reviewer',PW);reader=c.create_account('acl-reader','Synthetic reader',PW)
    def login(name):
        t=TestClient(app);t.post(BASE+'/login',headers=H,json={'login':name,'password':PW}).raise_for_status();return t
    a,e,r,v=[login('acl-'+x) for x in ('admin','editor','reviewer','reader')]
    wid=a.post(BASE+'/admin/workspaces',headers=H,json={'label':'Synthetic ACL'}).json()['id'];url=BASE+'/workspaces/'+wid;adm=BASE+'/admin/workspaces/'+wid
    def member(uid,role):a.put(adm+'/members',headers=H,json={'user_id':uid,'role':role}).raise_for_status()
    for u,role in ((editor,'editor'),(reviewer,'reviewer'),(reader,'viewer')):member(u,role)
    def policy(uid,families,special=None,t=a,expected=200,restricted=True):
        q=t.put(adm+'/members/'+uid+'/write-policy',headers=H,json=dict(restricted=restricted,families=families,special=special or []));assert q.status_code==expected,(q.status_code,q.text,expected);return q
    def latest():return a.get(url).json()
    def save(t,state,expected=200):
        q=t.put(url,headers=H,json=dict(revision=latest()['revision'],state=state));assert q.status_code==expected,(q.status_code,q.text,expected);return q
    def patch(t,rows,expected=200):
        cur=latest();changes=[dict(form_code=code,record=x,expected_revision=cur['row_revisions'].get(x['id'])) for code,x in rows]
        q=t.patch(url+'/records',headers=H,json=dict(base_revision=cur['revision'],changes=changes));assert q.status_code==expected,(q.status_code,q.text,expected);return q
    def get(code,id):return next(x for x in latest()['state']['rows'][code] if x['id']==id)
    def rr(id,values,year='fy'):return row(id,values,'co',year)
    s=c.empty_state();s['rows']={'core.company':[row('co',dict(code='CO',legal_name='Synthetic',currency_code='MAD'))],'core.fiscal_year':[rr('fy',dict(label='2025',start_date='2025-01-01',end_date='2025-12-31'),'')],'core.period':[rr('p',dict(fiscal_year_id='fy',period_type='year',label='2025',start_date='2025-01-01',end_date='2025-12-31'))],'accounting.statement_snapshot':[rr('s',dict(period_id='p',label='Situation',revision=1))],'accounting.statement_line':[rr('sales',dict(snapshot_id='s',statement_type='income_statement',line_code='DF_SALES',line_label='SALES',side='income',unit='MAD',amount='1000'))]}
    save(a,s)
    assert v.get(BASE+'/admin/write-policies').status_code==403
    policy(editor,{'16':['create']},t=e,expected=403)
    policy(editor,{'99':['create']},expected=422);policy(editor,{'16':['invented']},expected=422)
    policy(editor,{'16':['create','submit','delete','restore']})
    policy(reviewer,{'16':['review']})
    policy(reader,{'16':['create','edit']})
    task=rr('task',{'label':'Test task'}); forbidden=rr('badsite',dict(code='S',name='Forbidden site'),'')
    patch(e,[('workflow.task',task),('core.establishment',forbidden)],403);assert 'workflow.task' not in latest()['state']['rows']
    patch(e,[('workflow.task',task)])
    s=latest()['state'];s['rows']['core.establishment']=[forbidden];save(e,s,403)
    patch(v,[('workflow.task',rr('reader-task',{'label':'Reader'}))],403)
    # Data are still readable: never claim field/family confidentiality.
    assert e.get(url).json()['state']['rows']['accounting.statement_line'][0]['values']['amount']=='1000'
    t=get('workflow.task','task');t['values']['label']='Unauthorized edit';patch(e,[('workflow.task',t)],403)
    t['status']='submitted';patch(e,[('workflow.task',t)],403) # no smuggled value edit
    t=get('workflow.task','task');t['deleted']=True;patch(e,[('workflow.task',t)])
    t=get('workflow.task','task');t['deleted']=False;patch(e,[('workflow.task',t)])
    t=get('workflow.task','task');t['status']='submitted';patch(e,[('workflow.task',t)])
    t=get('workflow.task','task');t['status']='reviewed';patch(r,[('workflow.task',t)])
    t=get('workflow.task','task');t['status']='approved';patch(r,[('workflow.task',t)],403)
    policy(reviewer,{'16':['approve']});patch(r,[('workflow.task',t)])
    # Role changes cannot silently discard a restriction.
    member(editor,'reviewer');assert e.get(url+'/write-policy').json()['policy']['families']['16']==['create','delete','restore','submit']
    state=latest()['state'];state['imports']=[dict(id='import-test',company='co',year='fy',lines=[])];save(e,state,403)
    state=latest()['state'];state['formulas']=[dict(id='test-formula')];save(e,state,403)
    # Generated report takes same create permission, not merely a separate API role.
    body=dict(revision=latest()['revision'],selections=[dict(snapshot_id='s',mapping={})],currency='MAD',config=dict(metrics=['SALES'],custom=[]),title='ACL synthetic',notes='',anchor_year='fy')
    assert e.post(url+'/financial-reports',headers=H,json=body).status_code==403
    # Vault deposit and withdraw use special rights, independent of review role.
    data=b'%PDF-1.7\nSynthetic fixture\n%%EOF';headers={**H,'Content-Type':'application/octet-stream','X-DIAVIFIN-Metadata':quote(json.dumps({'name':'test.pdf','category':'other','scope':'team'}))}
    assert e.post(url+'/vault',headers=headers,content=data).status_code==403
    policy(editor,{'16':['create']},['vault_deposit']);res=e.post(url+'/vault',headers=headers,content=data);assert res.status_code==201,res.text;did=res.json()['id']
    assert e.post(url+'/vault/'+did+'/withdraw',headers=H,data={'reason':'Synthetic withdrawal'}).status_code==403
    assert v.get(url+'/vault/'+did+'/download').content==data
    policy(editor,{},['vault_withdraw']);assert e.post(url+'/vault/'+did+'/withdraw',headers=H,data={'reason':'Synthetic withdrawal'}).status_code==200
    # A custom form cannot inherit rights by declaring a standard family.
    policy(editor,{'16':['create']},['configuration'])
    state=latest()['state'];state['customForms']=[{'code':'custom.acl_fixture','family':'16','company':True,'label':'Synthetic form','fields':[dict(key='x_label',label='Libellé',type='text',required=False,readonly=False,mode='detail',settings={})]}]
    save(e,state)
    custom=rr('custom-row',{'x_label':'Test custom'})
    patch(e,[('custom.acl_fixture',custom)],403)
    policy(editor,{'custom':['create']});patch(e,[('custom.acl_fixture',custom)])
    # In mandatory mode, no policy means no writes, even for an administrator.
    settings.require_write_policy=True
    patch(a,[('workflow.task',rr('admin-task',{'label':'Admin'}))],403)
    policy(admin,{'16':['create']});patch(a,[('workflow.task',rr('admin-task',{'label':'Admin'}))])
    policy(admin,{},restricted=False);patch(a,[('workflow.task',rr('second-admin-task',{'label':'Admin'}))],403)
    # Revocation deletes ACL; re-affecting in mandatory mode remains fail closed.
    member(editor,'none');assert e.get(url).status_code==404
    member(editor,'editor');assert e.get(url+'/write-policy').json()['policy']=={'families':{},'special':[]}
    patch(e,[('workflow.task',rr('revoked-task',{'label':'Test'}))],403)
    result=restore_copy(src,root/'candidate.sqlite3');assert result['write_policies_verified']==2
    with c.engine().connect() as conn:assert 'write_policy_set' in set(conn.execute(select(c.actions.c.action)).scalars())
    print('PASS RC5 ACL: whole snapshot, atomic batch, value edits on submission, review separation, role changes, generated reports, imports/configuration, vault, strict defaults, revoked membership, restore and audit.')
