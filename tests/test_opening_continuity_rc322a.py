"""Synthetic RC32.2A annual opening continuity and access tests."""
import copy,sys,tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tests.test_closing_review_rc274 import setup_closing
from tests.test_business_integration_rc7 import H,grant
from tests.test_records import row
from backend import annual_close as ac, collaboration as c, opening_continuity as oc


def setup_locked(td):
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
    return db,ids,clients,wid,url,adm,accounts,approve,post,update,state,rev,journals,result,req


def main():
 with tempfile.TemporaryDirectory() as td:
    db,ids,clients,wid,url,adm,accounts,approve,post,update,state,rev,journals,result,req=setup_locked(td)
    a,e,v,o=[clients[n] for n in ('admin','editor','viewer','outside')];base=url+'/annual-close/continuity';ledger=url+'/accounting-ledger'
    def read(client=a,status=200,**kw):
        r=client.get(base,params={**dict(revision=rev(),prior_year_id='fy',next_year_id='fy27'),**kw});assert r.status_code==status,(r.status_code,r.text);return r.json()
    initial=read();assert not initial['concordant'] and {x['state'] for x in initial['rows']}=={'missing'} and all(x['opening_net'] is None for x in initial['rows'])
    read(o,404);read(a,422,next_year_id='fy');read(a,422,next_year_id='nonexistent');read(a,409,revision=rev()-1)
    ran=post(e,url+'/closing-operations/preview',req);draft=post(e,url+'/closing-operations/proposals',{**req,'preview_sha256':ran['proof']['sha256']})
    pending=read();assert not pending['concordant'] and pending['pending_opening_count']==1 and pending['approved_opening_count']==0
    approve(draft['id']);good=read();assert good['concordant'] and good['approved_opening_count']==1 and all(x['state']=='match' and x['gap']=='0.0000' for x in good['rows']);assert not good['official_closure'] and not good['posting_authorized'];assert read(v)==good
    assert read()==good and len(good['comparison_sha256'])==64
    # An ordinary current-year movement is not an opening.
    b=dict(revision=rev(),year_id='fy27',period_id='p27',journal_id=journals['OD'],accounting_date='2027-02-01',piece_reference='MOUV',entry_number='MOUV',label='Mouvement ordinaire',lines=[dict(account_id=accounts['5141'],label='Banque',debit='25',credit='0'),dict(account_id=accounts['7111'],label='Vente',debit='0',credit='25')]);ordinary=post(e,ledger+'/entries',b);approve(ordinary['id']);assert read()['concordant']
    # An additional AN is blocked by the existing RAN reservation; separately
    # exercise the new reader on an isolated balanced but incorrect manual opening.
    b.update(revision=rev(),journal_id=journals['AN'],accounting_date='2027-01-01',entry_number='ANERR',piece_reference='ANERR',lines=[dict(account_id=accounts['5141'],label='Banque',debit='50',credit='0'),dict(account_id=accounts['1111'],label='Capital',debit='0',credit='50')]);post(e,ledger+'/entries',b,422)
    altered=copy.deepcopy(state()['state']);from backend import accounting_ledger as l
    new=l.build_entry(altered,c.record_map(altered),'co',l.EntryInput(**b));new['status']='approved';new['values']['posting_state']='posted'
    for line in altered['rows'][l.LINE]:
        if l.val(line,'entry_id')==new['id']:line['status']='approved'
    bad=oc.report(altered,'co','fy','fy27');by={x['code']:x for x in bad['rows']};assert not bad['concordant'] and by['5141']['gap']=='50.0000' and by['1111']['state']=='unreferenced' and by['1111']['previous_closing'] is None
    # An outside-journal reversal of the genuine opening is flagged, not ignored.
    reverse=dict(revision=rev(),year_id='fy27',period_id='p27',journal_id=journals['OD'],accounting_date='2027-02-02',piece_reference='REVAN',entry_number='REVAN',label='Contrepassation hors AN');r=post(e,ledger+'/entries/'+draft['id']+'/reverse',reverse);approve(r['id']);assert read()['cross_journal_reversal_count']==1
    # Direct test on copies: tampered seal, ambiguous calendar and missing source lock.
    from fastapi import HTTPException
    raw=state()['state'];broken=copy.deepcopy(raw);next(x for x in broken['rows']['accounting.balance_line'] if x['id']=='pc-cash')['values']['closing_debit']='999'
    try:oc.report(broken,'co','fy','fy27');raise AssertionError('tampered seal accepted')
    except HTTPException as exc:assert exc.status_code==409
    broken=copy.deepcopy(raw);broken['rows']['core.fiscal_year'].append(row('overlap',{'label':'Chevauchement','start_date':'2027-06-01','end_date':'2028-06-01'},'co',''))
    try:oc.report(broken,'co','fy','fy27');raise AssertionError('overlap accepted')
    except HTTPException as exc:assert exc.status_code==409
    broken=copy.deepcopy(raw);broken['rows']['imports.batch']=[x for x in broken['rows']['imports.batch'] if x['values'].get('target_code')!=ac.TARGET]
    try:oc.report(broken,'co','fy','fy27');raise AssertionError('unsealed reference accepted')
    except HTTPException as exc:assert exc.status_code==409
    grant(a,adm,ids['editor']);read(e,403)
    print('PASS RC32.2A: sealed prior, pending and approved openings, ordinary movements excluded, account discrepancies, missing accounts, outside-journal reversal, stale revision, access, tampering and overlap rejected.')
if __name__=='__main__':main()
