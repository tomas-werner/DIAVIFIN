"""Synthetic annual lock API, exact six-column matching, controlled RAN and restore."""
import os,sys,tempfile,copy
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tests.test_closing_review_rc274 import setup_closing
from tests.test_business_integration_rc7 import H,grant
from tests.test_records import row
from backend import annual_close as ac, collaboration as c
from backend.restore_copy import restore_copy

def main():
 with tempfile.TemporaryDirectory() as td:
    db,ids,clients,wid,url,adm,accounts,add,approve,post,update,state,rev=setup_closing(td)
    a,e,v,o=[clients[n] for n in ('admin','editor','viewer','outside')];base=url+'/annual-close';ledger=url+'/accounting-ledger'
    profile=post(a,url+'/accounting-reference/profiles',dict(revision=rev(),year_id='fy',standard='CGNC',valid_from='2026-01-01',valid_until='2026-12-31',source_reference='CGNC fictif de recette',confirm_documented=True))['id']
    def body(sid='bal',**kw):return {**dict(revision=rev(),snapshot_id=sid,profile_id=profile,external_reference='Balance annuelle independante fictive',confirm_independent=True,confirm_irreversible=True,checklist={k:'Justificatif fictif '+k for k in ac.CHECKS}),**kw}
    p=post(a,base+'/preview',body());assert not p['eligible'] and any('non solde' in x for x in p['issues'])
    post(a,ledger+'/references',dict(revision=rev(),kind='account',code='1191',name='Compte de resultat fictif',nature='equity'))
    data=a.get(ledger).json();result=next(x['id'] for x in data['accounts'] if x['code']=='1191');journals={x['code']:x['id'] for x in data['journals']}
    close_body=dict(revision=rev(),year_id='fy',period_id='period',journal_id=journals['OD'],accounting_date='2026-12-31',piece_reference='CLOT-FICTIVE',entry_number='CLOT-FICTIVE',label='Cloture fictive documentee',lines=[dict(account_id=accounts['7111'],label='Solde',debit='1000',credit='0'),dict(account_id=result,label='Resultat',debit='0',credit='1000')])
    eid=post(e,ledger+'/entries',close_body)['id'];p=post(a,base+'/preview',body());assert p['pending']==1 and not p['eligible'];approve(eid)
    def source(s):
        rows=s['rows'];rows['accounting.balance_snapshot'].append(row('postclose',{'period_id':'period','label':'Postcloture fictive','revision':2},'co','fy'))
        for name,aid,md,mc,cd,cc in [('cash',accounts['5141'],'1000','0','1000','0'),('sales',accounts['7111'],'1000','1000','0','0'),('result',result,'0','1000','0','1000')]:
            rows['accounting.balance_line'].append(row('pc-'+name,{'snapshot_id':'postclose','account_id':aid,'opening_debit':'0','opening_credit':'0','movement_debit':md,'movement_credit':mc,'closing_debit':cd,'closing_credit':cc},'co','fy'))
    update(source)
    for t,status in ((e,'submitted'),(a,'reviewed'),(a,'approved')):
        raw=t.get(url).json()
        for code in ('accounting.balance_snapshot','accounting.balance_line'):
            for r in raw['state']['rows'][code]:
                if r['id']=='postclose' or r['id'].startswith('pc-'):r['status']=status
        t.put(url,headers=H,json={'revision':raw['revision'],'state':raw['state']}).raise_for_status()
    b=body('postclose');p=post(a,base+'/preview',b);assert p['eligible'] and p['posted']==2 and all(r['state']=='match' for r in p['rows']),p
    assert not post(a,base+'/preview',{**b,'checklist':{}})['eligible']
    post(a,base+'/commit',{**b,'preview_sha256':'0'*64},409)
    post(e,base+'/commit',{**b,'preview_sha256':p['preview_sha256']},403)
    post(v,base+'/commit',{**b,'preview_sha256':p['preview_sha256']},403)
    assert o.get(base).status_code==404
    # A pending operation in the year blocks the certificate, even if then retired.
    extra=add('VENTE-TARDIVE','2026-11-01','50');post(a,base+'/commit',{**b,'preview_sha256':p['preview_sha256']},409)
    assert not post(a,base+'/preview',body('postclose'))['eligible']
    post(e,ledger+'/entries/'+extra+'/action',dict(revision=rev(),action='retire'))
    b=body('postclose');p=post(a,base+'/preview',b);assert p['eligible'];commit=post(a,base+'/commit',{**b,'preview_sha256':p['preview_sha256']});assert commit['journal_locked'] and not commit['official_closure']
    assert len(a.get(base).json()['locks'])==1
    post(a,url+'/accounting-reference/profiles',dict(revision=rev(),year_id='fy',standard='CGNC',valid_from='2026-01-01',valid_until='2026-12-31',source_reference='Modification interdite fictive',confirm_documented=True),409)
    p=post(a,base+'/preview',body('postclose'));assert not p['eligible']
    post(e,ledger+'/entries',{**close_body,'revision':rev(),'entry_number':'NEW'},409)
    raw=state();m=next(r for r in raw['state']['rows']['imports.batch'] if r['id']==commit['receipt_id']);m['values']['target_code']='other'
    assert a.put(url,headers=H,json={'revision':raw['revision'],'state':raw['state']}).status_code==409
    # A new balance line cannot be appended to the sealed reference.
    raw=state();raw['state']['rows']['accounting.balance_line'].append(row('forged',{'snapshot_id':'postclose','account_id':accounts['1111'],'opening_debit':'0','opening_credit':'0','movement_debit':'0','movement_credit':'0','closing_debit':'0','closing_credit':'0'},'co','fy'))
    assert a.put(url,headers=H,json={'revision':raw['revision'],'state':raw['state']}).status_code in (409,422)
    # Next-year operation remains permitted; RAN uses exactly the sealed snapshot.
    def nextyear(s):
        rows=s['rows'];rows['core.fiscal_year'].append(row('fy27',{'label':'2027','start_date':'2027-01-01','end_date':'2027-12-31'},'co',''));rows['core.period'].append(row('p27',{'fiscal_year_id':'fy27','period_type':'year','label':'2027','start_date':'2027-01-01','end_date':'2027-12-31'},'co','fy27'))
    update(nextyear)
    req=dict(revision=rev(),kind='opening',source_id='postclose',year_id='fy27',period_id='p27',journal_id=journals['AN'],accounting_date='2027-01-01',entry_number='AN27',piece_reference='AN-FICTIF',convention_reference='Reference annuelle fictive',confirm_documented=True,confirm_no_sage_duplicate=True,confirm_postclosing=True)
    ran=post(e,url+'/closing-operations/preview',req);assert len(ran['entry']['lines'])==2
    draft=post(e,url+'/closing-operations/proposals',{**req,'preview_sha256':ran['proof']['sha256']});approve(draft['id'])
    if not os.environ.get('DIAVIFIN_TEST_DATABASE_URL'):
        assert restore_copy(db,Path(td)/'annual-copy.sqlite3')['status']=='verified_isolated_candidate'
    else:print('SKIP SQLite-only restoration in PostgreSQL profile')
    grant(a,adm,ids['editor']);assert e.get(base).status_code==403;post(e,base+'/preview',body('postclose'),403)
    print('PASS RC31.3 annual six-column reconciliation, pending and stale rejection, independent lock, immutability, next-year RAN and restoration.')
if __name__=='__main__':main()
