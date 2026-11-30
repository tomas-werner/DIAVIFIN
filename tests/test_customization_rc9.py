"""Synthetic RC9 API: metadata, non-destructive evolution and field validation."""
import copy,os,sys,tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
from fastapi.testclient import TestClient
from backend.server import app
from backend import collaboration as c
from tests.test_records import row

H={'X-DIAVIFIN-Request':'workspace'};PW='Synthetic-only-1!';BASE='/api/collab'
def field(key,typ='text',required=False):return dict(key=key,label='Test '+key,type=typ,required=required,readonly=False,mode='essential' if required else 'detail',settings={})
with tempfile.TemporaryDirectory() as td:
    os.environ['DIAVIFIN_DATABASE_URL']='sqlite:///'+str(Path(td)/'rc9.sqlite3')
    aid=c.create_account('rc9-admin','Synthetic admin',PW,True);eid=c.create_account('rc9-editor','Synthetic editor',PW);vid=c.create_account('rc9-viewer','Synthetic viewer',PW)
    def login(n):
        t=TestClient(app);t.post(BASE+'/login',headers=H,json={'login':n,'password':PW}).raise_for_status();return t
    a,e,v=[login('rc9-'+n) for n in ('admin','editor','viewer')]
    wid=a.post(BASE+'/admin/workspaces',headers=H,json={'label':'RC9 test'}).json()['id'];url=BASE+'/workspaces/'+wid
    for uid,role in ((eid,'editor'),(vid,'viewer')):a.put(BASE+'/admin/workspaces/'+wid+'/members',headers=H,json={'user_id':uid,'role':role}).raise_for_status()
    def cur():return a.get(url).json()
    def state():return copy.deepcopy(cur()['state'])
    def put(s,expected=200,client=a,revision=None):
        r=client.put(url,headers=H,json={'state':s,'revision':cur()['revision'] if revision is None else revision});assert r.status_code==expected,(r.status_code,r.text,expected);return r
    def bad(mutate,expected=422,client=a):
        old=cur();s=copy.deepcopy(old['state']);mutate(s);put(s,expected,client);assert cur()['revision']==old['revision']
    s=state();s['rows']={'core.company':[row('co',dict(code='TEST',legal_name='Synthetic',currency_code='MAD'))],'core.fiscal_year':[row('fy',dict(label='2026',start_date='2026-01-01',end_date='2026-12-31'),'co','')]}
    put(s);assert cur()['user_id']==aid and e.get(url).json()['user_id']==eid
    f={'code':'local.form_test','label':'Suivi test','family':'16','company':True,'fields':[field('x_reference',required=True),field('x_amount','amount')]}
    m={'code':'local_test','label':'Module test','families':['16'],'requires':[]}
    bad(lambda s:s['customForms'].append(f),403,e);bad(lambda s:s['customForms'].append(f),403,v)
    bad(lambda s:s['customForms'].append(dict(f,code='core.company')))
    bad(lambda s:s['customForms'].append(dict(f,fields=[field('__proto__')])))
    bad(lambda s:s['customForms'].append(dict(f,fields=[dict(field('x_label'),settings={'options':['a']})])))
    bad(lambda s:s['customForms'].append(dict(f,fields=[field('x_label'),field('x_label')])))
    bad(lambda s:s['customModules'].append(dict(m,families=['99'])))
    bad(lambda s:s['customModules'].append(dict(m,code='financial_analysis')))
    bad(lambda s:s['customFields'].update({'core.company':[field('legal_name')]}))
    bad(lambda s:s['customFields'].update({'core.company':[field('x_note',required=True)]}))
    bad(lambda s:s['customFields'].update({'core.company':[dict(field('x_note'),type=['amount'])]}))
    bad(lambda s:s['customFields'].update({'unknown.form':[field('x_note')]}))
    bad(lambda s:s['formulas'].append(dict(id='F',name='Unsafe',expr='eval(1)',vars={})))
    bad(lambda s:s['formulas'].append(dict(id='F',name='Bad',expr='a+2',vars={'a':'1'})))
    bad(lambda s:s['formulas'].append(dict(id='F',name='Bad',expr='a b',vars={'a':1,'b':2})))
    s=state();s['customForms'].append(f);s['customModules'].append(m);s['customFields']['core.company']=[field('x_note')];s['formulas'].append(dict(id='formula-1',name='Marge',expr='resultat / ca * 100',vars={'resultat':10,'ca':100}));put(s)
    # New custom data: optional zero is preserved and mandatory fields are not bypassed.
    code=f['code'];bad(lambda s:s['rows'].update({code:[row('custom',{'x_amount':'1.00'},'co','fy')]}),client=e)
    bad(lambda s:s['rows'].update({code:[row('custom',{'x_reference':'A','x_amount':'1.00001'},'co','fy')]}),client=e)
    bad(lambda s:s['rows'].update({code:[row('custom',{'x_reference':'A','x_amount':'0','x_hidden':'unknown'},'co','fy')]}),client=e)
    s=state();s['rows'][code]=[row('custom',{'x_reference':'A','x_amount':'0'},'co','fy')];put(s,client=e)
    bad(lambda s:s['customForms'].clear());bad(lambda s:s['customForms'][0]['fields'].clear());bad(lambda s:s['customForms'][0].update(family='01'));bad(lambda s:s['customFields']['core.company'].clear());bad(lambda s:s['formulas'][0].update(expr='1+2'))
    stale=cur();s=state();s['customForms'][0]['label']='Suivi renommé';s['customModules'][0].update(label='Module renommé',families=['16','01']);s['customFields'][code]=[field('x_comment','textarea')];put(s)
    put(stale['state'],409,revision=stale['revision']);assert state()['rows'][code][0]['values']['x_amount']=='0'
    # Old records remain present with unchanged ID; preferences never persist to server.
    s=state();s['prefs']={'theme':'dark','quickPages':['studio']};s['views']={'core.company':{'columns':['code']}};put(s);assert state()['prefs']=={} and state()['views']=={}
    # Restricted write policy remains authoritative over the new config controls.
    a.put(BASE+'/admin/workspaces/'+wid+'/members/'+aid+'/write-policy',headers=H,json={'restricted':True,'families':{},'special':[]}).raise_for_status()
    bad(lambda s:s['customForms'][0].update(label='Unauthorized'),403)
    print('PASS RC9: API roles, metadata shape, reserved codes, collisions, immutable definitions, optional extensions, formulas, typed custom values, stable IDs, stale revisions, preferences and restricted configuration rights.')
    c._engine.dispose();c._engine=None
