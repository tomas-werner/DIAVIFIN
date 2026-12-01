"""RC32.2A: read-only control of sealed N-1 closing against approved N openings.
Pilot only, MAD. No posting, automatic adjustment, statutory certification or closure.
"""
from collections import defaultdict
from datetime import timedelta
from decimal import Decimal
import re
from . import accounting_ledger as l, statement_builder as s, collaboration as c


def report(state, cid, prior_id, next_id):
    from . import annual_close as ac
    from .accounting_reference import require_general_model
    rec = c.record_map(state)
    prior = l.row(l.FY, rec, prior_id, cid)
    successor = l.row(l.FY, rec, next_id, cid)
    start, end, ns, ne = [l.iso(l.val(r, k)) for r, k in ((prior,'start_date'),(prior,'end_date'),(successor,'start_date'),(successor,'end_date'))]
    if not all((start,end,ns,ne)) or not start <= end < ns <= ne or (ns-end) != timedelta(days=1):
        l.fail('Deux exercices consecutifs, sans chevauchement, sont requis.')
    # Do not select one of several overlapping fiscal calendars implicitly.
    for code, r in rec.values():
        if code != l.FY or not l.active(r) or r.get('company') != cid or r['id'] in (prior_id,next_id):
            continue
        a,b = l.iso(l.val(r,'start_date')),l.iso(l.val(r,'end_date'))
        if not a or not b or a>b or (a<=ne and b>=start):
            l.fail('Calendrier fiscal ambigu ou chevauchant.',409)
    require_general_model(rec,cid,next_id,ns,ne)
    locks=ac.locks(rec,cid,prior_id)
    if len(locks)!=1:
        l.fail('Un verrou annuel RC31.3 unique de N-1 est requis.',409)
    ac.verify_receipts(rec)
    receipt=locks[0]
    snap,co,fy,p,ps,pe,ys,ye,cur,source_lines,accounts=s.context(state,receipt['snapshot_id'])
    if co['id']!=cid or fy['id']!=prior_id or cur!='MAD' or ps!=ys or pe!=ye or snap['status']!='approved' or any(r['status']!='approved' for r in source_lines):
        l.fail('Balance annuelle scellee et approuvee en MAD requise.',409)
    amounts,errors=s.check_balance(source_lines)
    if errors:l.fail('Balance scellee incoherente.',409)
    expected={}
    for aid,x in amounts.items():
        code=l.val(accounts[aid],'code')
        if not isinstance(code,str) or not re.fullmatch(r'[1-8][0-9]{3,15}',code):l.fail('Code de compte source invalide.')
        if code[0] in '678' and (x[4] or x[5]):l.fail('Compte de resultat source non solde.',409)
        if code[0] in '12345':expected[aid]=x[4]-x[5]
    entries,lines=ac.scope(rec,cid,next_id)
    by=defaultdict(list)
    for line in lines:by[l.val(line,'entry_id')].append(line)
    totals=defaultdict(lambda:[Decimal(0),Decimal(0)])
    pending=[];legacy=[];orphan=[];approved=[];source_openings=[];cross_journal_reversals=[]
    managed={e['id'] for e in entries if l.managed(e)}
    entry_ids={e['id'] for e in entries}
    for line in lines:
        if l.val(line,'entry_id') not in entry_ids:orphan.append(line['id'])
        elif l.val(line,'entry_id') not in managed:legacy.append(line['id'])
    for e in entries:
        if not l.managed(e):legacy.append(e['id']);continue
        journal,opening,_=l.validate_entry(rec,e,by[e['id']])
        origin_id=e.get('ledger_reversal_of')
        if origin_id:
            origin=l.row(l.ENTRY,rec,origin_id,cid)
            _,was_opening=l.context(rec,origin)
            if (opening or (was_opening and origin['year']==next_id)) and (not opening or not was_opening or origin['year']!=next_id):
                cross_journal_reversals.append(e['id'])
        if not opening:
            if l.val(journal,'code')=='RAN':legacy.append(e['id'])
            continue
        if e['status']!='approved':pending.append(e['id']);continue
        approved.append(e['id'])
        for line in by[e['id']]:
            aid=l.val(line,'account_id');v=totals[aid]
            v[0]+=l.amount(l.val(line,'debit'));v[1]+=l.amount(l.val(line,'credit'))
        source_openings.append({'entry':e,'lines':by[e['id']]})
    if len(set(expected)|set(totals))>s.MAX_ACCOUNTS:l.fail('Perimetre superieur a 2000 comptes.',413)
    rows=[];codes=set()
    for aid in sorted(set(expected)|set(totals)):
        a=l.row(l.ACCOUNT,rec,aid,cid);code=l.val(a,'code')
        if code in codes:l.fail('Code de compte ambigu.',409)
        codes.add(code)
        old=expected.get(aid);gross=totals.get(aid);new=gross[0]-gross[1] if gross is not None else None
        # An absent source account is never assumed zero. Explicit zero on sealed
        # balance needs no opening line; cancelled approved openings net to zero.
        if old is None:status='unreferenced'
        elif new is None:status='not_required' if old==0 else 'missing'
        else:status='match' if old==new else 'gap'
        rows.append({'account_id':aid,'code':code,'name':l.val(a,'name'),'previous_closing':s.fmt(old),'opening_debit':s.fmt(gross[0]) if gross is not None else None,'opening_credit':s.fmt(gross[1]) if gross is not None else None,'opening_net':s.fmt(new),'gap':s.fmt(new-old) if new is not None and old is not None else None,'state':status})
    rows.sort(key=lambda r:(r['code'],r['account_id']))
    issues=[]
    if legacy:issues.append('Ecritures ou lignes historiques non controlees a rapprocher.')
    if orphan:issues.append('Lignes orphelines a rapprocher.')
    if pending:issues.append('A-nouveaux en attente de validation.')
    if cross_journal_reversals:issues.append('Contrepassation impliquant une ouverture hors du meme journal/type ou exercice : rapprochement manuel requis.')
    if any(r['state'] not in ('match','not_required') for r in rows):issues.append('Ecarts ou comptes absents du perimetre de rapprochement.')
    if not rows:issues.append('Aucun compte de bilan a comparer.')
    return {'company_id':cid,'prior_year_id':prior_id,'next_year_id':next_id,'prior_snapshot_id':snap['id'],'prior_lock_sha256':receipt['sha256'],'currency':cur,'prior_end':str(end),'next_start':str(ns),'approved_opening_count':len(approved),'pending_opening_count':len(pending),'legacy_count':len(legacy),'orphan_count':len(orphan),'cross_journal_reversal_count':len(cross_journal_reversals),'rows':rows,'issues':issues,'concordant':not issues,'official_closure':False,'posting_authorized':False,'comparison_sha256':s.digest({'lock':receipt['sha256'],'successor':successor,'opening_entries':source_openings,'rows':rows,'pending':pending,'legacy':legacy,'orphans':orphan,'cross_journal_reversals':cross_journal_reversals})}
