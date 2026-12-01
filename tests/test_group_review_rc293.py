"""RC29.3 synthetic multi-company integration and negative tests."""
import copy,csv,io,sys,tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tests.test_statement_builder_rc15 import fixture as base_fixture
from tests.test_financial_analysis_rc291 import ASSIGN,add_year,generate
from tests.test_records import row
from tests.test_business_integration_rc7 import H,B
BASE=B+'/group-review'

def fixture(td):
    db,ids,cl,w1,u1,adm=base_fixture(td);a,e=cl['admin'],cl['editor'];s=a.get(u1).json()['state'];w2=a.post(B+'/admin/workspaces',headers=H,json={'label':'=Fictive B'}).json()['id'];u2=B+'/workspaces/'+w2
    for n,role in [('editor','editor'),('viewer','viewer')]:a.put(B+'/admin/workspaces/'+w2+'/members',headers=H,json={'user_id':ids[n],'role':role}).raise_for_status()
    def configure(state,which):
        rows=state['rows'];rows['core.company'][0]['values'].update(legal_name='Fictive '+which,ice='12345678901234'+('1' if which=='A' else '2'),accounting_standard='CGNC')
        def line(aid,code,name,d,cr):
            rows['accounting.account'].append(row(aid,{'code':code,'name':name},'co',''));rows['accounting.balance_line'].append(row('bal-'+aid,{'snapshot_id':'bal','account_id':aid,'opening_debit':'0','opening_credit':'0','movement_debit':str(d),'movement_credit':str(cr),'closing_debit':str(d),'closing_credit':str(cr)},'co','fy'))
        if which=='A':
            line('client','3421','Client groupe',100,0);sale=next(r for r in rows['accounting.balance_line'] if r['values']['account_id']=='sales');sale['values'].update(movement_credit='1100',closing_credit='1100');return ASSIGN+[{'account_id':'client','bucket':'CLIENT'}]
        line('supplier','4411','Fournisseur groupe',0,100);line('cons','6121','Consommation groupe',100,0);return ASSIGN+[{'account_id':'supplier','bucket':'SUPPLIER'},{'account_id':'cons','bucket':'CONSUMPTION'}]
    states=[copy.deepcopy(s),copy.deepcopy(s)];rids=[]
    for u,state,which in [(u1,states[0],'A'),(u2,states[1],'B')]:
        assignments=configure(state,which);a.put(u,headers=H,json={'revision':a.get(u).json()['revision'],'state':state}).raise_for_status()
        def post(t,suffix,b):
            r=t.post(u+'/statement-builder/'+suffix,headers=H,json={'revision':a.get(u).json()['revision'],**b});r.raise_for_status();return r.json()
        ver=post(a,'mapping',{'snapshot_id':'bal','assignments':assignments})['mapping_version'];p=dict(snapshot_id='bal',mapping_version=ver,confirm_complete=True,confirm_preclosing=True);r=post(e,'preview',p);assert r['eligible'],r['issues'];rids.append(post(e,'commit',{**p,'preview_id':r['preview_id']})['batch_id'])
    req=dict(group_label='Groupe fictif',parent_workspace=w1,scope_note='Recette seulement — somme à 100 %',confirm_scope=True,confirm_policies=True,members=[dict(workspace_id=w,receipt_id=r,entity_key='Fictive '+k,scope_reference='Document fictif '+k) for w,r,k in zip((w1,w2),rids,'AB')],matches=[])
    for kind,aa,bb in [('balance','client','supplier'),('sales','sales','cons')]:req['matches'].append(dict(reference=kind,kind=kind,a_workspace=w1,a_account=aa,b_workspace=w2,b_account=bb,a_amount='100',b_amount='100',evidence_a='A-'+kind,evidence_b='B-'+kind))
    return db,ids,cl,(w1,w2),(u1,u2),req

