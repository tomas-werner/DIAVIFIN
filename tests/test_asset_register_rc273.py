"""Synthetic fixed assets, exact rounding, lineage, workflow, and negative tests."""
import tempfile,sys,copy
from datetime import date
from decimal import Decimal
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tests.test_business_cycle_rc16 import fixture,H,grant
from tests.test_records import row
from backend import asset_register as ar,accounting_ledger as l
from backend.restore_copy import restore_copy

def setup_assets(td):
    db,ids,clients,wid,url,adm,_=fixture(td);a,e=clients['admin'],clients['editor'];ledger=url+'/accounting-ledger'
    def rev():return a.get(ledger).json()['revision']
    a.post(ledger+'/references',headers=H,json={'revision':rev(),'kind':'starter'}).raise_for_status()
    for code,name,nature in [('6193','Dotations fictives','expense'),('28355','Amortissement matériel fictif','asset')]:
        a.post(ledger+'/references',headers=H,json={'revision':rev(),'kind':'account','code':code,'name':name,'nature':nature}).raise_for_status()
    d=a.get(ledger).json();ac={r['code']:r['id'] for r in d['accounts']};j={r['code']:r['id'] for r in d['journals']}
    raw=e.get(url).json();state=raw['state'];values={'asset_code':'MAT-001','name':'Matériel fictif','category':'Informatique','account_id':ac['2355'],'acquisition_date':'2026-01-03','commissioning_date':'2026-01-15','acquisition_cost':'1000.00','residual_value':'100.00','useful_life_months':7,'depreciation_method':'linear_monthly','opening_accumulated_depreciation':'0','opening_impairment':'0'}
    state['rows'][ar.ASSET]=[row('asset-good',values,'co',''),row('asset-land',{**values,'asset_code':'LAND','account_id':ac['2311']},'co',''),row('asset-opening',{**values,'asset_code':'OLD','opening_accumulated_depreciation':'100'},'co',''),row('asset-missing',{**values,'asset_code':'MISSING','opening_impairment':None},'co',''),row('asset-moved',{**values,'asset_code':'MOVE'},'co','')]
    state['rows'][ar.MOVEMENT]=[row('move-one',{'asset_id':'asset-moved','period_id':'period','movement_date':'2026-02-01','movement_type':'impairment','amount':'100','reason':'Justification fictive'},'co','fy')]
    e.put(url,headers=H,json={'revision':raw['revision'],'state':state}).raise_for_status()
    for client,status in [(e,'submitted'),(a,'reviewed'),(a,'approved')]:
        raw=client.get(url).json();rs=raw['state']['rows'][ar.ASSET]
        for r in rs:r['status']=status
        client.patch(url+'/records',headers=H,json={'base_revision':raw['revision'],'changes':[{'form_code':ar.ASSET,'record':r,'expected_revision':raw['row_revisions'][r['id']]} for r in rs]}).raise_for_status()
    return db,ids,clients,wid,url,adm,ac,j

