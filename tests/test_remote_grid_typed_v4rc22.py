"""Synthetic draft entry and isolated ten-digit party creation. No official posting."""
import os, sys, tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from fastapi.testclient import TestClient
from backend import collaboration as c
from backend.server import app
from tests.test_records import row
H={'X-DIAVIFIN-Request':'workspace'}; BASE='/api/collab'; PW='Synthetic-typed-1!'

def main():
    with tempfile.TemporaryDirectory() as tmp:
        os.environ['DIAVIFIN_DATABASE_URL']='sqlite:///'+str(Path(tmp)/'typed.sqlite3')
        ids={x:c.create_account('typed-'+x,'Synthetic '+x,PW,x=='admin') for x in ('admin','editor','viewer','outside')}
        def login(x):
            t=TestClient(app);t.post(BASE+'/login',headers=H,json={'login':'typed-'+x,'password':PW}).raise_for_status();return t
        a,e,v,o=map(login,('admin','editor','viewer','outside'))
        wid=a.post(BASE+'/admin/workspaces',headers=H,json={'label':'Synthetic typed'}).json()['id'];url=BASE+'/workspaces/'+wid;adm=BASE+'/admin/workspaces/'+wid
        for k in ('editor','viewer'):a.put(adm+'/members',headers=H,json={'user_id':ids[k],'role':k}).raise_for_status()
        st=c.empty_state();st['rows']={'core.company':[row('co',{'code':'SYN','legal_name':'Synthetic','currency_code':'MAD'})],
            'core.establishment':[row('e'+str(i).zfill(2),{'code':str(i).zfill(3),'name':'Site '+str(i),'active':True},'co') for i in range(35)],
            'core.cost_center':[row('root',{'code':'ROOT','name':'Root','source_type':'manual'},'co'),row('child',{'code':'CH','name':'Child','parent_id':'root','source_type':'manual'},'co'),row('free',{'code':'FREE','name':'Free','source_type':'manual'},'co')],
            'core.project':[row('p',{'code':'P01','name':'Project','source_type':'manual'},'co'),row('used',{'code':'P02','name':'Used','source_type':'manual'},'co'),row('legacy',{'code':'P03','name':'Legacy'},'co')],
            'operations.warehouse':[row('w',{'code':'W','name':'Warehouse','location':'Site','source_type':'manual'},'co')],
            'operations.party':[row('t1',{'code':'T01','legal_name':'Party','is_customer':True,'is_supplier':False},'co')],
            'operations.item':[row('i1',{'code':'I01','name':'Item','item_type':'goods','unit':'unit'},'co')],
            'accounting.account':[row('acc',{'code':'1000','name':'Account'},'co')]}
        st['rows']['core.establishment'][-1]['values']['active']=False
        # A current (even archived) reference must block structural edits.
        st['rows']['operations.warehouse'][0]['values']['custom_note']={'historical':['used']}
        r=a.put(url,headers=H,json={'revision':0,'state':st});assert r.status_code==200,r.text
        st['rows']['core.establishment'][-2]['deleted']='2026-02-01'
        st['rows']['core.establishment'][-3]['status']='submitted'
        r=a.put(url,headers=H,json={'revision':1,'state':st});assert r.status_code==200,r.text
        sf={f['code']:f for f in e.get(url+'/remote-grid/schema').json()['forms']}
        assert len(sf)==115 and sum(f['can_create'] for f in sf.values())==6
        assert sum(f['can_edit'] for f in sf.values())==6
        assert next(x for x in sf['core.project']['fields'] if x['key']=='budget')['editable']
        assert next(x for x in sf['core.project']['fields'] if x['key']=='cost_center_id')['reference_target']=='core.cost_center'
        assert next(x for x in sf['operations.party']['fields'] if x['key']=='is_customer')['create_required']
        def lookup(code='core.project',field='establishment_id',rev=1,client=e,expected=200,**kw):
            r=client.post(url+'/remote-grid/references',headers=H,json={'form_code':code,'field':field,'expected_workspace_revision':rev+1,**kw});assert r.status_code==expected,(r.status_code,r.text);return r.json()
        result=lookup();assert result['total']==32 and len(result['items'])==30 and result['items'][0]['code']=='000' and 'state' not in result
        result=lookup(offset=30);assert [r['id'] for r in result['items']]==['e30','e31']
        assert lookup(q='site 31')['items'][0]['id']=='e31';assert lookup(q='e34')['total']==0
        lookup(client=v,expected=403);lookup(client=o,expected=404);lookup(rev=0,expected=409);lookup(field='budget',expected=422)
        def edit(rid,values,rev=1):return {'record_id':rid,'expected_revision':rev,'values':values}
        def new(values):return edit(None,values,None)
        def call(code,changes,expected=200,rev=1,client=e):
            r=client.post(url+'/remote-grid/batch',headers=H,json={'form_code':code,'expected_workspace_revision':rev+1,'changes':changes});assert r.status_code==expected,(r.status_code,r.text);return r.json()
        before=a.get(url).json()
        for field,value in [('budget','-1'),('budget','1e3'),('budget','1.12345'),('budget','900719925474.0992'),('budget',10.2),('start_date','2026-02-30'),('end_date','01/12/2026'),('establishment_id','acc'),('establishment_id','e34'),('establishment_id','e33'),('establishment_id','e32'),('cost_center_id','missing')]:
            call('core.project',[edit('p',{field:value})],422);assert a.get(url).json()==before
        call('core.project',[edit('p',{'start_date':'2026-12-01','end_date':'2026-01-01'})],422)
        call('core.project',[edit('used',{'budget':'0'})],422)
        call('core.project',[edit('legacy',{'budget':'0'})],422)
        call('core.project',[edit('p',{'budget':'1.00'}),edit('used',{'budget':'2.00'})],422)
        call('core.cost_center',[edit('free',{'parent_id':'free'})],422)
        call('core.cost_center',[edit('root',{'parent_id':'child'})],422)
        call('core.cost_center',[edit('root',{'parent_id':'free'}),edit('child',{'parent_id':None})],422)
        call('operations.party',[new({'code':'T02','legal_name':'Party'})],422)
        call('operations.party',[new({'code':'T02','legal_name':'Party','is_customer':'false','is_supplier':'false'})],422)
        call('operations.party',[new({'code':'T02','legal_name':'Party','is_customer':True,'is_supplier':'false'})],422)
        call('operations.party',[edit('t1',{'is_customer':'false'})],422)
        call('operations.item',[new({'code':'i01','name':'Duplicate','item_type':'goods'})],422)
        call('operations.item',[new({'code':'I02','name':'Item','item_type':'bad'})],422)
        call('operations.item',[edit('i1',{'unit':'kg'})],422)
        assert a.get(url).json()==before
        ok=call('core.project',[edit('p',{'budget':'900719925474,0991','start_date':'2026-01-01','end_date':'2026-12-31','cost_center_id':'child','establishment_id':'e00'})]);assert ok['revision']==3
        live=a.get(url).json();p=live['state']['rows']['core.project'][0];assert p['values']['budget']=='900719925474.0991' and p['values']['cost_center_id']=='child' and p['status']=='draft'
        q=e.post(url+'/records/query',headers=H,json={'form_code':'core.project','details':True,'expected_workspace_revision':3}).json();assert next(x for x in q['records'] if x['record']['id']=='p')['exact_values']['budget']=='900719925474.0991'
        call('core.cost_center',[edit('child',{'parent_id':None})],422,rev=2) # project now references child
        call('core.project',[edit('p',{'end_date':'2025-12-31'},3)],422,rev=2)
        call('core.project',[edit('p',{'budget':'0','establishment_id':None},3)],rev=2)
        assert a.get(url).json()['state']['rows']['core.project'][0]['values']['budget']=='0'
        call('core.cost_center',[edit('free',{'parent_id':'root'})],rev=3)
        call('operations.warehouse',[edit('w',{'establishment_id':'e00'})],rev=4)
        call('operations.party',[new({'code':'T02','legal_name':'Supplier','is_customer':'false','is_supplier':'true'})],rev=5)
        call('operations.item',[new({'code':'I02','name':'Service','item_type':'service'})],rev=6)
        live=a.get(url).json()['state']['rows'];assert live['operations.party'][-1]['values']['is_customer'] is False and live['operations.party'][-1]['values']['is_supplier'] is True
        assert live['operations.item'][-1]['values']['unit']=='unit' and live['operations.item'][-1]['status']=='draft'
        a.put(adm+'/members/'+ids['editor']+'/write-policy',headers=H,json={'restricted':True,'families':{},'special':[]}).raise_for_status()
        lookup(rev=7,expected=403)
        call('core.project',[edit('p',{'budget':'1'},3)],403,rev=7)
        from backend.migrate_records import verify_all
        assert verify_all()['workspaces']==1
        c._engine.dispose();c._engine=None
        print('PASS typed remote grid: six reference forms, paged lookup, exact decimal, date and link checks, archived/inactive/foreign-type rejection, cycles, referenced-row locks, atomic rollback, explicit roles, enum, permissions')


