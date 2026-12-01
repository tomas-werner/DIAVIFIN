"""Synthetic API workflow, first documented partial disposal, no sale posting."""
import os, sys, tempfile
from pathlib import Path
from decimal import Decimal
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tests.test_year_end_operations_rc318 import setup_year_end, common
from tests.test_business_integration_rc7 import H, grant
from tests.test_records import row
from backend import asset_register as ar, collaboration as c, accounting_ledger as l
from backend.restore_copy import restore_copy


def setup_partial(td, gross_removed='480', proceeds='420', cost='1200', residual='0'):
    ctx=setup_year_end(td)
    db,ids,cl,wid,url,adm,acs,j,approve,post,update,state,rev,entry,line,ran=ctx
    a,e=cl['admin'],cl['editor']
    values=dict(asset_code='MAT-PART',name='Materiel fictif divisible',category='Informatique',account_id=acs['2355'],acquisition_date='2027-01-03',commissioning_date='2027-01-15',acquisition_cost=cost,residual_value=residual,useful_life_months=12,depreciation_method='linear_monthly',opening_accumulated_depreciation='0',opening_impairment='0')
    update(lambda s:s['rows'].setdefault(ar.ASSET,[]).append(row('asset322d',values,'co','')))
    def transition(form,rid):
        for t,st in ((e,'submitted'),(a,'reviewed'),(a,'approved')):
            raw=t.get(url).json();r=next(x for x in raw['state']['rows'][form] if x['id']==rid);r['status']=st;t.put(url,headers=H,json={'revision':raw['revision'],'state':raw['state']}).raise_for_status()
    transition(ar.ASSET,'asset322d')
    purchase=entry('ACQ-PART','2027-01-03',[line('2355',cost,0),line('4411',0,cost)],'fy27','p27');approve(purchase)
    for month in ('2027-01','2027-02'):
        b=dict(revision=rev(),asset_id='asset322d',month=month,year_id='fy27',period_id='p27',journal_id=j['OD'],expense_account_id=acs['6193'],accumulated_account_id=acs['28355'],entry_number='PART-D'+month,piece_reference='PLAN',convention_reference='Mois entier fictif',confirm_full_month=True,confirm_no_duplicate=True,confirm_previous_months=True)
        p=post(e,url+'/asset-register/preview',b);approve(post(e,url+'/asset-register/proposals',{**b,'preview_sha256':p['proof']['sha256']})['id'])
    update(lambda s:s['rows'].setdefault(ar.MOVEMENT,[]).append(row('cession322d',dict(asset_id='asset322d',period_id='p27',movement_date='2027-02-28',movement_type='disposal',amount=gross_removed,sale_proceeds=proceeds,reason='Vente partielle fictive HT'), 'co','fy27')));transition(ar.MOVEMENT,'cession322d')
    def request(**kw):
        return {**common(rev,j,'partial_disposal','2027-02-28','PART-SORTIE'), 'movement_id':'cession322d','acquisition_entry_id':purchase,'accumulated_account_id':acs['28355'],'nbv_account_id':acs['6513'],'confirm_exclusive_accounts':True,'confirm_full_month':True,'confirm_proceeds_ex_tax':True,'disposed_depreciation':'80','allocation_reference':'Fiche composant fictive 80 MAD','confirm_remaining_register_review':True,**kw}
    return ctx,request,purchase


