"""Synthetic end-to-end ownership scope: exact chains, gating, CSV, ACL."""
import copy,csv,io,sys,tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tests.test_group_review_rc293 import fixture,BASE
from tests.test_financial_analysis_rc291 import generate
from tests.test_business_integration_rc7 import H,B


def holding(owner,child,capital='80',votes='80',method='global',start='2025-01-01',end=None):
    return dict(owner_workspace=owner,subsidiary_workspace=child,capital_pct=capital,voting_pct=votes,method=method,effective_from=start,effective_to=end,evidence='=Pièce fictive '+child,decision_reference='Décision de méthode fictive, non certifiée')

def third_company(a,e,ids,u2):
    w3=a.post(B+'/admin/workspaces',headers=H,json={'label':'Fictive C'}).json()['id'];u3=B+'/workspaces/'+w3
    for n,role in [('editor','editor'),('viewer','viewer')]:a.put(B+'/admin/workspaces/'+w3+'/members',headers=H,json={'user_id':ids[n],'role':role}).raise_for_status()
    s=copy.deepcopy(a.get(u2).json()['state']);rows=s['rows'];rows['core.company'][0]['values'].update(legal_name='Fictive C',ice='123456789012343')
    for key in ('imports.batch','accounting.statement_snapshot','accounting.statement_line','accounting.mapping_rule'):rows[key]=[]
    rows['accounting.account']=[x for x in rows['accounting.account'] if x['id'] not in {'supplier','cons'}]
    rows['accounting.balance_line']=[x for x in rows['accounting.balance_line'] if x['values']['account_id'] not in {'supplier','cons'}]
    a.put(u3,headers=H,json={'revision':a.get(u3).json()['revision'],'state':s}).raise_for_status()
    receipt=generate(a,e,u3)
    return w3,u3,dict(workspace_id=w3,receipt_id=receipt,entity_key='Fictive C',scope_reference='Document fictif C')

