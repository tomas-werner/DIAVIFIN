"""Synthetic cloud10: linked preparers, invoice content freeze, route readiness."""
import copy
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from fastapi.testclient import TestClient
from backend.server import app
from backend import collaboration as c
from tests.test_business_cycle_rc16 import fixture
from tests.test_business_integration_rc7 import B, H, PW

INV, LINE, DUE = 'operations.invoice', 'operations.invoice_line', 'operations.invoice_due'


def main():
    with tempfile.TemporaryDirectory() as td:
        _, ids, clients, wid, url, adm, _ = fixture(td)
        a, e, r, o = [clients[n] for n in ('admin', 'editor', 'other', 'outside')]
        a.put(adm+'/members', headers=H, json={'user_id':ids['other'],'role':'reviewer'}).raise_for_status()
        extra_id = c.create_account('cloud10-second', 'Synthetic reviewer', PW)
        extra = TestClient(app)
        extra.post(B+'/login', headers=H, json={'login':'cloud10-second','password':PW}).raise_for_status()
        a.put(adm+'/members', headers=H, json={'user_id':extra_id,'role':'reviewer'}).raise_for_status()
        policy = adm+'/workflow-policy'
        rule = {'reviewers':[ids['other'],extra_id], 'approvers':[ids['admin']], 'distinct':True}
        a.put(policy, headers=H, json={'expected_version':0,'rules':{INV:rule},'reason':'Recette cloud10 fictive'}).raise_for_status()
        def state(t=a):return t.get(url).json()
        def mutate(t, fn, status=200):
            cur=state(t);s=copy.deepcopy(cur['state']);fn(s)
            res=t.put(url,headers=H,json={'revision':cur['revision'],'state':s})
            assert res.status_code==status,(status,res.status_code,res.text)
            if status!=200:assert state(t)['revision']==cur['revision']
            return res
        def find(s, code, rid):return next(x for x in s['rows'][code] if x['id']==rid)
        def create(n):
            def fn(s):
                p=copy.deepcopy(find(s,INV,'inv-b'));p.update(id=n,status='draft');p['values']['invoice_number']=n;s['rows'][INV].append(p)
            mutate(e,fn)
        def detail(n, t, code=LINE):
            def fn(s):
                item=copy.deepcopy(s['rows'][code][0]);item.update(id=n+'-'+code,status='draft');item['values']['invoice_id']=n;s['rows'][code].append(item)
            mutate(t,fn)
        def stage(t,code,rid,target,status=200):
            cur=state(t);p=copy.deepcopy(find(cur['state'],code,rid));p['status']=target
            res=t.patch(url+'/records',headers=H,json={'base_revision':cur['revision'],'changes':[{'form_code':code,'record':p,'expected_revision':cur['row_revisions'][rid]}]})
            assert res.status_code==status,(target,status,res.status_code,res.text)
            if status!=200:assert state(t)['revision']==cur['revision']
        d=a.get(policy).json();assert d['company_id']=='co' and d['readiness'][INV]['ordinary_route_available'] and d['readiness'][INV]['eligible_reviewers']==2
        assert o.get(url+'/workflow-policy').status_code==404 and r.get(policy).status_code==403
        def orphan(s):
            p=copy.deepcopy(s['rows'][LINE][0]);p.update(id='orphan-cloud10',status='draft');p['values']['invoice_id']='missing';s['rows'][LINE].append(p)
        mutate(e,orphan,422)
        # The header author and child preparer are different: neither may review.
        create('cloud10-a');detail('cloud10-a',r)
        stage(e,INV,'cloud10-a','submitted');stage(r,INV,'cloud10-a','reviewed',403)
        # Changing an unapproved child under a submitted header is refused.
        mutate(e,lambda s:find(s,LINE,'cloud10-a-'+LINE)['values'].update(unit_price='2'),409)
        # A new line cannot be attached to a submitted invoice.
        def add(s):
            p=copy.deepcopy(find(s,LINE,'cloud10-a-'+LINE));p['id']='late-line';p['values']['line_number']=2;s['rows'][LINE].append(p)
        mutate(e,add,409)
        # A return and simultaneous financial edit are refused, but a separate return permits edits.
        def return_and_edit(s):
            find(s,INV,'cloud10-a')['status']='draft';find(s,LINE,'cloud10-a-'+LINE)['values']['unit_price']='3'
        mutate(a,return_and_edit,409)
        stage(a,INV,'cloud10-a','draft');mutate(e,lambda s:find(s,LINE,'cloud10-a-'+LINE)['values'].update(unit_price='3'))
        stage(e,INV,'cloud10-a','submitted');stage(extra,INV,'cloud10-a','reviewed');stage(a,INV,'cloud10-a','approved')
        mutate(e,lambda s:find(s,LINE,'cloud10-a-'+LINE)['values'].update(unit_price='4'),409)
        # Approver who prepared a linked due date may not approve the header.
        create('cloud10-b');detail('cloud10-b',e);detail('cloud10-b',a,DUE)
        stage(e,INV,'cloud10-b','submitted');stage(r,INV,'cloud10-b','reviewed');stage(a,INV,'cloud10-b','approved',403)
        # Status-only child transitions remain possible without mutating amounts.
        stage(e,LINE,'cloud10-a-'+LINE,'submitted');stage(extra,LINE,'cloud10-a-'+LINE,'reviewed')
        # Live diagnostic changes after rights are revoked, no policy history rewritten.
        for uid in (ids['other'],extra_id):
            a.put(adm+'/members/'+uid+'/write-policy',headers=H,json={'restricted':True,'families':{},'special':[]}).raise_for_status()
        d=a.get(policy).json();assert d['policy']['version']==1 and not d['readiness'][INV]['ordinary_route_available'] and d['readiness'][INV]['eligible_reviewers']==0
        print('PASS cloud10: contributors of lines/dues, locked financial content, rollback, independent child status, live routing diagnostic.')

if __name__=='__main__':main()
