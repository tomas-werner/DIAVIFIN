"""Synthetic end-to-end API recipe: immutable reference, explicit VAT rules."""
import tempfile,sys,copy
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tests.test_business_cycle_rc16 import fixture,H,grant
from backend import accounting_reference as ref
from backend import collaboration as c
from backend.restore_copy import restore_copy

def main():
 with tempfile.TemporaryDirectory() as td:
    db,ids,clients,wid,url,adm,_=fixture(td)
    a,e,v,o=[clients[n] for n in ('admin','editor','viewer','outside')];base=url+'/accounting-reference';ledger=url+'/accounting-ledger'
    def get(client=a):
        r=client.get(base);r.raise_for_status();return r.json()
    r=a.post(ledger+'/references',headers=H,json={'revision':get()['revision'],'kind':'starter'});r.raise_for_status()
    opts=get();ac={r['code']:r['id'] for r in opts['accounts']}
    def rule(code,rate,category,direction='both',start='2026-01-01',end='2026-12-31'):
        return {'code':code,'rate':rate,'category':category,'direction':direction,'valid_from':start,'valid_until':end,'scope':'Fixture fictive, pas un taux légal','legal_reference':'Document fictif pour recette seulement'}
    p={'revision':opts['revision'],'year_id':'fy','standard':'PCSI_2025','valid_from':'2026-01-01','valid_until':'2026-12-31','source_reference':'Plan fictif, validation métier à faire','notes':'Fixture','mappings':[{'account_id':ac['3421'],'bucket':'CLIENT','justification':'Compte tiers fictif'}], 'rules':[rule('R20','0.2','taxable','sale'),rule('R10','0.1','taxable','sale'),rule('ZERO','0','exempt_without_deduction'),rule('BUY','0.2','taxable','purchase'),rule('LATE','0.2','taxable','sale','2026-03-01')],'confirm_documented':True}
    def post(path,body,client=a,status=200):
        r=client.post(base+path,headers=H,json=body);assert r.status_code==status,(r.status_code,r.text);return r.json()
    assert o.get(base).status_code==404
    post('/profiles',p,e,403);post('/profiles',p,v,403);post('/profiles',p,o,404)
    for wrong in [{'confirm_documented':False},{'standard':'PCSI_LEGACY'},{'valid_from':'2025-12-31'},{'rules':[rule('ZERO','0.2','out_of_scope')]},{'rules':[rule('R','0.2','taxable'),rule('R','0.2','taxable')]},{'rules':[rule('R','0.2','taxable',end='2027-01-01')]},{'mappings':p['mappings']*2},{'mappings':[{'account_id':'missing','bucket':'CLIENT','justification':'x'}]}]:post('/profiles',{**p,**wrong},status=422)
    saved=post('/profiles',p);pid=saved['id'];assert saved['version']==1;post('/profiles',p,status=409)
    def review(assignments=(),client=a,status=200):return post('/review',{'revision':get()['revision'],'profile_id':pid,'assignments':[{'line_id':i,'rule_code':r} for i,r in assignments]},client,status)
    result=review();assert len(result['lines'])==4 and result['counts']=={'UNASSIGNED':4};assert any(x['mapping_control']=='MAPPED' and x['id']==ac['3421'] for x in result['accounts']);assert any(x['mapping_control']=='UNMAPPED' for x in result['accounts'])
    assert review([('la','R20'),('lb','ZERO'),('lc','ZERO'),('ln','ZERO')],v)['counts']=={'RATE_MATCH':4}
    result=review([('la','R10'),('lb','LATE'),('lc','R20'),('ln','ZERO')]);m={x['line_id']:x for x in result['lines']};assert m['la']['control']=='RATE_MISMATCH' and m['la']['difference']=='100.0000';assert m['lb']['control']==m['lc']['control']=='RULE_NOT_APPLICABLE';assert m['ln']['base']=='-100.0000'
    post('/review',{'revision':p['revision'],'profile_id':pid,'assignments':[]},status=409);review([('la','R20'),('la','R20')],status=422);review([('missing','R20')],status=422);review([('la','UNKNOWN')],status=422)
    # Generic API cannot forge, mutate, delete, submit or erase profile marker.
    raw=a.get(url).json();state=raw['state'];row=next(x for x in state['rows']['imports.batch'] if x['id']==pid)
    for mode in ('tamper','delete','submit','forge','marker'):
        s=copy.deepcopy(state);r=next(x for x in s['rows']['imports.batch'] if x['id']==pid)
        if mode=='tamper':r['values']['row_count']=99
        elif mode=='delete':r['deleted']='now'
        elif mode=='submit':r['status']='submitted'
        elif mode=='marker':r['values']['target_code']='other';r['values']['mapping']='{}'
        else:copyrow=copy.deepcopy(r);copyrow['id']='forged';s['rows']['imports.batch'].append(copyrow)
        ans=a.put(url,headers=H,json={'revision':raw['revision'],'state':s});assert ans.status_code in (403,422),(mode,ans.status_code,ans.text)
    p['revision']=get()['revision'];p['source_reference']='Nouvelle version documentée';p2=post('/profiles',p);assert p2['version']==2 and len(get()['profiles'])==2
    raw=a.get(url).json();state=raw['state'];account=next(x for x in state['rows']['accounting.account'] if x['id']==ac['3421']);account['values']['name']='Intitulé modifié';a.put(url,headers=H,json={'revision':raw['revision'],'state':state}).raise_for_status();assert next(x for x in review()['accounts'] if x['id']==ac['3421'])['mapping_control']=='REFERENCE_CHANGED'
    # A readonly-scoped account may not use the full dossier API.
    grant(a,adm,ids['editor']);assert e.get(base).status_code==403
    dest=Path(td)/'restore.sqlite3';restore_copy(db,dest);assert dest.exists()
    assert a.get(ledger).json()['posted_count']==0
    print('PASS RC27.2: versioned profiles, date bounds, explicit rule selection, rate arithmetic, credit signs, mapping freshness, scope and roles, forged/changed/deleted receipt rejection, restore, no posting.')