def main():
    with tempfile.TemporaryDirectory() as td:
        ctx,request,purchase=setup_partial(td)
        db,ids,cl,wid,url,adm,acs,j,approve,post,update,state,rev,entry,line,ran=ctx
        a,e,v,o=[cl[x] for x in ('admin','editor','viewer','outside')];base=url+'/year-end-operations';ledger=url+'/accounting-ledger'
        b=request();initial=rev()
        post(v,base+'/preview',b,403);post(o,base+'/preview',b,404)
        for wrong in ({'confirm_remaining_register_review':False},{'allocation_reference':' '},{'disposed_depreciation':'201'},{'disposed_depreciation':'-1'},{'disposed_depreciation':'80.001'},{'movement_id':'absent'},{'nbv_account_id':acs['5141']},{'acquisition_entry_id':ran},{'confirm_full_month':False}):
            post(e,base+'/preview',{**b,**wrong},422)
        total={k:v for k,v in b.items() if k not in ('disposed_depreciation','allocation_reference','confirm_remaining_register_review')};total['kind']='disposal';post(e,base+'/preview',total,422)
        # Exact cent values, no mutation on preview; no automatic sale posting.
        p=post(e,base+'/preview',b);q=p['proof']['summary'];assert q['gross']=='480.0000' and q['depreciation']=='80.0000' and q['nbv']=='400.0000' and q['remaining_gross']=='720.0000' and q['remaining_depreciation']=='120.0000' and q['remaining_nbv']=='600.0000' and q['documentary_difference_before_cost_tax']=='20.0000' and not q['sale_entry_included'];assert q['remaining_schedule_requires_manual_review'] and not p['official_posting']
        assert rev()==initial
        assert [(x['account_id'],Decimal(x['debit']),Decimal(x['credit'])) for x in p['entry']['lines']]==[(acs['28355'],Decimal('80'),Decimal('0')),(acs['6513'],Decimal('400'),Decimal('0')),(acs['2355'],Decimal('0'),Decimal('480'))]
        # Zero allocated depreciation is permitted only if both carrying amounts remain non-negative.
        z=post(e,base+'/preview',request(disposed_depreciation='0'));assert len(z['entry']['lines'])==2 and z['proof']['summary']['remaining_nbv']=='520.0000'
        post(e,base+'/proposals',{'request':b,'preview_sha256':'0'*64},409)
        post(e,base+'/proposals',{'request':request(disposed_depreciation='81'),'preview_sha256':p['preview_sha256']},409)
        disp=post(e,base+'/proposals',{'request':b,'preview_sha256':p['preview_sha256']})['id'];post(e,base+'/preview',request(),409)
        # A new active movement on the exclusive gross account invalidates a draft.
        conflict=entry('PART-CONFLIT','2027-02-20',[line('2355',1,0),line('4411',0,1)],'fy27','p27')
        post(e,ledger+'/entries/'+disp+'/action',dict(revision=rev(),action='submit'),409)
        post(e,ledger+'/entries/'+conflict+'/action',dict(revision=rev(),action='retire'))
        approve(disp)
        post(e,ledger+'/entries/'+purchase+'/reverse',dict(revision=rev(),year_id='fy27',period_id='p27',journal_id=j['OD'],accounting_date='2027-07-01',entry_number='PART-REV-ACQ',piece_reference='REF',label='Test'),409)
        data=e.get(url+'/asset-register/asset322d/schedule').json();assert not data['asset']['proposal_eligible'];assert data['asset']['movement_count']==1;assert data['asset']['exit_proposals'][0]['summary']['remaining_nbv']=='600.0000' and data['asset']['exit_proposals'][0]['status']=='approved'
        assert next(x for x in a.get(base).json()['proposals'] if x['id']==disp)['status']=='approved'
        if not os.environ.get('DIAVIFIN_TEST_DATABASE_URL'):assert restore_copy(db,Path(td)/'copy.sqlite3')['status']=='verified_isolated_candidate'
        else:print('SKIP SQLite-only restoration in PostgreSQL profile')
        grant(a,adm,ids['editor']);assert e.get(base).status_code==403
        c.engine().dispose();c._engine=None
    if not os.environ.get('DIAVIFIN_TEST_DATABASE_URL'):
        # A large partial exit cannot leave more accumulated depreciation than gross remaining.
        with tempfile.TemporaryDirectory() as td:
            ctx,request,_=setup_partial(td,gross_removed='1150')
            _,_,cl,_,url,_,_,_,_,post,*_=ctx
            post(cl['editor'],url+'/year-end-operations/preview',request(disposed_depreciation='149.99'),422)
            p=post(cl['editor'],url+'/year-end-operations/preview',request(disposed_depreciation='150'));assert p['proof']['summary']['remaining_nbv']=='0.0000'
            c.engine().dispose();c._engine=None
        with tempfile.TemporaryDirectory() as td:
            ctx,request,_=setup_partial(td,residual='120')
            _,_,cl,_,url,_,_,_,_,post,*_=ctx
            post(cl['editor'],url+'/year-end-operations/preview',request(),422)
            c.engine().dispose();c._engine=None
    else:print('SKIP additional isolated SQLite fixture variants in PostgreSQL profile')
    print('PASS RC32.2D: documented partial disposal, exact remaining balances, invalid allocations, preview integrity, concurrent source conflict, approval, source reversal, blocked schedule, isolation and restore.')
if __name__=='__main__':main()
