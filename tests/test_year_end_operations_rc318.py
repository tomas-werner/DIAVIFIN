"""Synthetic, actual API workflow for documented allocation and total fixed-asset exit."""
import os,sys,tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tests.test_closing_review_rc274 import setup_closing
from tests.test_business_integration_rc7 import H,grant
from tests.test_records import row
from backend import annual_close as ac, asset_register as ar, accounting_ledger as l, collaboration as c
from backend.restore_copy import restore_copy

def setup_year_end(td,loss=False):
    db,ids,cl,wid,url,adm,accounts,add,approve,post,update,state,rev=setup_closing(td)
    a,e=cl['admin'],cl['editor'];ledger=url+'/accounting-ledger'
    for code,nature in [('1191','equity'),('1199','equity'),('1140','equity'),('1161','equity'),('1169','equity'),('4465','liability'),('6193','expense'),('28355','asset'),('6513','expense')]:
        post(a,ledger+'/references',dict(revision=rev(),kind='account',code=code,name='Compte fictif '+code,nature=nature))
    refs=a.get(ledger).json();acs={x['code']:x['id'] for x in refs['accounts']};j={x['code']:x['id'] for x in refs['journals']}
    def line(code,de,cr):return dict(account_id=acs[code],label='Justifie',debit=str(de),credit=str(cr))
    def entry(num,dt,lines,year='fy',period='period',journal='OD'):
        return post(e,ledger+'/entries',dict(revision=rev(),year_id=year,period_id=period,journal_id=j[journal],accounting_date=dt,piece_reference=num,entry_number=num,label=num,lines=lines))['id']
    # Source year: retain original fictive sale; a loss scenario adds expense of 1500.
    if loss:approve(entry('CHARGE','2026-10-01',[line('6111',1500,0),line('4411',0,1500)]))
    lines=[line('7111',1000,0)]
    if loss:lines += [line('6111',0,1500),line('1199',500,0)]
    else:lines += [line('1191',0,1000)]
    approve(entry('CLOT','2026-12-31',lines))
    profile=post(a,url+'/accounting-reference/profiles',dict(revision=rev(),year_id='fy',standard='CGNC',valid_from='2026-01-01',valid_until='2026-12-31',source_reference='CGNC fictif',confirm_documented=True))['id']
    def source(s):
        rows=s['rows'];rows['accounting.balance_snapshot'].append(row('postclose',{'period_id':'period','label':'Postcloture fictive','revision':2},'co','fy'))
        data=[('5141',1000,0,1000,0),('7111',1000,1000,0,0)]+([('6111',1500,1500,0,0),('4411',0,1500,0,1500),('1199',500,0,500,0)] if loss else [('1191',0,1000,0,1000)])
        for code,md,mc,cd,cc in data:rows['accounting.balance_line'].append(row('pc-'+code,{'snapshot_id':'postclose','account_id':acs[code],'opening_debit':'0','opening_credit':'0','movement_debit':str(md),'movement_credit':str(mc),'closing_debit':str(cd),'closing_credit':str(cc)},'co','fy'))
    update(source)
    for t,status in ((e,'submitted'),(a,'reviewed'),(a,'approved')):
        raw=t.get(url).json()
        for code in ('accounting.balance_snapshot','accounting.balance_line'):
            for r in raw['state']['rows'][code]:
                if r['id']=='postclose' or r['id'].startswith('pc-'):r['status']=status
        t.put(url,headers=H,json={'revision':raw['revision'],'state':raw['state']}).raise_for_status()
    b=dict(revision=rev(),snapshot_id='postclose',profile_id=profile,external_reference='Balance annuelle fictive independante',confirm_independent=True,confirm_irreversible=True,checklist={k:'Justificatif '+k for k in ac.CHECKS});p=post(a,url+'/annual-close/preview',b);assert p['eligible'],p;post(a,url+'/annual-close/commit',{**b,'preview_sha256':p['preview_sha256']})
    def nextyear(s):
        rows=s['rows'];rows['core.fiscal_year'].append(row('fy27',{'label':'2027','start_date':'2027-01-01','end_date':'2027-12-31'},'co',''));rows['core.period'].append(row('p27',{'fiscal_year_id':'fy27','period_type':'year','label':'2027','start_date':'2027-01-01','end_date':'2027-12-31'},'co','fy27'))
    update(nextyear);post(a,url+'/accounting-reference/profiles',dict(revision=rev(),year_id='fy27',standard='CGNC',valid_from='2027-01-01',valid_until='2027-12-31',source_reference='CGNC fictif 2027',confirm_documented=True))
    req=dict(revision=rev(),kind='opening',source_id='postclose',year_id='fy27',period_id='p27',journal_id=j['AN'],accounting_date='2027-01-01',entry_number='AN27',piece_reference='AN-FICTIF',convention_reference='Reference annuelle',confirm_documented=True,confirm_no_sage_duplicate=True,confirm_postclosing=True)
    p=post(e,url+'/closing-operations/preview',req);ran=post(e,url+'/closing-operations/proposals',{**req,'preview_sha256':p['proof']['sha256']})['id'];approve(ran)
    return db,ids,cl,wid,url,adm,acs,j,approve,post,update,state,rev,entry,line,ran

