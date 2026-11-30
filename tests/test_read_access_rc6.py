"""Synthetic read isolation and migration checks. SQLite or explicit disposable PG."""
import os,sys,json,tempfile,sqlite3
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
from fastapi.testclient import TestClient
from sqlalchemy import select,update,func,inspect
from sqlalchemy.engine import make_url
from backend.server import app
from backend import collaboration as c
from backend.deployment import settings
from backend.restore_copy import restore_copy
from tests.test_records import row
H={'X-DIAVIFIN-Request':'workspace'};B='/api/collab';PW='Synthetic-rc6-only-1!'

def main():
 with tempfile.TemporaryDirectory() as td:
    db=Path(td)/'source.sqlite3';pg=os.environ.get('DIAVIFIN_TEST_DATABASE_URL')
    if pg:
        u=make_url(pg);assert os.environ.get('DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST')=='1' and u.drivername=='postgresql+psycopg' and (u.database or '').startswith('diavifin_test_')
    os.environ['DIAVIFIN_DATABASE_URL']=pg or 'sqlite:///'+str(db)
    with c.engine().connect() as conn:assert conn.execute(select(func.count()).select_from(c.users)).scalar_one()==0
    admin,editor,outside=[c.create_account('rc6-'+name,'Synthetic '+name,PW,name=='admin') for name in ('admin','editor','outside')]
    def login(name):
        t=TestClient(app);t.post(B+'/login',headers=H,json={'login':'rc6-'+name,'password':PW}).raise_for_status();return t
    a,e,o=[login(name) for name in ('admin','editor','outside')]
    wid=a.post(B+'/admin/workspaces',headers=H,json={'label':'Synthetic RC6'}).json()['id'];url=B+'/workspaces/'+wid;adm=B+'/admin/workspaces/'+wid
    def member(uid,role):a.put(adm+'/members',headers=H,json={'user_id':uid,'role':role}).raise_for_status()
    member(editor,'editor')
    co=row('co',{'code':'PUBLIC-CO','legal_name':'Synthetic company','capital':'777777','tax_identifier':'SECRET-TAX','trade_name':{'nested':'SECRET-NESTED'},'main_activity':'x'*513})
    fy=row('fy',{'label':'2025','start_date':'2025-01-01','end_date':'2025-12-31'},'co')
    st=row('site',{'code':'PUBLIC-SITE','name':'Synthetic site','address':'SECRET-ADDRESS'},'co')
    state=c.empty_state();state['rows']={'core.company':[co],'core.fiscal_year':[fy],'core.establishment':[st]}
    state['imports']=[{'id':'import-secret','company':'co','year':'fy','lines':[]}]
    a.put(url,headers=H,json={'revision':0,'state':state}).raise_for_status()
    original=a.get(url).json();assert e.get(url).json()==dict(original,role='editor',user_id=editor)
    # Submit as editor and approve as independent administrator.
    for t,status in [(e,'submitted'),(a,'reviewed'),(a,'approved')]:
        cur=a.get(url).json();r=cur['state']['rows']['core.establishment'][0];r['status']=status
        t.patch(url+'/records',headers=H,json={'base_revision':cur['revision'],'changes':[{'form_code':'core.establishment','record':r,'expected_revision':cur['row_revisions']['site']}]}).raise_for_status()
    original=a.get(url).json();rev=original['revision'];policy_url=adm+'/members/'+editor+'/read-policy'
    def policy(forms=None,mode='filtered',approved_only=True,t=a,expected=200):
        q=t.put(policy_url,headers=H,json={'mode':mode,'forms':forms or {},'approved_only':approved_only});assert q.status_code==expected,(q.status_code,q.text);return q
    policy({'core.establishment':['name']},t=e,expected=403)
    policy({'core.company':['organization_id']},expected=422)
    policy({'reporting.report_snapshot':['label']},expected=422)
    policy({'documents.document':['title']},expected=422)
    policy({'custom.fake':['name']},expected=422)
    policy({'core.company':['does_not_exist']},expected=422)
    policy({'core.company':['legal_name']},mode='full',expected=422)
    policy({'core.establishment':['name'],'core.company':['code','trade_name','main_activity']})
    entry=e.get(B+'/workspaces').json()[0];assert entry['read_mode']=='filtered' and entry['role']=='viewer' and entry['revision'] is None
    filtered=url+'/filtered';r=e.get(filtered);r.raise_for_status();assert {x['code'] for x in r.json()['forms']}=={'core.establishment','core.company'}
    def rows(code,t=e,**params):return t.get(filtered+'/records',params={'form_code':code,**params})
    assert rows('core.establishment').json()['rows']==[{'name':'Synthetic site'}]
    assert rows('core.company').json()['rows']==[] # draft, default approved only
    assert rows('core.fiscal_year').status_code==404
    assert rows('core.establishment',t=o).status_code==404
    assert o.get(filtered).status_code==404
    for path in ['', '/records','/records/site/history','/history','/history/'+str(rev),'/review-summary?year_id=fy&period_id=p','/vault','/vault/fake/download','/vault/fake/history','/financial-reports/fake/dependency','/write-policy']:
        r=e.get(url+path);assert r.status_code==403,(path,r.status_code,r.text);assert 'SECRET' not in r.text
    body={'revision':rev,'selections':[{'snapshot_id':'s','mapping':{}}],'currency':'MAD','config':{'metrics':['SALES'],'custom':[]},'title':'Synthetic','notes':'','anchor_year':'fy'}
    for endpoint in ('/financial-calculation','/financial-reports'):
        r=e.post(url+endpoint,headers=H,json=body);assert r.status_code==403,(endpoint,r.status_code,r.text)
    assert e.put(url,headers=H,json={'revision':rev,'state':original['state']}).status_code==403
    assert e.patch(url+'/records',headers=H,json={'base_revision':rev,'changes':[{'form_code':'core.establishment','record':st,'expected_revision':1}]}).status_code==403
    assert e.post(url+'/vault',headers=H,content=b'x').status_code==403
    assert e.post(url+'/vault/fake/withdraw',headers=H,data={'reason':'Synthetic'}).status_code==403
    assert a.get(url).json()==original
    policy({'core.company':['code','trade_name','main_activity']},approved_only=False)
    rr=rows('core.company').json();assert rr['rows']==[{'code':'PUBLIC-CO','trade_name':None,'main_activity':None}],rr
    assert 'SECRET' not in json.dumps(rr) and 'capital' not in json.dumps(rr) and 'record_id' not in json.dumps(rr)
    assert rows('core.establishment').status_code==404 # same session, policy changed
    assert rows('core.company',offset=1,limit=1).json()['rows']==[]
    member(editor,'reviewer');assert e.get(url).status_code==403
    # Explicit full restores legacy access; strict default denies absent policies.
    policy(mode='full');assert e.get(url).status_code==200
    settings.require_read_policy=True
    assert a.get(url).status_code==403 and a.get(filtered).json()['forms']==[]
    a.put(adm+'/members/'+admin+'/read-policy',headers=H,json={'mode':'full'}).raise_for_status()
    assert a.get(url).status_code==200
    member(editor,'none');assert e.get(filtered).status_code==404
    member(editor,'editor');assert e.get(url).status_code==403 and e.get(filtered).json()['forms']==[]
    policy({'core.company':['code']},approved_only=False)
    assert rows('core.company').json()['rows']==[{'code':'PUBLIC-CO'}]
    if not pg:
        result=restore_copy(db,Path(td)/'candidate.sqlite3');assert result['read_policies_verified']==2
        # Malformed policy fails closed and cannot be restored.
        with c.engine().begin() as conn:conn.execute(update(c.read_policies).where(c.read_policies.c.user_id==editor).values(policy='{"mode":"full","forms":{"invalid":["x"]},"approved_only":true}'))
        assert e.get(url).status_code==503
        try:restore_copy(db,Path(td)/'invalid.sqlite3');raise AssertionError('Malformed policy restored')
        except ValueError:pass
        assert not (Path(td)/'invalid.sqlite3').exists()
        policy({'core.company':['code']},approved_only=False)
        # Reconstruct a RC5-shaped schema: the additive table alone is removed.
        c._engine.dispose();c._engine=None
        with sqlite3.connect(db) as old:old.execute('DROP TABLE pilot_read_policies')
        assert 'pilot_read_policies' in inspect(c.engine()).get_table_names()
        settings.require_read_policy=False
        assert a.get(url).json()==original
        assert e.get(url).status_code==200
    print('PASS RC6: filtered fields only, approved-only, forbidden derived/raw APIs, role/revocation/strict mode, nested/long values omitted, restoration and additive schema checks (SQLite).')
if __name__=='__main__':main()