def main():
    # Full term, exact cumulative cents, including leap month and year transition.
    s=ar.schedule(Decimal('1000'),Decimal('100'),date(2025,12,15),7)
    assert sum(Decimal(x['amount']) for x in s)==Decimal('900') and s[-1]['theoretical_nbv']=='100.0000' and s[0]['amount']=='128.5700'
    assert ar.schedule(Decimal('10'),Decimal('0'),date(2028,2,2),1)[0]['end']=='2028-02-29'
    assert sum(Decimal(x['amount']) for x in ar.schedule(Decimal('0.01'),Decimal('0'),date(2026,1,1),12))==Decimal('.01')
    for months in (0,-1,601,1.5,True):
        try:ar.schedule(Decimal('100'),Decimal('0'),date(2026,1,1),months)
        except ValueError:pass
        else:raise AssertionError(months)
    with tempfile.TemporaryDirectory() as td:
        db,ids,cl,wid,url,adm,ac,j=setup_assets(td);a,e,v,o=[cl[x] for x in ('admin','editor','viewer','outside')];base=url+'/asset-register';ledger=url+'/accounting-ledger'
        def get(client=a):r=client.get(base);r.raise_for_status();return r.json()
        def post(path,b,client=e,status=200):
            r=client.post(base+path,headers=H,json=b);assert r.status_code==status,(r.status_code,r.text);return r.json()
        def make(**kw):return {'revision':get()['revision'],'asset_id':'asset-good','month':'2026-01','year_id':'fy','period_id':'period','journal_id':j['OD'],'expense_account_id':ac['6193'],'accumulated_account_id':ac['28355'],'entry_number':'D-01','piece_reference':'PLAN-FICTIF','convention_reference':'Convention fictive validée pour recette','confirm_full_month':True,'confirm_no_duplicate':True,'confirm_previous_months':True,**kw}
        assert o.get(base).status_code==404 and v.get(base).status_code==200
        d=get();m={r['id']:r for r in d['assets']};assert m['asset-good']['proposal_eligible'] and not any(m[k]['proposal_eligible'] for k in ('asset-land','asset-opening','asset-missing','asset-moved'))
        sched=v.get(base+'/asset-good/schedule').json();assert len(sched['schedule'])==7 and sched['schedule'][-1]['accumulated']=='900.0000'
        assert o.get(base+'/asset-good/schedule').status_code==404 and a.get(base+'/not-in-company/schedule').status_code==422
        assert a.get(base+'/asset-moved/schedule').json()['movements'][0]['type']=='impairment'
        assert 'Mouvement non approuvé' in d['movement_review'][0]['issues']
        # Orphan, wrong date and missing sale proceeds must remain visible.
        from backend import collaboration as c
        rr=c.record_map(a.get(url).json()['state']);rr['orphan']=(ar.MOVEMENT,row('orphan',{'asset_id':'missing','period_id':'period','movement_date':'2027-01-01','movement_type':'disposal','amount':'10'},'co','fy'));orphan=next(x for x in ar.movement_review(rr,'co') if x['id']=='orphan');assert {'Immobilisation absente ou hors société','Mouvement hors dates de période','Prix de cession non documenté'}<=set(orphan['issues'])
        req=make();post('/preview',req,v,403);post('/preview',req,o,404)
        for wrong in [{'confirm_full_month':False},{'confirm_no_duplicate':False},{'confirm_previous_months':False},{'convention_reference':''},{'asset_id':'asset-land'},{'asset_id':'asset-opening'},{'asset_id':'asset-missing'},{'asset_id':'asset-moved'},{'month':'2025-12'},{'month':'2026-08'},{'period_id':'missing'},{'journal_id':j['BQ']},{'expense_account_id':ac['6111']},{'accumulated_account_id':ac['5141']}]:post('/preview',{**req,**wrong},status=422)
        p=post('/preview',req);assert p['proof']['amount']=='128.5700' and p['entry']['accounting_date']=='2026-01-31' and p['entry']['lines'][0]['debit']=='128.5700' and p['entry']['lines'][1]['credit']=='128.5700';assert get()['revision']==req['revision']
        post('/proposals',{**req,'preview_sha256':'0'*64},status=409)
        r=post('/proposals',{**req,'preview_sha256':p['proof']['sha256']});eid=r['id'];assert r['status']=='draft' and not r['official_posting'] and a.get(ledger).json()['posted_count']==0
        post('/preview',make(),status=409);post('/preview',make(month='2026-02',entry_number='D-02'),status=422)
        raw=a.get(url).json();state=raw['state'];r=next(x for x in state['rows'][l.ENTRY] if x['id']==eid);r[ar.MARK]['month']='2026-02';assert a.put(url,headers=H,json={'revision':raw['revision'],'state':state}).status_code==422
        assert e.put(ledger+'/entries/'+eid,headers=H,json={**p['entry'],'revision':get()['revision']}).status_code==422
        def action(t,stage,status=200):
            r=t.post(ledger+'/entries/'+eid+'/action',headers=H,json={'revision':get()['revision'],'action':stage});assert r.status_code==status,(r.status_code,r.text)
        action(e,'submit');action(e,'review',403);action(a,'review');action(a,'approve');assert a.get(ledger).json()['posted_count']==1
        assert a.get(ledger).json()['items'][0]['asset_proposal']['asset_id']=='asset-good'
        req2=make(month='2026-02',entry_number='D-02');p2=post('/preview',req2);eid=post('/proposals',{**req2,'preview_sha256':p2['proof']['sha256']})['id']
        # A newly documented movement blocks a not-yet-approved dotation. Earlier approved history remains readable.
        raw=e.get(url).json();state=raw['state'];state['rows'][ar.MOVEMENT].append(row('new-move',{'asset_id':'asset-good','period_id':'period','movement_date':'2026-02-01','movement_type':'impairment','amount':'10'},'co','fy'));e.put(url,headers=H,json={'revision':raw['revision'],'state':state}).raise_for_status()
        action(e,'submit',422);action(e,'retire');assert not next(x for x in get()['assets'] if x['id']=='asset-good')['proposal_eligible']
        assert restore_copy(db,Path(td)/'asset-copy.sqlite3')['status']=='verified_isolated_candidate'
        grant(a,adm,ids['editor']);assert e.get(base).status_code==403;post('/preview',make(),status=403)
    print('PASS RC27.3: exact cent schedule, leap month, eligibility, scope, source proof, duplicate and pending month rejection, workflow, stale movements, restore and permissions.')
if __name__=='__main__':main()
