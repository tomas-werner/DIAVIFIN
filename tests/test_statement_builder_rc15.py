"""Synthetic end-to-end mapping, statements, provenance and access recipe."""
import copy,json,os,sys,tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tests.test_business_integration_rc7 import setup,H,grant
from backend import collaboration as c
from backend.statement_builder import Preview,plan,verify_receipts
from backend.restore_copy import restore_copy
from tests.test_records import row

def fixture(td):
    db,ids,clients,wid,url,adm,s=setup(td);a=clients['admin'];e=clients['editor'];r=a.get(url).json();state=r['state'];b=state['rows']['accounting.balance_line'];b[0]['values'].update(opening_debit='200',movement_debit='1000',movement_credit='400',closing_debit='800');
    def ac(rid,code,name):return row(rid,{'code':code,'name':name},'co','')
    def line(rid,aid,od,oc,md,mc,cd,cc):return row(rid,dict(snapshot_id='bal',account_id=aid,opening_debit=od,opening_credit=oc,movement_debit=md,movement_credit=mc,closing_debit=cd,closing_credit=cc),'co','fy')
    state['rows']['accounting.account'] += [ac('capital','1111','Capital'),ac('personnel','6171','Personnel')]
    b.extend([line('bal-cap','capital','0','200','0','0','0','200'),line('bal-staff','personnel','0','0','400','0','400','0')]);a.put(url,headers=H,json={'revision':r['revision'],'state':state}).raise_for_status()
    return db,ids,clients,wid,url,adm