def check_collective_grid(postgres=False):
    """Exercise the same workspace checks on isolated SQLite or PostgreSQL."""
    from copy import deepcopy
    from unittest.mock import patch
    from sqlalchemy import update
    from backend import account_code_policy as policy
    from tests.recipe_storage_v51 import isolated_pilot

    with isolated_pilot('v51-forms', postgres) as engine:
        clients = {}
        ids = {}
        for role in ('admin', 'editor', 'viewer', 'outside'):
            login = 'collective-' + role
            ids[role] = c.create_account(login, 'Synthetic '+role, PW, role=='admin')
            clients[role] = TestClient(app)
            clients[role].post(BASE+'/login', headers=H, json=dict(login=login,password=PW)).raise_for_status()
        admin, editor, viewer, outside = clients.values()
        wid = admin.post(BASE+'/admin/workspaces', headers=H, json={'label':'Collective test'}).json()['id']
        url = BASE+'/workspaces/'+wid
        adm = BASE+'/admin/workspaces/'+wid
        for role in ('editor','viewer'):
            admin.put(adm+'/members',headers=H,json=dict(user_id=ids[role],role=role)).raise_for_status()

        def post(client, route, data, expected=200):
            r = client.post(url+route,headers=H,json=data)
            assert r.status_code == expected, (route,expected,r.status_code,r.text[:250])
            return r.json()

        def snapshot():
            return admin.get(url).raise_for_status().json()

        def account(rid, code, active=True, **extra):
            return row(rid,dict(code=code,name='Test '+rid,account_class=code[0],active=active,**extra),'co')

        state = c.empty_state()
        state['rows'] = {
            'core.company':[row('co',dict(code='TC',legal_name='Synthetic',currency_code='MAD',
                                          country_code='MA',accounting_standard='CGNC'))],
            'core.fiscal_year':[row('fy',dict(label='2026',start_date='2026-01-01',end_date='2026-12-31'),'co')],
            'accounting.account':[account('group','34'),account('customer','3421000001',parent_id='group'),
                account('supplier','4411000001',auxiliary_type='supplier'),account('advance','4421000002'),
                account('bank','5141000000'),account('inactive','4411000002',False),
                account('conflict','4411000003',auxiliary_type='customer'),account('retired','4411000004'),
                account('waiting','4411000005')]}
        admin.put(url,headers=H,json=dict(revision=0,state=state)).raise_for_status()
        state['rows']['accounting.account'][-2]['deleted']='2026-01-01'
        state['rows']['accounting.account'][-1]['status']='submitted'
        admin.put(url,headers=H,json=dict(revision=1,state=state)).raise_for_status()
        form='operations.party'
        route='/remote-grid/batch'
        def field(who):
            f=next(f for f in who.get(url+'/form-center').json()['forms'] if f['code']==form)
            return next(x for x in f['fields'] if x['key']=='account_id')
        assert not field(editor)['pilot_create']
        new=dict(code='0000000123',legal_name='Synthetic client',is_customer='true',is_supplier='false',account_id='customer')
        def batch(*values,rev=3):
            return dict(form_code=form,expected_workspace_revision=rev,changes=[dict(values=v) for v in values])
        post(editor,route,batch(new,rev=2),422)
        rule=dict(revision=2,general_length=10,party_length=10,source_reference='Synthetic plan')
        preview=post(admin,'/account-code-policy/preview',rule)
        post(admin,'/account-code-policy/activate',dict(rule,preview_digest=preview['digest'],confirm=True))
        assert field(editor)['pilot_create_required'] and not field(editor)['pilot_edit']
        assert not field(viewer)['pilot_create']
        original=snapshot()
        lookup='/remote-grid/references'
        request=dict(form_code=form,field='account_id',expected_workspace_revision=3)
        available=post(editor,lookup,request)
        assert [(x['id'],x['party_role']) for x in available['items']]==[
            ('customer','customer'),('supplier','supplier'),('advance','customer')]
        assert post(editor,lookup,dict(request,q='4411'))['items'][0]['id']=='supplier'
        assert post(editor,lookup,dict(request,offset=1,limit=1))['items']==available['items'][1:2]
        assert not policy.collective_role(dict(account('bad','3421000000'),company='other'),'co')
        assert not policy.collective_role(dict(account('bad','3421000000'),year='fy'),'co')
        for who,status in ((viewer,403),(outside,404)):
            post(who,lookup,request,status)
            post(who,route,batch(new),status)
        post(editor,lookup,dict(request,expected_workspace_revision=2),409)
        post(editor,route,dict(batch(new),actor_id=ids['admin']),422)
        for bad in (None,'','group','bank','supplier','inactive','conflict','retired','waiting','co','unknown'):
            post(editor,route,batch(dict(new,account_id=bad)),422)
        post(editor,route,batch({k:v for k,v in new.items() if k!='account_id'}),422)
        for bad in ('123',1234567890,'01234567890','０００００００１２３','000000012 '):
            post(editor,route,batch(dict(new,code=bad)),422)
        post(editor,route,batch(new,dict(new,code='0000000124',account_id='bank')),422)
        post(editor,route,batch(new,new),422)
        assert original==snapshot()
        # Simulate expiry after the workspace lock. A refusal must roll back
        # the transaction, including the test-only expiry, and all domain data.
        lock=c.lock_accounts
        def expired(conn,*uids):
            lock(conn,*uids)
            conn.execute(update(c.sessions).where(c.sessions.c.user_id.in_(uids)).values(expires=1))
        source=dict(revision=3,kind='sage_parties',year_id='fy',source_reference='Synthetic plan',
                    csv_text='code;legal_name;is_customer;is_supplier;ice;account_code\n0000000123;Synthetic client;1;0;;3421000001\n')
        candidate=post(editor,'/import-center/preview',source)
        assert candidate['eligible']
        commit=dict(source,confirm_source=True,preview_sha256=candidate['preview_sha256'])
        with patch.object(c,'lock_accounts',expired):
            post(editor,lookup,request,401)
            post(editor,route,batch(new),401)
            post(editor,'/import-center/preview',source,401)
            post(editor,'/import-center/commit',commit,401)
            post(admin,'/accounting-ledger/references',dict(revision=3,kind='journal',code='OD',name='Synthetic'),401)
        assert original==snapshot()
        restrict=adm+'/members/'+ids['editor']+'/write-policy'
        def rights(actions):
            admin.put(restrict,headers=H,json=dict(restricted=True,families={'04':actions},special=[])).raise_for_status()
        rights(['edit'])
        post(editor,lookup,request,403)
        post(editor,route,batch(new),403)
        rights(['create'])
        post(editor,'/import-center/commit',commit,403)
        supplier=dict(new,code='0000000124',legal_name='Synthetic supplier',is_customer='false',
                      is_supplier='true',account_id='supplier')
        result=post(editor,route,batch(new,supplier))
        assert len(result['created'])==2 and result['revision']==4
        post(editor,route,batch(new),409)
        post(editor,lookup,request,409)
        rid=result['created'][0]
        rights(['create','edit'])
        change=dict(record_id=rid,expected_revision=4,values=dict(account_id='advance'))
        post(editor,route,dict(form_code=form,expected_workspace_revision=4,changes=[change]),422)
        saved=snapshot()
        for key,val in [('account_id','advance'),('is_customer',False)]:
            st=deepcopy(saved['state'])
            st['rows'][form][0]['values'][key]=val
            assert editor.put(url,headers=H,json=dict(revision=4,state=st)).status_code in (409,422)
        assert snapshot()==saved
        c.engine().dispose()
        c._engine=None
        page=post(viewer,'/records/query',dict(form_code=form,details=True,expected_workspace_revision=4))
        assert {x['record']['values']['code']:x['collective_code'] for x in page['records']}=={
            '0000000123':'3421000001','0000000124':'4411000001'}
        for created in result['created']:
            hist=viewer.get(url+'/records/'+created+'/history').raise_for_status().json()
            assert len(hist)==1 and hist[0]['actor']=='Synthetic editor' and hist[0]['revision']==4
        print('PASS',engine,'primary collectives, ten digits, roles, immutable link, atomic batch, policy and session expiry, restart and authors')

if __name__=='__main__':
    if '--postgres' not in sys.argv:
        main()
    check_collective_grid('--postgres' in sys.argv)

