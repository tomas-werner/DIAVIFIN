"""Synthetic end-to-end RC27.5: documented adjustment, RAN, working paper."""
import tempfile,sys,copy
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tests.test_closing_review_rc274 import setup_closing
from tests.test_business_integration_rc7 import H,grant
from tests.test_records import row
from backend import closing_operations as op,accounting_ledger as l
from backend.restore_copy import restore_copy

def setup_ops(td):
    db,ids,cl,wid,url,adm,ac,add,approve,post,update,state,rev=setup_closing(td)
    a,e=cl['admin'],cl['editor'];ledger=url+'/accounting-ledger';j={x['code']:x['id'] for x in a.get(ledger).json()['journals']}
    def sources(s):
        rows=s['rows'];rows.setdefault(op.ADJ,[]).extend([row('adjust-1',{'period_id':'period','account_id':ac['6111'],'original_amount':'200','adjusted_amount':'275.50','delta':'75.50','reason':'Facture a rattacher fictive','method':'comptable_debit_positif'},'co','fy'),row('analytical',{'period_id':'period','account_id':ac['6111'],'original_amount':'100','adjusted_amount':'150','reason':'Retraitement analytique','method':'analytique'},'co','fy'),row('adjust-2',{'period_id':'period','account_id':ac['6111'],'original_amount':'200','adjusted_amount':'100','reason':'Reprise fictive','method':'comptable_debit_positif'},'co','fy')]);
        rows['core.fiscal_year'].append(row('fy25',{'label':'2025','start_date':'2025-01-01','end_date':'2025-12-31'},'co',''))
        rows['core.period'].append(row('p25',{'fiscal_year_id':'fy25','period_type':'year','label':'2025','start_date':'2025-01-01','end_date':'2025-12-31'},'co','fy25'))
        rows[op.SNAP].extend([row('postclose',{'period_id':'p25','label':'Balance postcloture fictive','revision':1},'co','fy25'),row('bad-close',{'period_id':'p25','label':'Resultat non solde','revision':2},'co','fy25')]);
        for sid,pairs in [('postclose',[(ac['5141'],'500','0'),(ac['1111'],'0','500'),(ac['7111'],'0','0')]),('bad-close',[(ac['5141'],'500','0'),(ac['1111'],'0','400'),(ac['7111'],'0','100')])]:
            for i,(aid,de,cr) in enumerate(pairs):rows[op.BAL].append(row(sid+'-'+str(i),{'snapshot_id':sid,'account_id':aid,'opening_debit':'0','opening_credit':'0','movement_debit':de,'movement_credit':cr,'closing_debit':de,'closing_credit':cr},'co','fy25'))
    raw=state();sources(raw['state']);r=a.put(url,headers=H,json={'revision':raw['revision'],'state':raw['state']});assert r.status_code==200,r.text
    for t,status in ((e,'submitted'),(a,'reviewed'),(a,'approved')):
        raw=t.get(url).json();s=raw['state'];
        for k in (op.ADJ,op.SNAP,op.BAL):
            for r in s['rows'][k]:
                if r['id']!='bal' and not r['id'].startswith('bal-'):r['status']=status
        r=t.put(url,headers=H,json={'revision':raw['revision'],'state':s});assert r.status_code==200,r.text
    def close_prior(s):
        for k,rid in (('core.fiscal_year','fy25'),('core.period','p25')):
            next(r for r in s['rows'][k] if r['id']==rid)['values']['closed']=True
    update(close_prior)
    return db,ids,cl,wid,url,adm,ac,j,approve,post,update,state,rev