def main():
 with tempfile.TemporaryDirectory() as td:
    db,ids,cl,(w1,w2),(u1,u2),base=fixture(td);a,e,v,o=[cl[k] for k in ('admin','editor','viewer','outside')]
    w3,u3,m3=third_company(a,e,ids,u2)
    req={**base,'members':[*base['members'],m3],'matches':[],'ownership':[holding(w1,w2,'80','90'),holding(w2,w3,'60','70')]}
    def post(body,status=200,client=v,path='/scope'):
        r=client.post(BASE+path,headers=H,json=body);assert r.status_code==status,(r.status_code,r.text[:600],status);return r
    before=[a.get(u).json()['revision'] for u in (u1,u2,u3)];d=post(req).json();rows={x['workspace_id']:x for x in d['ownership']}
    assert d['state']=='documentary_scope_only' and d['scope_review']['eligible_for_aggregation'] and not d['scope_review']['blockers'] and 'statements' not in d
    assert rows[w1]['group_interest_pct']=='100' and rows[w2]['group_interest_pct']=='80' and rows[w3]['group_interest_pct']=='48' and rows[w3]['outside_interest_pct']=='52' and rows[w3]['voting_pct']=='70' and rows[w3]['path']==[w1,w2,w3]
    assert all(x['aggregation_weight'] is None for x in d['members'])
    assert post({**req,'members':req['members'][::-1],'ownership':req['ownership'][::-1]}).json()['digest']==d['digest']
    # Full precision through links; no intermediate rounding.
    precise={**req,'ownership':[holding(w1,w2,'66.6667'),holding(w2,w3,'33.3333')]};r={x['workspace_id']:x for x in post(precise).json()['ownership']};assert r[w3]['group_interest_pct']=='22.2222111111',r[w3]
    ex=list(csv.DictReader(io.StringIO(post({**req,'expected_digest':d['digest'],'view':'ownership'},path='/scope-export').text.lstrip('\ufeff')),delimiter=';'));assert len(ex)==3 and all(x['digest']==d['digest'] for x in ex) and any(x['evidence'].startswith("'=") for x in ex)
    p={**req,'matches':base['matches']};full=post(p,path='/report').json();assert full['summary']['assets']=='2400.0000' and full['summary']['sales']=='3000.0000' and full['summary']['net_result']=='1800.0000' and full['summary']['balance_gap']=='0.0000',full['summary'];assert all(x['aggregation_weight']=='1.0000' for x in full['members']) and full['scope_review']['eligible_for_aggregation']
    assert len(list(csv.DictReader(io.StringIO(post({**p,'expected_digest':full['digest'],'view':'ownership'},path='/export').text.lstrip('\ufeff')),delimiter=';')))==3
    assert [a.get(u).json()['revision'] for u in (u1,u2,u3)]==before
    for changed,code in [({'method':'equity'},'method_not_supported_by_aggregation'),({'method':'excluded'},'method_not_supported_by_aggregation'),({'effective_from':'2026-07-01'},'ownership_period_not_covered'),({'effective_to':'2026-06-30'},'ownership_period_not_covered')]:
        x={**req,'ownership':[{**req['ownership'][0],**changed},req['ownership'][1]]};bad=post(x).json();assert not bad['scope_review']['eligible_for_aggregation'] and code in {i['code'] for i in bad['scope_review']['blockers']};post(x,422,path='/report');post({**x,'expected_digest':bad['digest'],'view':'ownership'},path='/scope-export')
    x={**req,'ownership':[holding(w1,w2,'80','40'),req['ownership'][1]]};assert 'direct_votes_at_most_half_review_control_evidence' in {i['code'] for i in post(x).json()['scope_review']['warnings']}
    invalid=[[],[holding(w1,w2)],[holding(w3,w2),holding(w2,w3)],[holding(w1,w2),holding(w3,w3)],[holding(w1,w2),holding(w1,w2)],[holding(w1,w2),holding(w1,w1)],[holding(w1,w2),holding('other',w3)], [holding(w1,w2,'100.0001'),holding(w2,w3)], [holding(w1,w2,'0'),holding(w2,w3)], [holding(w1,w2,'80','101'),holding(w2,w3)], [holding(w1,w2,start='2026-02-30'),holding(w2,w3)], [holding(w1,w2,start='2026-01-01',end='2025-12-31'),holding(w2,w3)], [{**holding(w1,w2),'evidence':' '},holding(w2,w3)], [{**holding(w1,w2),'decision_reference':' '},holding(w2,w3)]]
    for h in invalid:post({**req,'ownership':h},422)
    post({**req,'ownership':None},422);post(p,422);post(req,404,client=o);post({**req,'expected_digest':'0'*64,'view':'ownership'},409,path='/scope-export');post({**req,'expected_digest':d['digest'],'view':'members'},422,path='/scope-export');assert v.post(BASE+'/scope',json=req).status_code==403
    # Source revision invalidates exports; access policy changes deny both views.
    s=a.get(u3).json();s['state']['rows']['accounting.journal'][0]['values']['name']='Journal modifié';a.put(u3,headers=H,json={'revision':s['revision'],'state':s['state']}).raise_for_status();post({**req,'expected_digest':d['digest'],'view':'ownership'},409,path='/scope-export');post({**p,'expected_digest':full['digest'],'view':'ownership'},409,path='/export')
    a.put(B+'/admin/workspaces/'+w3+'/members/'+ids['viewer']+'/read-policy',headers=H,json={'mode':'filtered','approved_only':True,'forms':{'accounting.statement_line':['amount']}}).raise_for_status();post(req,403);post(p,403,path='/report')
    print('PASS RC32.4E: three real synthetic dossiers, direct/indirect ownership 80/48, exact chain, declared voting and methods, annual coverage gate, 14 invalid trees/inputs, scope and aggregate CSV, no write, access and stale export.')
if __name__=='__main__':main()