def test_mapping_handoff():
 from tests.test_statement_builder_rc15 import fixture as balance_fixture
 with tempfile.TemporaryDirectory() as td:
    db,ids,cl,wid,url,adm=balance_fixture(td);a,e,v,o=[cl[x] for x in ('admin','editor','viewer','outside')];base=url+'/accounting-reference';stat=url+'/statement-builder'
    raw=a.get(url).json();state=raw['state']
    for r in state['rows']['accounting.account']:r['values']['account_class']=r['values']['code'][0]
    a.put(url,headers=H,json={'revision':raw['revision'],'state':state}).raise_for_status()
    def rev():return a.get(url).json()['revision']
    def post(path,body,client=a,status=200):
        r=client.post(path,headers=H,json=body);assert r.status_code==status,(r.status_code,r.text);return r.json()
    p={'revision':rev(),'year_id':'fy','standard':'CGNC','valid_from':'2026-01-01','valid_until':'2026-12-31','source_reference':'Mapping fictif de recette','mappings':[{'account_id':i,'bucket':k,'justification':'Document fictif'} for i,k in [('cash','CASH_A'),('sales','PROD_SALES'),('capital','EQUITY_BASE'),('personnel','PERSONNEL')]],'rules':[],'confirm_documented':True}
    incomplete=post(base+'/profiles',{**p,'mappings':p['mappings'][:-1]})
    def req(pid):return {'revision':rev(),'profile_id':pid,'snapshot_id':'bal','confirm_mapping':True}
    post(base+'/mapping',req(incomplete['id']),status=422)
    complete=post(base+'/profiles',{**p,'revision':rev()});pid=complete['id'];body=req(pid)
    post(base+'/mapping',body,e,403);post(base+'/mapping',body,v,403);post(base+'/mapping',body,o,404);post(base+'/mapping',{**body,'confirm_mapping':False},status=422)
    r=post(base+'/mapping',body);assert r['rules']==4;mv=r['mapping_version'];post(base+'/mapping',req(pid),status=409)
    pr={'revision':rev(),'snapshot_id':'bal','mapping_version':mv,'confirm_complete':True,'confirm_preclosing':True}
    output=post(stat+'/preview',pr,v);assert output['eligible'] and output['summary']['net']=='600.0000' and output['proof']['reference_handoff_sha256']==r['sha256']
    raw=a.get(url).json();state=raw['state']
    for mode in ('edit','add','delete'):
        bad=copy.deepcopy(state);row=bad['rows']['accounting.mapping_rule'][0]
        if mode=='edit':row['values']['allocation_ratio']='0.5'
        elif mode=='delete':row['deleted']='now'
        else:clone=copy.deepcopy(row);clone['id']='duplicate-rule';bad['rows']['accounting.mapping_rule'].append(clone)
        assert a.put(url,headers=H,json={'revision':raw['revision'],'state':bad}).status_code==422
    saved=post(stat+'/commit',{**pr,'preview_id':output['preview_id']},e);assert saved['lines']==43
    raw=a.get(url).json();state=raw['state'];state['rows']['accounting.account'][0]['values']['name']='Compte modifié après mapping';a.put(url,headers=H,json={'revision':raw['revision'],'state':state}).raise_for_status()
    post(stat+'/preview',{**pr,'revision':rev()},status=422);assert a.get(stat+'/receipts/'+saved['batch_id']).json()['state']=='stale'
    restore_copy(db,Path(td)/'handoff-restore.sqlite3')
    print('PASS RC27.2 handoff: complete documented mapping, protected rules, RC15 Bilan/CPC/ESG draft, stale reference rejection and restore.')
if __name__=='__main__':
 main();c._engine.dispose();c._engine=None;test_mapping_handoff()
