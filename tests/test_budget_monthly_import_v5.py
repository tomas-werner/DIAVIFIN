"""Synthetic exact monthly budget import on actual pilot HTTP transactions."""
import copy, os, sys, tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from fastapi.testclient import TestClient
from backend import collaboration as c
from backend.server import app
from tests.test_records import H,row


def main():
    with tempfile.TemporaryDirectory() as td:
        os.environ['DIAVIFIN_DATABASE_URL']='sqlite:///'+str(Path(td)/'monthly.sqlite3')
        pw='Synthetic-monthly-1!';clients={}
        for role in ('admin','editor','viewer','outside'):
            uid=c.create_account('monthly-'+role,role,pw,role=='admin');client=TestClient(app)
            client.post('/api/collab/login',headers=H,json={'login':'monthly-'+role,'password':pw}).raise_for_status()
            clients[role]=(uid,client)
        a,e,v,o=[clients[r][1] for r in ('admin','editor','viewer','outside')]
        wid=a.post('/api/collab/admin/workspaces',headers=H,json={'label':'Synthetic monthly import'}).json()['id']
        adm='/api/collab/admin/workspaces/'+wid;url='/api/collab/workspaces/'+wid
        for role in ('editor','viewer'):
            a.put(adm+'/members',headers=H,json={'user_id':clients[role][0],'role':role}).raise_for_status()
        def rr(id,values,year=''):return row(id,values,'co',year)
        state=c.empty_state();state['rows']={
            'core.company':[row('co',dict(code='SYN',legal_name='Synthetic',currency_code='MAD'))],
            'core.fiscal_year':[rr('fy',dict(label='2027',start_date='2027-01-01',end_date='2027-12-31'))],
            'core.period':[rr('jan',dict(fiscal_year_id='fy',period_type='month',label='Jan',start_date='2027-01-01',end_date='2027-01-31'),'fy'),
                           rr('feb',dict(fiscal_year_id='fy',period_type='month',label='Feb',start_date='2027-02-01',end_date='2027-02-28'),'fy'),
                           rr('quarter',dict(fiscal_year_id='fy',period_type='quarter',label='Synthetic aggregate',start_date='2027-01-01',end_date='2027-02-28'),'fy')],
            'core.project':[rr('project',dict(code='P1',name='Synthetic project',start_date='2027-01-01',end_date='2027-12-31',status='planned'))],
            'core.cost_center':[rr('center',dict(code='C01',name='Synthetic center',active=True)),rr('inactive',dict(code='C02',name='Inactive',active=False))],
            'accounting.account':[rr('cost',dict(code='6121000000',name='Synthetic cost',account_class='6',active=True)),rr('sale',dict(code='7121000000',name='Synthetic sales',account_class='7',active=True))],
            'planning.scenario':[rr('sc',dict(code='B',label='Synthetic budget',revision=1,scenario_type='base',start_date='2027-01-01',end_date='2027-02-28'),'fy')]}
        a.put(url,headers=H,json={'revision':0,'state':state}).raise_for_status()
        base=url+'/budget-builder';current=lambda:a.get(url).json()
        q=dict(revision=current()['revision'],scenario_id='sc',plan_type='budget',lines=[
            dict(month='2027-01',account_code='6121000000',project_code='P1',cost_center_code='C01',debit='100.01',credit='0',justification='Synthetic cost'),
            dict(month='2027-02',account_code='7121000000',project_code='P1',cost_center_code='C01',debit='0',credit='220.02',justification='Synthetic sales'),
            dict(month='2027-02',account_code='6121000000',project_code='P1',cost_center_code='C01',debit='0',credit='0',justification='Explicit zero')])
        checks=0
        def post(path,body,expected=200,who=e):
            nonlocal checks
            r=who.post(base+path,headers=H,json=body);assert r.status_code==expected,(path,r.status_code,r.text[:800]);checks+=1;return r.json()
        initial=current()
        d=post('/monthly-preview',q)
        assert d['can_create'] and d['net_total']=='-120.01' and [x['amount'] for x in d['lines']]==['100.01','-220.02','0']
        assert current()==initial and post('/monthly-preview',q,who=v)['digest']==d['digest']
        post('/monthly-preview',q,404,o)
        for field,value in [('account_code',6121000000),('account_code','6121'),('account_code','6121000099'),('month','2028-01'),('debit',''),('debit',None),('debit','-1'),('debit','1.001'),('debit','NaN'),('credit',0),('project_code','P2'),('cost_center_code','C02'),('justification','   ')]:
            bad=copy.deepcopy(q);bad['lines'][0][field]=value;post('/monthly-preview',bad,422)
        post('/monthly-preview',{**q,'lines':[]},422)
        post('/monthly-preview',{**q,'lines':q['lines']+[q['lines'][0]]},422)
        save={**q,'digest':d['digest']}
        post('/monthly-create-drafts',save,403,v);post('/monthly-create-drafts',save,404,o)
        post('/monthly-create-drafts',{**save,'digest':'0'*64},409)
        bad=copy.deepcopy(save);bad['lines'][0]['credit']='1';post('/monthly-create-drafts',bad,409)
        assert current()==initial
        # Native write policy must still deny a valid preview when creation is forbidden.
        policy=adm+'/members/'+clients['editor'][0]+'/write-policy'
        a.put(policy,headers=H,json=dict(restricted=True,families={'04':['create']},special=[])).raise_for_status()
        post('/monthly-create-drafts',save,403);assert current()==initial
        a.put(policy,headers=H,json=dict(restricted=True,families={'17':['create']},special=[])).raise_for_status()
        saved=post('/monthly-create-drafts',save);assert saved['created_count']==3
        raw=current();rows=raw['state']['rows']['planning.budget_line'];assert len(rows)==3 and all(r['status']=='draft' for r in rows)
        assert [r['values']['amount'] for r in rows]==['100.01','-220.02','0']
        assert all(r['company']=='co' and r['year']=='fy' for r in rows)
        assert raw['revision']==initial['revision']+1
        post('/monthly-create-drafts',save,409)
        q['revision']=raw['revision'];conf=post('/monthly-preview',q);assert not conf['can_create'] and len(conf['conflicts'])==3
        post('/monthly-create-drafts',{**q,'digest':conf['digest']},409)
        assert current()==raw
        # The existing consolidated view consumes the native drafts unchanged.
        summary=post('/consolidate',{k:q[k] for k in ('revision','scenario_id','plan_type')})
        assert summary['summary']['charges_entered']=='100.0100' or summary['summary']['charges_entered']=='100.01'
        assert len(summary['matrix'])==2 and not summary['complete_budget_certified']
        # An existing non-monthly forecast must block monthly duplication.
        state=copy.deepcopy(raw['state'])
        state['rows']['planning.budget_line'].append(rr('aggregate',dict(scenario_id='sc',period_id='quarter',account_id='sale',project_id='project',cost_center_id='center',plan_type='forecast',amount='-220',currency_code='MAD',fx_rate_to_base='1',justification='Synthetic aggregate'),'fy'))
        a.put(url,headers=H,json={'revision':raw['revision'],'state':state}).raise_for_status()
        prior=current();q2={**q,'revision':prior['revision'],'plan_type':'forecast','lines':[q['lines'][1]]}
        conflict=post('/monthly-preview',q2);assert not conflict['can_create'] and conflict['conflicts'][0]['kind']=='non_monthly_source'
        post('/monthly-create-drafts',{**q2,'digest':conflict['digest']},409)
        assert current()==prior
        c._engine.dispose();c._engine=None
        print(f'PASS monthly import: {checks} HTTP checks; exact net, explicit zero, read-only preview, permissions, stale digest, native drafts and no overwrite')

if __name__=='__main__':main()