def main():
  with tempfile.TemporaryDirectory() as td:
    db,ids,clients,wid,url,adm=fixture(td);a,e,v,o=[clients[n] for n in ('admin','editor','viewer','outside')];base=url+'/statement-builder'
    def revision():return a.get(url).json()['revision']
    def post(t,suffix,b,expected=200):
        r=t.post(base+suffix,headers=H,json=b);assert r.status_code==expected,(suffix,r.status_code,r.text[:500]);return r.json()
    assignments=[dict(account_id=aid,bucket=key) for aid,key in [('cash','CASH_A'),('sales','PROD_SALES'),('capital','EQUITY_BASE'),('personnel','PERSONNEL')]]
    m=dict(revision=revision(),snapshot_id='bal',assignments=assignments)
    post(e,'/mapping',m,403);post(v,'/mapping',m,403);post(o,'/mapping',m,404)
    post(a,'/mapping',{**m,'assignments':assignments[:-1]},422);post(a,'/mapping',{**m,'assignments':[assignments[0]]*4},422)
    mv=post(a,'/mapping',m);assert mv['mapping_version']==1
    p=dict(revision=revision(),snapshot_id='bal',mapping_version=1,confirm_complete=True,confirm_preclosing=True)
    r=post(v,'/preview',{**p,'confirm_complete':False});assert not r['eligible'] and not r['statements']
    r=post(v,'/preview',{**p,'mapping_version':2});assert not r['eligible'] and len([i for i in r['issues'] if i['code']=='UNMAPPED'])==4
    r=post(v,'/preview',p);assert r['eligible'],r['issues'];assert r['summary']=={'assets':'800.0000','liabilities':'800.0000','balance_gap':'0.0000','sales':'1000.0000','va':'1000.0000','ebe':'600.0000','net':'600.0000'}
    values={x['line_code']:x for x in r['statements']};assert values['DF_EQUITY']['amount']=='800.0000' and values['DF_STOCK']['origin']=='zero_confirmed';assert not {'DF_ASSETS','DF_LIABS','DF_NET_PUB','DF_OP_PUB'}&set(values)
    post(o,'/preview',p,404);post(v,'/commit',{**p,'preview_id':r['preview_id']},403);post(e,'/commit',{**p,'preview_id':'0'*64},409)
    # Missing, duplicate, closing mismatch, sign and date problems fail closed.
    cur=a.get(url).json();state=cur['state'];b=Preview(**p)
    for key,value,issue in [('movement_debit','','BALANCE_AMOUNT'),('closing_debit','799','BALANCE_CLOSING')]:
        bad=copy.deepcopy(state);bad['rows']['accounting.balance_line'][0]['values'][key]=value;assert issue in {x['code'] for x in plan(bad,b)['issues']}
    bad=copy.deepcopy(state);bad['rows']['accounting.mapping_rule'][0]['values']['allocation_ratio']='0.5';assert 'MAPPING_RULE' in {x['code'] for x in plan(bad,b)['issues']}
    bad=copy.deepcopy(state);bad['rows']['accounting.mapping_rule'][0]['values']['valid_until']='2026-06-30';assert 'MAPPING_RULE' in {x['code'] for x in plan(bad,b)['issues']}
    bad=copy.deepcopy(state);rr=copy.deepcopy(bad['rows']['accounting.mapping_rule'][0]);rr['id']='dup';bad['rows']['accounting.mapping_rule'].append(rr);assert 'MAPPING_DUPLICATE' in {x['code'] for x in plan(bad,b)['issues']}
    bad=copy.deepcopy(state);bad['rows']['accounting.balance_line'][1]['values']['opening_credit']='1';assert 'RESULT_OPENING' in {x['code'] for x in plan(bad,b)['issues']}
    # Continuity is a separate control, never assume absent accounts zero.
    prev=copy.deepcopy(state)
    prev['rows']['core.fiscal_year'].append(row('fy25',{'label':'2025','start_date':'2025-01-01','end_date':'2025-12-31'},'co',''))
    prev['rows']['core.period'].append(row('p25',{'fiscal_year_id':'fy25','period_type':'year','start_date':'2025-01-01','end_date':'2025-12-31'},'co','fy25'))
    prev['rows']['accounting.balance_snapshot'].append(row('bal25',{'period_id':'p25','revision':1,'label':'2025'},'co','fy25'))
    for aid,cd,cc in [('cash','200','0'),('capital','0','200')]:
        prev['rows']['accounting.balance_line'].append(row('prev-'+aid,{'snapshot_id':'bal25','account_id':aid,'opening_debit':'0','opening_credit':'0','movement_debit':cd,'movement_credit':cc,'closing_debit':cd,'closing_credit':cc},'co','fy25'))
    con=plan(prev,Preview(**p,previous_snapshot_id='bal25'))['continuity'];assert {x['account_id']:x['state'] for x in con['rows']}=={'capital':'concordant','cash':'concordant','personnel':'non_comparable','sales':'non_comparable'}
    bad=copy.deepcopy(state);bad['rows']['core.period'][0]['values']['start_date']='2026-02-01';assert 'NOT_YTD' in {x['code'] for x in plan(bad,b)['issues']}
    # Explicit write policies still apply to generated rows.
    a.put(adm+'/members/'+ids['editor']+'/write-policy',headers=H,json={'restricted':True,'families':{},'special':['imports']}).raise_for_status();post(e,'/commit',{**p,'preview_id':r['preview_id']},403)
    a.put(adm+'/members/'+ids['editor']+'/write-policy',headers=H,json={'restricted':False,'families':{},'special':[]}).raise_for_status()
    saved=post(e,'/commit',{**p,'preview_id':r['preview_id']});sid,bid=saved['snapshot_id'],saved['batch_id'];assert saved['lines']==43
    post(e,'/commit',{**p,'preview_id':r['preview_id']},409)
    p['revision']=revision();dup=post(e,'/preview',p);post(e,'/commit',{**p,'preview_id':dup['preview_id']},409)
    path=base+'/receipts/'+bid;assert v.get(path).json()['state']=='current';assert o.get(path).status_code==404
    cur=a.get(url).json();state=cur['state'];protected=verify_receipts(c.record_map(state));assert len(protected)==45
    # Existing financial engine consumes the DF inputs, published figures remain missing.
    fi=v.post(url+'/financial-calculation',headers=H,json={'revision':revision(),'selections':[{'snapshot_id':sid,'mapping':{}}],'currency':'MAD','config':{'metrics':['SALES','NET_RESULT','ASSET_CALC','LIAB_CALC','NET_PUB','CHK_BALANCE'],'custom':[]},'title':'Synthetic RC15','notes':'Draft only','anchor_year':'fy'});fi.raise_for_status();facts={x['key']:x for x in fi.json()['payload']['facts']};assert facts['NET_RESULT']['value']==600 and facts['SALES']['value']==1000 and facts['ASSET_CALC']['value']==800 and facts['LIAB_CALC']['value']==800 and facts['NET_PUB']['value'] is None
    # Freeze all generated rows, including additional or deleted children and status changes.
    for action in ('edit','submit','add','forge'):
        bad=copy.deepcopy(state);lines=bad['rows']['accounting.statement_line'];line=next(x for x in lines if x['values']['snapshot_id']==sid)
        if action=='edit':line['values']['amount']='999'
        elif action=='submit':line['status']='submitted'
        elif action=='add':rr=copy.deepcopy(line);rr['id']='extra';rr['values']['line_code']='EXTRA';lines.append(rr)
        else:rr=copy.deepcopy(next(x for x in bad['rows']['imports.batch'] if x['id']==bid));rr['id']='forged';bad['rows']['imports.batch'].append(rr)
        assert a.put(url,headers=H,json={'revision':cur['revision'],'state':bad}).status_code in (403,422),action
    # A source change invalidates the dependency; captured values remain unchanged.
    changed=copy.deepcopy(state);changed['rows']['accounting.mapping_rule'][0]['values']['valid_until']='2026-06-30';a.put(url,headers=H,json={'revision':cur['revision'],'state':changed}).raise_for_status();assert v.get(path).json()['state']=='stale';assert verify_receipts(c.record_map(a.get(url).json()['state']))==protected
    req={'revision':revision(),'selections':[{'snapshot_id':sid,'mapping':{}}],'currency':'MAD','config':{'metrics':['NET_RESULT'],'custom':[]},'title':'Obsolete','notes':'Draft only','anchor_year':'fy'}
    assert v.post(url+'/financial-calculation',headers=H,json=req).status_code==409
    grant(a,adm,ids['editor']);assert e.get(base).status_code==403;assert e.get(path).status_code==403;assert e.post(base+'/preview',headers=H,json=p).status_code==403
    if not os.environ.get('DIAVIFIN_TEST_DATABASE_URL'):restore_copy(db,Path(td)/'rc15-restore.sqlite3')
    print('PASS RC15: complete mapping, exact balance/CPC/ESG, zero attestation, missing/duplicate/range controls, role and write policies, CAS, immutable receipt/output, FI integration, stale dependency, filtered access and restore.')
if __name__=='__main__':main()