def common(rev,j,kind,dt,num):return dict(revision=rev(),kind=kind,year_id='fy27',period_id='p27',journal_id=j['OD'],accounting_date=dt,entry_number=num,piece_reference='PV-'+num,evidence_reference='Justificatif fictif valide',confirm_validated=True,confirm_no_duplicate=True)

def main():
 modes=(True,) if "--loss" in sys.argv else (False,) if os.environ.get("DIAVIFIN_TEST_DATABASE_URL") else (False,True)
 for loss in modes:
  with tempfile.TemporaryDirectory() as td:
    db,ids,cl,wid,url,adm,acs,j,approve,post,update,state,rev,entry,line,ran=setup_year_end(td,loss)
    a,e,v,o=[cl[x] for x in ('admin','editor','viewer','outside')];base=url+'/year-end-operations';ledger=url+'/accounting-ledger'
    dest=[{'account_id':acs['1169'],'amount':'500'}] if loss else [{'account_id':acs['1140'],'amount':'100'},{'account_id':acs['1161'],'amount':'600'},{'account_id':acs['4465'],'amount':'300'}]
    def allocation(**kw):return {**common(rev,j,'allocation','2027-06-30','AFF'), 'opening_entry_id':ran,'result_account_id':acs['1199' if loss else '1191'],'destinations':dest,**kw}
    b=allocation();assert o.get(base).status_code==404;post(v,base+'/preview',b,403);post(o,base+'/preview',b,404)
    for wrong in [{'confirm_validated':False},{'destinations':[{'account_id':acs['5141'],'amount':'1000'}]},{'destinations':[{'account_id':dest[0]['account_id'],'amount':'1'}]},{'opening_entry_id':'absent'},{'result_account_id':acs['1191' if loss else '1199']}]:post(e,base+'/preview',{**b,**wrong},422)
    p=post(e,base+'/preview',b);assert p['proof']['summary']['result']==('-500.0000' if loss else '1000.0000');assert p['entry']['lines'][0]['credit' if loss else 'debit']==('500.0000' if loss else '1000.0000');assert p['official_posting'] is False
    post(e,base+'/proposals',{'request':b,'preview_sha256':'0'*64},409)
    r=post(e,base+'/proposals',{'request':b,'preview_sha256':p['preview_sha256']});eid=r['id'];assert r['status']=='draft';post(e,base+'/preview',allocation(),409)
    # A new manual result movement makes the proposal stale; retirement frees scope.
    if not loss:
        conflict=entry('CONFLIT','2027-02-01',[line('1191',10,0),line('1161',0,10)],'fy27','p27')
        post(e,ledger+'/entries/'+eid+'/action',dict(revision=rev(),action='submit'),409)
        post(e,ledger+'/entries/'+conflict+'/action',dict(revision=rev(),action='retire'))
    approve(eid)
    assert next(x for x in a.get(base).json()['proposals'] if x['id']==eid)['status']=='approved'
    # Source reversal must not invalidate an active allocation.
    post(e,ledger+'/entries/'+ran+'/reverse',dict(revision=rev(),year_id='fy27',period_id='p27',journal_id=j['OD'],accounting_date='2027-07-01',entry_number='REV-RAN',piece_reference='REF',label='Test'),409)
    if not loss:
        # Unique asset, actual acquisition and two full months of approved postings.
        values=dict(asset_code='MAT-UNIQUE',name='Materiel fictif',category='Informatique',account_id=acs['2355'],acquisition_date='2027-01-03',commissioning_date='2027-01-15',acquisition_cost='1200',residual_value='0',useful_life_months=12,depreciation_method='linear_monthly',opening_accumulated_depreciation='0',opening_impairment='0')
        update(lambda s:s['rows'].setdefault(ar.ASSET,[]).append(row('asset318',values,'co','')))
        def transition(form,id):
            for t,st in ((e,'submitted'),(a,'reviewed'),(a,'approved')):
                raw=t.get(url).json();r=next(x for x in raw['state']['rows'][form] if x['id']==id);r['status']=st;t.put(url,headers=H,json={'revision':raw['revision'],'state':raw['state']}).raise_for_status()
        transition(ar.ASSET,'asset318');purchase=entry('ACQ','2027-01-03',[line('2355',1200,0),line('4411',0,1200)],'fy27','p27');approve(purchase)
        for month in ('2027-01','2027-02'):
            b=dict(revision=rev(),asset_id='asset318',month=month,year_id='fy27',period_id='p27',journal_id=j['OD'],expense_account_id=acs['6193'],accumulated_account_id=acs['28355'],entry_number='D'+month,piece_reference='PLAN',convention_reference='Mois entier fictif',confirm_full_month=True,confirm_no_duplicate=True,confirm_previous_months=True)
            p=post(e,url+'/asset-register/preview',b);depr=post(e,url+'/asset-register/proposals',{**b,'preview_sha256':p['proof']['sha256']})['id'];approve(depr)
        update(lambda s:s['rows'].setdefault(ar.MOVEMENT,[]).append(row('cession318',dict(asset_id='asset318',period_id='p27',movement_date='2027-02-28',movement_type='disposal',amount='1200',sale_proceeds='850',reason='Vente fictive HT'), 'co','fy27')));transition(ar.MOVEMENT,'cession318')
        def disposal(**kw):return {**common(rev,j,'disposal','2027-02-28','SORTIE'), 'movement_id':'cession318','acquisition_entry_id':purchase,'accumulated_account_id':acs['28355'],'nbv_account_id':acs['6513'],'confirm_exclusive_accounts':True,'confirm_full_month':True,'confirm_proceeds_ex_tax':True,**kw}
        b=disposal();post(e,base+'/preview',{**b,'confirm_full_month':False},422);post(e,base+'/preview',{**b,'nbv_account_id':acs['5141']},422);post(e,base+'/preview',{**b,'acquisition_entry_id':ran},422)
        p=post(e,base+'/preview',b);assert p['proof']['summary']['nbv']=='1000.0000' and p['proof']['summary']['depreciation']=='200.0000' and p['proof']['summary']['documentary_difference_before_cost_tax']=='-150.0000' and not p['proof']['summary']['sale_entry_included'];assert len(p['entry']['lines'])==3
        disp=post(e,base+'/proposals',{'request':b,'preview_sha256':p['preview_sha256']})['id'];approve(disp)
        post(e,base+'/preview',disposal(),409)
        post(e,ledger+'/entries/'+purchase+'/reverse',dict(revision=rev(),year_id='fy27',period_id='p27',journal_id=j['OD'],accounting_date='2027-07-01',entry_number='REV-ACQ',piece_reference='REF',label='Test'),409)
    if not os.environ.get('DIAVIFIN_TEST_DATABASE_URL'):assert restore_copy(db,Path(td)/'copy.sqlite3')['status']=='verified_isolated_candidate'
    else:print('SKIP SQLite-only restoration in PostgreSQL profile')
    grant(a,adm,ids['editor']);assert e.get(base).status_code==403
    c.engine().dispose();c._engine=None
 print('PASS RC31.8: profit and loss allocation, exact sealed RAN, approvals, duplicate and conflict rejection, acquisition/depreciation-based disposal, source reversal protection, restore and permissions.')
if __name__=='__main__':main()
