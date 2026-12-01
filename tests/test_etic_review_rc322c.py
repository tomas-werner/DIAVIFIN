"""Synthetic end-to-end ETIC workpaper, no production data."""
import copy,csv,io,sys,tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tests.test_statement_builder_rc15 import fixture
from tests.test_financial_analysis_rc291 import ASSIGN
from tests.test_records import row
from tests.test_business_integration_rc7 import H,grant
from backend import etic_review as etic


def seed(a,e,url):
    s=a.get(url).json();rows=s['state']['rows']
    items=[('fixed','2321','FIXED',100,0,50,20,130,0),('amort','2832','FIXED',0,20,5,15,0,30),('prov','1511','STABLE_OTHER',0,10,2,5,0,13),('customer','3421','CLIENT',0,0,80,30,50,0),('supplier','4411','SUPPLIER',0,50,20,30,0,60),('loan','1481','DEBT',0,20,5,15,0,30)]
    for aid,code,bucket,*vals in items:
        rows['accounting.account'].append(row(aid,{'code':code,'name':'Compte fictif '+aid},'co',''))
        rows['accounting.balance_line'].append(row('bl-'+aid,{'snapshot_id':'bal','account_id':aid,**dict(zip(('opening_debit','opening_credit','movement_debit','movement_credit','closing_debit','closing_credit'),map(str,vals)))},'co','fy'))
    next(x for x in rows['accounting.balance_line'] if x['values']['account_id']=='cash')['values'].update(movement_credit='447',closing_debit='753')
    a.put(url,headers=H,json={'revision':s['revision'],'state':s['state']}).raise_for_status()
    def post(client,path,b):
        r=client.post(url+'/statement-builder/'+path,headers=H,json={'revision':a.get(url).json()['revision'],**b});assert r.status_code==200,r.text;return r.json()
    version=post(a,'mapping',{'snapshot_id':'bal','assignments':ASSIGN+[{'account_id':aid,'bucket':bucket} for aid,code,bucket,*_ in items]})['mapping_version']
    p={'snapshot_id':'bal','mapping_version':version,'confirm_complete':True,'confirm_preclosing':True};d=post(e,'preview',p);assert d['eligible'],d['issues']
    return post(e,'commit',{**p,'preview_id':d['preview_id']})['batch_id']

def declarations():
    def roll(i,d):return {'amounts':{'increase':str(i),'decrease':str(d)},'reference':'Pièce synthétique'}
    def aging(o,w,b,u):return {'amounts':dict(zip(etic.AGING,map(str,(o,w,b,u)))),'reference':'Échéancier fictif'}
    return {'fixed':roll(50,20),'amort':roll(15,5),'prov':roll(5,2),'customer':aging(10,30,10,0),'supplier':aging(10,40,10,0),'loan':aging(0,5,25,0)}

def main():
 with tempfile.TemporaryDirectory() as td:
    db,ids,cl,wid,url,adm=fixture(td);a,e,v,o=[cl[x] for x in ('admin','editor','viewer','outside')];rid=seed(a,e,url);rev=a.get(url).json()['revision'];base=url+'/financial-analysis'
    q={'revision':rev,'receipt_id':rid,'confirm_general':True}
    def call(body,status=200,client=v,path='/etic'):
        r=client.post(base+path,headers=H,json=body);assert r.status_code==status,(status,r.status_code,r.text[:500]);return r
    d=call(q).json();assert len(d['rows'])==6 and len(d['excluded_accounts'])==4 and not d['published'] and not d['complete_etic'];assert all(x['status']=='missing' for x in d['rows']);assert all(x['status']=='missing' for x in d['notes'])
    b={**q,'declarations':declarations(),'notes':{'A1':{'text':'Méthodes fictives','reference':'=formule'}}};d=call(b).json();m={x['account_id']:x for x in d['rows']};assert all(x['status']=='matched' for x in m.values());assert m['fixed']['calculated']=='130.0000' and m['amort']['calculated']=='30.0000' and m['prov']['calculated']=='13.0000' and m['customer']['calculated']=='50.0000';assert all(x['status']=='matched_in_scope' for x in d['sections']);assert d['notes'][0]['status']=='documented' and not d['evidence_independently_verified'];assert a.get(url).json()['revision']==rev
    # Net match does not excuse mismatched gross movements.
    bad=copy.deepcopy(b);bad['declarations']['fixed']['amounts']={'increase':'60','decrease':'30'};r=next(x for x in call(bad).json()['rows'] if x['account_id']=='fixed');assert r['gap']=='0.0000' and r['movement_in_gap']=='10.0000' and r['movement_out_gap']=='10.0000' and r['status']=='gap'
    bad=copy.deepcopy(b);bad['declarations']['customer']['amounts']['within_year']='20';bad['declarations']['customer']['amounts']['unknown']='10';r=next(x for x in call(bad).json()['rows'] if x['account_id']=='customer');assert r['status']=='unallocated' and r['gap']=='0.0000';bad['declarations']['customer']['amounts']['unknown']='5';r=next(x for x in call(bad).json()['rows'] if x['account_id']=='customer');assert r['status']=='gap' and r['gap']=='-5.0000'
    ex=call({**b,'expected_digest':d['digest']},path='/etic-export');records=list(csv.DictReader(io.StringIO(ex.text.lstrip('\ufeff')),delimiter=';'));assert all(None not in x and all(v is not None for v in x.values()) for x in records);assert next(x for x in records if x['section']=='A1')['reference']=="'=formule";assert len([x for x in records if x['kind']=='account'])==6 and all(x['digest']==d['digest'] for x in records)
    call({**bad,'expected_digest':d['digest']},409,path='/etic-export')
    for mutate in (lambda x:x['declarations']['fixed']['amounts'].pop('increase'),lambda x:x['declarations']['fixed']['amounts'].update(increase='-50'),lambda x:x['declarations']['fixed'].update(reference=' '),lambda x:x['declarations'].update(cash=x['declarations']['fixed']),lambda x:x['notes'].update(B99=x['notes']['A1'])):
        bad=copy.deepcopy(b);mutate(bad);call(bad,422)
    call({**q,'confirm_general':False},422);call({**q,'revision':rev-1},409);call(q,404,o)
    # Stale source is rejected even if revision is refreshed.
    s=a.get(url).json();next(x for x in s['state']['rows']['accounting.balance_line'] if x['values']['account_id']=='fixed')['values']['closing_debit']='131';a.put(url,headers=H,json={'revision':rev,'state':s['state']}).raise_for_status();call(q,409);call({**q,'revision':a.get(url).json()['revision']},409)
    grant(a,adm,ids['editor']);call({**q,'revision':a.get(url).json()['revision']},403,e)
    print('PASS RC32.2C ETIC: six scoped accounts, five annexes, gross and net checks, unknown maturities, missing/zero, narrative, CSV trace and injection protection, stale receipt, read permissions, no write.')
if __name__=='__main__':main()