def main():
 with tempfile.TemporaryDirectory() as td:
    db,ids,cl,wid,url,adm,ac,j,approve,post,update,state,rev=setup_ops(td);a,e,v,o=[cl[x] for x in ('admin','editor','viewer','outside')];base=url+'/closing-operations';ledger=url+'/accounting-ledger'
    def make(**kw):return dict(revision=rev(),kind='adjustment',source_id='adjust-1',year_id='fy',period_id='period',journal_id=j['OD'],accounting_date='2026-12-31',entry_number='REG-1',piece_reference='JUST-1',convention_reference='Convention fictive et controle Sage',adjustment_type='accrual',counterpart_account_id=ac['4411'],confirm_documented=True,confirm_no_sage_duplicate=True,**kw)
    def send(b,path='/preview',t=e,status=200):return post(t,base+path,b,status)
    assert o.get(base).status_code==404 and v.get(base).status_code==200
    for k,val in [('confirm_documented',False),('confirm_no_sage_duplicate',False),('counterpart_account_id',ac['6111']),('source_id','analytical'),('journal_id',j['VT']),('accounting_date','2027-01-01')]:send({**make(),k:val},status=422)
    send(make(),t=v,status=403);send(make(),t=o,status=404)
    req=make();p=send(req);assert p['entry']['lines'][0]['debit']=='75.5000' and p['entry']['lines'][1]['credit']=='75.5000' and not p['official_posting']
    send({**req,'preview_sha256':'0'*64},'/proposals',status=409)
    r=send({**req,'preview_sha256':p['proof']['sha256']},'/proposals');eid=r['id'];assert r['status']=='draft';send(make(),status=409)
    raw=state();m=next(x for x in raw['state']['rows'][l.ENTRY] if x['id']==eid);m[op.MARK]['source_id']='analytical';assert a.put(url,headers=H,json={'revision':raw['revision'],'state':raw['state']}).status_code==422
    assert e.put(ledger+'/entries/'+eid,headers=H,json={**p['entry'],'revision':rev()}).status_code==422
    approve(eid);assert a.get(ledger).json()['posted_count']==2
    q=send({**make(),'source_id':'adjust-2','entry_number':'REG-2','adjustment_type':'release'});assert q['entry']['lines'][0]['credit']=='100.0000' and q['entry']['lines'][1]['debit']=='100.0000'
    def opening(**kw):return {**make(),'kind':'opening','source_id':'postclose','journal_id':j['AN'],'accounting_date':'2026-01-01','entry_number':'RAN-1','adjustment_type':None,'counterpart_account_id':None,'confirm_postclosing':True,**kw}
    send(opening(source_id='bad-close'),status=422);send(opening(source_id='bal'),status=422);send(opening(confirm_postclosing=False),status=422);send(opening(accounting_date='2026-01-02'),status=422)
    req=opening();p=send(req);assert len(p['entry']['lines'])==2 and sum(float(x['debit']) for x in p['entry']['lines'])==500
    r=send({**req,'preview_sha256':p['proof']['sha256']},'/proposals');eid=r['id'];send(opening(),status=409);approve(eid);assert a.get(ledger).json()['opening_count']==1
    manual={**p['entry'],'revision':rev(),'entry_number':'RAN-DOUBLE','piece_reference':'JUST-DOUBLE'}
    post(e,ledger+'/entries',manual,422)
    annex=a.get(base+'/annex',params={'current_id':'bal','previous_id':'postclose'});assert annex.status_code==200,annex.text;d=annex.json();assert len(d['current_source']['sha256'])==64 and d['previous_source']['snapshot_id']=='postclose';by={x['account']:x for x in d['rows']};assert by['5141']['variation']=='500.0000' and by['1111']['variation'] is None
    assert o.get(base+'/annex',params={'current_id':'bal'}).status_code==404
    assert restore_copy(db,Path(td)/'ops-copy.sqlite3')['status']=='verified_isolated_candidate'
    grant(a,adm,ids['editor']);assert e.get(base).status_code==403;send(make(),status=403)
    print('PASS RC27.5: adjustment sign, source distinction, duplicate, workflow, RAN postclosing, annual variation, access, restore.')
if __name__=='__main__':main()