def main():
 with tempfile.TemporaryDirectory() as td:
    db,ids,cl,(w1,w2),(u1,u2),req=fixture(td);a,v,o=[cl[k] for k in ('admin','viewer','outside')]
    def post(body,status=200,client=v,path='/report'):
        r=client.post(BASE+path,headers=H,json=body);assert r.status_code==status,(r.status_code,r.text[:1000],status);return r
    assert {x['id'] for x in v.get(BASE+'/workspaces').json()}=={w1,w2};assert o.get(BASE+'/workspaces').json()==[]
    before=[a.get(u).json()['revision'] for u in (u1,u2)];d=post(req).json();assert [a.get(u).json()['revision'] for u in (u1,u2)]==before
    assert d['summary']=={'entities':2,'matches':2,'differences':0,'assets':'1600.0000','sales':'2000.0000','net_result':'1200.0000','balance_gap':'0.0000','balance_eliminated':'100.0000','income_eliminated':'100.0000'},d['summary'];assert len(d['statements'])==43 and len(d['accounts'])==11 and len(d['metrics'])==30
    assert all(x['status']=='matched_declared' for x in d['matches']);assert all(not x['source_approved'] for x in d['members']);assert post({**req,'members':req['members'][::-1],'matches':req['matches'][::-1]}).json()['digest']==d['digest']
    for view,count in [('statements',43),('matches',2),('accounts',11),('members',2)]:
        r=post({**req,'expected_digest':d['digest'],'view':view},path='/export');ex=list(csv.DictReader(io.StringIO(r.text.lstrip('\ufeff')),delimiter=';'));assert len(ex)==count and all(x['digest']==d['digest'] for x in ex)
        if view=='statements':assert next(x for x in ex if x['line_code']=='DF_SALES')['adjustment']=='-100.0000'
        if view=='members':assert any(x['workspace_label'].startswith("'=") for x in ex)
    m=copy.deepcopy(req);m['matches'][0]['b_amount']='80';dd=post(m).json();assert dd['summary']['differences']==1 and dd['summary']['balance_eliminated']=='0.0000' and dd['summary']['assets']=='1700.0000'
    for changes in [{'confirm_scope':False},{'confirm_policies':False},{'parent_workspace':'other'},{'members':[req['members'][0]]*2},{'members':[req['members'][0],{**req['members'][1],'entity_key':' FICTIVE A '}]},{'matches':[req['matches'][0]]*2},{'matches':[{**req['matches'][0],'a_amount':'101'}]},{'matches':[{**req['matches'][0],'b_account':'cash'}]},{'matches':[{**req['matches'][0],'b_workspace':w1,'b_account':'cash'}]},{'matches':[{**req['matches'][0],'a_amount':'0'}]},{'matches':[req['matches'][0],{**req['matches'][0],'reference':'new'}]}]:post({**req,**changes},422)
    post(req,404,client=o);post({**req,'expected_digest':'0'*64},409,path='/export');assert v.post(BASE+'/report',json=req).status_code==403
    # Different fiscal years may have valid receipts, but must never be combined.
    prior=generate(a,cl['editor'],u2,add_year(a,u2,2025,'2025-12-31',800,300));post({**req,'members':[req['members'][0],{**req['members'][1],'receipt_id':prior}],'matches':[]},422)
    # Unrelated change invalidates digest; source changes fail RC15 revalidation.
    s=a.get(u1).json();s['state']['rows']['accounting.journal'][0]['values']['name']='Journal modifié';a.put(u1,headers=H,json={'revision':s['revision'],'state':s['state']}).raise_for_status();post({**req,'expected_digest':d['digest']},409,path='/export')
    a.put(B+'/admin/workspaces/'+w2+'/members/'+ids['viewer']+'/read-policy',headers=H,json={'mode':'filtered','approved_only':True,'forms':{'accounting.statement_line':['amount']}}).raise_for_status();assert {x['id'] for x in v.get(BASE+'/workspaces').json()}=={w1};post(req,403);post({**req,'expected_digest':d['digest']},403,path='/export')
    s=a.get(u1).json();s['state']['rows']['accounting.balance_line'][0]['values']['closing_debit']='799';a.put(u1,headers=H,json={'revision':s['revision'],'state':s['state']}).raise_for_status();post(req,409,client=a)
    print('PASS RC29.3: distinct workspaces, verified sources, 43 lines, symmetric eliminations, unmatched differences, account limits, four CSV views, digest, no financial writes, access denial and stale sources.')
if __name__=='__main__':main()
