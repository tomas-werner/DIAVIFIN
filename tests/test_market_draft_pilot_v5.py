"""Synthetic real API / transactional register; SQLite or fresh isolated PG."""
import copy
import os
import sys
import tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from fastapi.testclient import TestClient
from sqlalchemy.engine import make_url
from backend import collaboration as c, market_draft_store as ds
from backend.server import app
from tests.test_records import H,row

def main():
    with tempfile.TemporaryDirectory() as td:
        pg=os.getenv('DIAVIFIN_TEST_DATABASE_URL')
        if pg:
            u=make_url(pg)
            assert os.getenv('DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST')=='1' and u.drivername=='postgresql+psycopg'
            assert u.host=='127.0.0.1' and u.database=='diavifin_test_market_drafts'
        os.environ['DIAVIFIN_DATABASE_URL']=pg or 'sqlite:///'+str(Path(td)/'drafts.sqlite3')
        clients={}
        pw='Synthetic-market-draft-1!'
        for login in ('admin','editor','viewer','outsider'):
            uid=c.create_account('draft-'+login,login,pw,login=='admin')
            client=TestClient(app)
            client.post('/api/collab/login',headers=H,json={'login':'draft-'+login,'password':pw}).raise_for_status()
            clients[login]=(uid,client)
        a,e,v,o=[clients[k][1] for k in ('admin','editor','viewer','outsider')]
        wid=a.post('/api/collab/admin/workspaces',headers=H,json={'label':'Synthetic drafts'}).json()['id']
        url='/api/collab/workspaces/'+wid;adm='/api/collab/admin/workspaces/'+wid
        for role in ('editor','viewer'):
            a.put(adm+'/members',headers=H,json={'user_id':clients[role][0],'role':role}).raise_for_status()
        state=c.empty_state()
        state['rows']={
          'core.company':[row('co',dict(code='SYN',legal_name='Synthetic',currency_code='MAD',country_code='MA',accounting_standard='CGNC'))],
          'core.fiscal_year':[row('fy',dict(label='2026',start_date='2026-01-01',end_date='2026-12-31'),'co')],
          'core.period':[row('march',dict(fiscal_year_id='fy',label='March',period_type='month',start_date='2026-03-01',end_date='2026-03-31'),'co','fy')],
          'core.project':[row('project',dict(code='P1',name='Synthetic project',status='planned'),'co')],
          'operations.party':[row('supplier',dict(code='0000000001',legal_name='Synthetic supplier',is_supplier=True),'co')],
          'accounting.account':[row('account',dict(code='6111000000',name='Synthetic expense',account_class='6',nature='expense',active=True),'co')],
          'planning.scenario':[row('scenario',dict(code='B',label='Synthetic budget',revision=1,scenario_type='base',start_date='2026-03-01',end_date='2026-03-31'),'co','fy')],
          'planning.budget_line':[row('budget',dict(scenario_id='scenario',period_id='march',account_id='account',project_id='project',plan_type='budget',amount='120000',currency_code='MAD',fx_rate_to_base='1'),'co','fy')],
          'operations.contract':[row('market',dict(party_id='supplier',reference='M1',contract_type='purchase',start_date='2026-03-01',currency_code='MAD',amount='100000',project_id='project'),'co','fy')]
        }
        a.put(url,headers=H,json={'revision':0,'state':state}).raise_for_status()
        for who,stage in ((e,'submitted'),(a,'reviewed'),(a,'approved')):
            raw=who.get(url).json();r=raw['state']['rows']['operations.contract'][0];r['status']=stage
            who.patch(url+'/records',headers=H,json={'base_revision':raw['revision'],'changes':[dict(form_code='operations.contract',record=r,expected_revision=raw['row_revisions']['market'])]}).raise_for_status()
        base=url+'/budget-commitments'
        def post(path,body,who=e,status=200):
            r=who.post(base+path,headers=H,json=body)
            assert r.status_code==status,(path,r.status_code,r.text[:1000])
            return r.json()
        def fresh():
            q=dict(revision=a.get(url).json()['revision'],scenario_id='scenario',project_id='project',cutoff_period_id='march',budget_scope='working')
            src=post('/source',q)
            return dict(q,contract_id='market',source_digest=src['digest'])
        q=fresh()
        payload=dict(reference='Synthetic',revisions=[dict(revision_no=1,effective_on='2026-03-01',reference='M1',document_id=1,
          items=[dict(item_code='A',contracted_quantity='100',unit_price_ht='1000',tax_fraction='0.2')])],
          advances=[],certificates=[dict(certificate_no=1,revision_no=1,measured_on='2026-03-31',period_start='2026-03-01',period_end='2026-03-31',reference='D1',document_id=2,
          lines=[dict(item_code='A',period_quantity='20')],adjustments=[])])
        preview=post('/market-preview',dict(q,snapshot=payload))
        save=dict(q,snapshot=payload,expected_version=0,preview_digest=preview['digest'])
        post('/market-drafts/save',save,who=v,status=403)
        post('/market-drafts/history',q,who=o,status=404)
        post('/market-drafts/save',dict(save,preview_digest='0'*64),status=409)
        uid=clients['editor'][0]
        policy=adm+'/members/'+uid+'/write-policy'
        a.put(policy,headers=H,json=dict(restricted=True,families={'04':['create']},special=[])).raise_for_status()
        post('/market-drafts/save',save,status=403)
        a.put(policy,headers=H,json=dict(restricted=True,families={'17':['create']},special=[])).raise_for_status()
        first=post('/market-drafts/save',save)
        assert first['receipt']['version_no']==1
        post('/market-drafts/save',save,status=409)
        q=fresh()
        hist=post('/market-drafts/history',q,who=v)
        assert hist['head_version']==1 and hist['versions'][0]['comparison_current']
        assert post('/market-drafts/load',dict(q,version_no=1),who=v)['snapshot']==payload
        second_payload=dict(payload,reference='Revised')
        preview=post('/market-preview',dict(q,snapshot=second_payload))
        post('/market-drafts/save',dict(q,snapshot=second_payload,expected_version=0,preview_digest=preview['digest']),status=409)
        post('/market-drafts/save',dict(q,snapshot=second_payload,expected_version=1,preview_digest=preview['digest']))
        q=fresh()
        hist=post('/market-drafts/history',dict(q,limit=1))
        assert hist['head_version']==2 and hist['next_before']==2
        assert post('/market-drafts/history',dict(q,before=2,limit=1))['versions'][0]['version_no']==1
        assert post('/market-drafts/load',dict(q,version_no=1))['snapshot']==payload
        assert post('/market-drafts/load',dict(q,version_no=2))['snapshot']==second_payload
        raw=a.get(url).json()
        old=copy.deepcopy(raw['state'])
        bad=copy.deepcopy(old);bad['rows'][ds.FORM][0]['values']['snapshot']['reference']='tampered'
        assert a.put(url,headers=H,json=dict(revision=raw['revision'],state=bad)).status_code==409
        bad=copy.deepcopy(old);fake=copy.deepcopy(bad['rows'][ds.FORM][0]);fake['id']='forged';bad['rows'][ds.FORM].append(fake)
        assert a.put(url,headers=H,json=dict(revision=raw['revision'],state=bad)).status_code==403
        assert a.get(url).json()['revision']==raw['revision']
        old['rows']['planning.budget_line'][0]['values']['amount']='130000'
        a.put(url,headers=H,json=dict(revision=raw['revision'],state=old)).raise_for_status()
        q=fresh()
        hist=post('/market-drafts/history',q)
        assert hist['head_version']==2 and not any(x['comparison_current'] for x in hist['versions'])
        assert post('/market-drafts/load',dict(q,version_no=1))['snapshot']==payload
        rid=hist['versions'][-1]['id']
        assert a.get(url+'/records/'+rid+'/history').json()[0]['action']=='create'
        print('PASS actual pilot API, revisioned simulation persistence, history, scope, ACL, immutable records and source changes', 'PostgreSQL' if pg else 'SQLite')
if __name__=='__main__':main()
