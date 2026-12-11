"""Read-only controlled auxiliary journal and balance by explicit party/account.

No inference from names, payment allocations or historical Sage balances.
A cutoff is an accounting date, not a due date; diagnostic only, no matching or aging.
"""
from collections import Counter,defaultdict
from decimal import Decimal
import json
from typing import Annotated
from fastapi import APIRouter,Depends,Request,Response
from pydantic import Field,StrictInt,StrictStr,StrictBool
from . import collaboration as c,accounting_ledger as l,budget_builder as b
from . import account_code_policy as ap,party_account_links as pl
from . import statement_builder as sb

router=APIRouter(prefix='/api/collab',tags=['auxiliary-ledger'])
ENGINE='diavifin.auxiliary-ledger.v1'
MAX_DETAIL=10000
PREFIXES=tuple(prefix for prefix,_ in pl.ROLES.values())

class Selection(b.StrictBody):
    revision:StrictInt=Field(ge=0,le=2147483646)
    year_id:b.ID
    start_date:Annotated[StrictStr,Field(pattern=r'^\d{4}-\d{2}-\d{2}$')]
    end_date:Annotated[StrictStr,Field(pattern=r'^\d{4}-\d{2}-\d{2}$')]

    include_commercial_comparison:StrictBool=False

class MatchPair(b.StrictBody):
    debit_line_id:b.ID
    credit_line_id:b.ID
    amount:Annotated[StrictStr,Field(pattern=r'^(0|[1-9][0-9]{0,11})\.[0-9]{2}$',max_length=15)]


class MatchingPreview(Selection):
    report_digest:Annotated[StrictStr,Field(pattern=r'^[a-f0-9]{64}$')]
    pairs:Annotated[list[MatchPair],Field(min_length=1,max_length=10)]


def simulate_pairs(preflight,pairs):
    """Check explicit pairs against source gross amounts, not actual residuals.

    No automatic pairing, SQL target ID, executable request or approval.
    One-to-many and many-to-one are allowed within the same account/party;
    reject repeated pairs and aggregate over-allocation of either line.
    """
    rows=preflight['lines'];byid={r['line_id']:r for r in rows}
    if len(byid)!=len(rows):b.fail('Identites auxiliaires dupliquees.',503)
    if not 1<=len(pairs)<=10:b.fail('Une a dix paires requises.')
    seen=set();used=defaultdict(lambda:l.ZERO);gross={};out=[]
    for pair in pairs:
        d,cid=pair.debit_line_id,pair.credit_line_id
        if d==cid or (d,cid) in seen:b.fail('Paire identique ou dupliquee.')
        seen.add((d,cid));left,right=byid.get(d),byid.get(cid)
        if not left or not right or left['blockers'] or right['blockers']:
            b.fail('Ligne absente ou bloquee dans le diagnostic source.')
        if (not left['party_id'] or left['party_id']!=right['party_id']
                or left['account_id']!=right['account_id'] or left['entry_id']==right['entry_id']
                or left['account_code']!=right['account_code'] or left['party_code']!=right['party_code']):
            b.fail('Compte et tiers identiques, ecritures distinctes requis.')
        dl,cl=l.amount(left['debit']),l.amount(left['credit'])
        dr,cr=l.amount(right['debit']),l.amount(right['credit'])
        amount=l.amount(pair.amount)
        if dl<=l.ZERO or cl!=l.ZERO or dr!=l.ZERO or cr<=l.ZERO or amount<=l.ZERO:
            b.fail('Lignes de sens opposes et montant strictement positif requis.')
        for lid,capacity in ((d,dl),(cid,cr)):
            if lid in gross and gross[lid]!=capacity:b.fail('Capacite source divergente.',503)
            gross[lid]=capacity;used[lid]+=amount
            if used[lid]>capacity:b.fail('Cumul propose superieur au montant brut de la ligne.')
        out.append(dict(debit_line_id=d,credit_line_id=cid,account_code=left['account_code'],
            party_code=left['party_code'],amount=format(amount,'.2f')))
    return dict(pairs=out,line_checks=[dict(line_id=lid,gross_amount=format(gross[lid],'.2f'),
        proposed_amount=format(used[lid],'.2f'),gross_not_proposed=format(gross[lid]-used[lid],'.2f'))
        for lid in sorted(used)],total_proposed=format(sum((Decimal(x['amount']) for x in out),l.ZERO),'.2f'),
        currency='MAD',source_gross_checks_passed=True,residuals_verified=False,
        target_mapping_verified=False,effective_period_verified=False,request_created=False,
        write_authorized=False,production_authorized=False,
        note='Simulation sur montants bruts. Aucun reliquat comptable certifie, aucune date d effet validee, '
        'aucun lettrage ou de lettrage execute. Le moteur SQL doit recontroler les droits, les soldes '
        'residuels, les references et la periode avant toute operation.')


def amounts(v):
    od,oc,de,cr=v
    op=od-oc;cl=op+de-cr
    return {k:l.fmt(x) for k,x in zip(
        ('opening_debit_gross','opening_credit_gross','opening_net','movement_debit',
         'movement_credit','closing_net','closing_debit','closing_credit'),
        (od,oc,op,de,cr,cl,max(cl,l.ZERO),max(-cl,l.ZERO)))}

def matching_review(groups, missing, invalid):
    """Review existing code references only; never allocate or certify settlement.

    A code is scoped to one general account within the current company/year.
    A repeated code across parties on that account is conservatively withheld.
    Opening, reversed and unresolved lines are retained as blockers, not removed
    to manufacture a balanced pair. Prior movements through the cutoff count.
    """
    review=[]
    counts=Counter()
    for (aid,code),items in sorted(groups.items()):
        debit=sum((x['debit'] for x in items),l.ZERO)
        credit=sum((x['credit'] for x in items),l.ZERO)
        parties={x['party_id'] for x in items if x['party_id']}
        if any(x['blocked'] for x in items):
            status='blocked_source'
        elif len(parties)!=1:
            status='ambiguous_party'
        elif debit!=credit:
            status='unbalanced'
        elif len(items)!=2 or len({x['entry_id'] for x in items})!=2:
            status='group_review'
        else:
            status='balanced_pair_reference'
        counts[status]+=1
        review.append(dict(account_id=aid,account_code=items[0]['account_code'],
            matching_code=code,party_id=next(iter(parties)) if len(parties)==1 else None,
            party_code=items[0]['party_code'] if len(parties)==1 else None,
            line_count=len(items),debit=l.fmt(debit),credit=l.fmt(credit),
            difference=l.fmt(debit-credit),status=status,
            line_ids=[x['line_id'] for x in items],
            blockers=sorted({x['blocked'] for x in items if x['blocked']})))
    return dict(groups=review,counts=dict(counts),missing_code_lines=missing,
        invalid_code_lines=invalid,settlement_certified=False,write_authorized=False,
        note='Codes existants controles sur tout exercice jusqu a la date d arrete. '
        'Une paire equilibree reste une reference a verifier, pas un lettrage valide. '
        'Aucun reliquat ou solde age ne peut en etre deduit.')


def source_match_blockers(account,party,line,reason,opening,reversal,policy):
    """Conservative source preflight, NOT target eligibility or residual evidence.

    Current SQL engine supports explicit primary customer/supplier accounts only.
    Historical codes and additional links cannot be silently migrated as matches.
    """
    blockers=[]
    if reason or not party:
        blockers.append(reason or 'unknown_auxiliary')
    if opening:blockers.append('opening')
    if reversal:blockers.append('reversal')
    if l.val(line,'matching_code') not in (None,''):blockers.append('existing_matching_code')
    if any(l.val(line,k) not in (None,'') for k in ('foreign_currency_code','foreign_amount','fx_rate')):
        blockers.append('foreign_currency')
    role=l.val(account,'auxiliary_type')
    if role not in ('customer','supplier'):blockers.append('unclassified_account')
    if not l.truth(l.val(account,'active')):blockers.append('inactive_account')
    if account.get('status')!='approved' or (party and party.get('status')!='approved'):
        blockers.append('reference_not_approved')
    if party:
        if l.val(party,'account_id')!=account['id']:blockers.append('additional_account_link')
        if l.val(party,'currency_code') not in (None,'','MAD'):blockers.append('foreign_party_currency')
        if role in ('customer','supplier') and not l.truth(l.val(party,'is_'+role)):
            blockers.append('party_role_mismatch')
    if not policy or policy['values']['general_length']!=10 or policy['values']['party_length']!=10:
        blockers.append('ten_digit_policy_not_active')
    elif not ap.exact(l.val(account,'code'),10) or not party or not ap.exact(l.val(party,'code'),10):
        blockers.append('code_not_standard')
    return sorted(set(blockers))


def source_match_inventory(items):
    counts=Counter(); groups=defaultdict(lambda:[l.ZERO,l.ZERO,0])
    for x in items:
        counts.update(x['blockers'])
        if not x['blockers']:
            v=groups[x['account_id'],x['party_id'],x['account_code'],x['party_code']]
            v[0]+=l.amount(x['debit']);v[1]+=l.amount(x['credit']);v[2]+=1
    candidates=[dict(account_id=aid,party_id=pid,account_code=ac,party_code=pc,
                    gross_debit=l.fmt(v[0]),gross_credit=l.fmt(v[1]),line_count=v[2])
                for (aid,pid,ac,pc),v in sorted(groups.items())]
    blocked=sum(bool(x['blockers']) for x in items)
    return dict(lines=items,source_line_count=len(items),blocked_line_count=blocked,
        source_candidate_count=len(items)-blocked,blockers=dict(sorted(counts.items())),
        candidate_groups=candidates,target_mapping_verified=False,
        residuals_verified=False,write_authorized=False,production_authorized=False,
        note='Inventaire source uniquement : identifiants SQL, droits, reprise des anciens codes, '
        'periode d effet ouverte et residuels a verifier dans le moteur normalise. '
        'Montants bruts, aucun reste du calcule et aucune demande de lettrage creee.')


def commercial_comparison(records,cid,cutoff,balance,accounts,parties):
    """Diagnostic, not certified reconciliation. Compare only primary accounts.

    Commercial amounts include all recorded years up to the cutoff. The book
    uses the selected year and its opening balances. Neither is presumed complete.
    """
    from .pilot_cash_forecast import open_items
    items,exclusions=open_items(records,cid,cutoff)
    roles={'incoming':('customer','3421',1),'outgoing':('supplier','4411',-1)}
    codes=Counter(l.val(p,'code') for p in parties.values() if l.text(l.val(p,'code'),120))
    def primary(pid,direction):
        p=parties.get(pid)
        if p is None:return None
        role,prefix,_=roles[direction];a=accounts.get(l.sid(l.val(p,'account_id')))
        if (a is None or not l.truth(l.val(a,'active')) or not l.sid(l.val(a,'code')).startswith(prefix)
                or l.val(a,'auxiliary_type') not in (None,'',role) or not l.truth(l.val(p,'is_'+role))
                or l.val(p,'currency_code') not in (None,'','MAD')
                or not l.text(l.val(p,'code'),120) or codes[l.val(p,'code')]!=1):
            return None
        return a
    groups=defaultdict(lambda:[l.ZERO,l.ZERO,l.ZERO,0])
    for item in items:
        pid=item['party_id'];direction=item['direction']
        if not isinstance(pid,str) or not pid or direction not in roles:
            b.fail('Identite commerciale non reconciliee.',503)
        amount=Decimal(item['open']);due=l.iso(item['due_date']) if item['due_date'] else None
        if amount<=l.ZERO or item['due_date'] and due is None:b.fail('Echeance commerciale invalide.',503)
        v=groups[pid,direction];v[0]+=amount;v[3]+=1
        if due is None:v[2]+=amount
        elif due<cutoff:v[1]+=amount
    mapped={};other=[]
    for row in balance:
        pid=row['party_id'];matched=None
        if pid is not None and row['reason'] is None:
            for direction in roles:
                a=primary(pid,direction)
                if a is not None and a['id']==row['account_id']:
                    matched=(pid,direction);break
        if matched is None:
            other.append(dict(account_id=row['account_id'],account_code=row['account_code'],
                party_id=pid,party_code=row['party_code'],reason=row['reason'] or 'not_primary_trade_account',
                closing_net=row['closing_net']))
            continue
        if matched in mapped:b.fail('Solde auxiliaire principal duplique.',503)
        mapped[matched]=row
    output=[]
    for pid,direction in sorted(set(groups)|set(mapped)):
        key=(pid,direction);g=groups[key];a=primary(pid,direction);p=parties.get(pid)
        book=mapped.get(key);role,_,sign=roles[direction]
        book_amount=sign*Decimal(book['closing_net']) if book is not None else None
        gap=book_amount-g[0] if book_amount is not None and g[3] else None
        status=('primary_account_unresolved' if a is None else 'no_controlled_book_movement' if book is None
            else 'book_only' if not g[3] else 'amounts_equal_review' if gap==l.ZERO else 'difference_review')
        output.append(dict(party_id=pid,party_code=l.val(p,'code') if p else None,
            party_name=l.val(p,'legal_name') if p else None,direction=direction,party_type=role,
            account_id=a['id'] if a else None,account_code=l.val(a,'code') if a else None,
            commercial_open=l.fmt(g[0]) if g[3] else None,commercial_overdue=l.fmt(g[1]) if g[3] else None,
            unknown_due=l.fmt(g[2]) if g[3] else None,open_item_count=g[3],
            book_balance_normal_sign=l.fmt(book_amount),difference=l.fmt(gap),status=status))
    if (sum(x['open_item_count'] for x in output)!=len(items) or len(mapped)+len(other)!=len(balance) or
        sum((Decimal(x['commercial_open']) for x in output if x['commercial_open'] is not None),l.ZERO)
          !=sum((Decimal(x['open']) for x in items),l.ZERO)):
        b.fail('Comparatif auxiliaire non conserve.',503)
    return dict(as_of=cutoff.isoformat(),currency='MAD',rows=output,other_book_balances=other,
        commercial_exclusions=exclusions,open_item_count=len(items),primary_book_balance_count=len(mapped),
        other_book_balance_count=len(other),included_amounts_conserved=True,
        historical_openings_certified=False,unallocated_credits_and_payments_netted=False,
        ledger_reconciled=False,coverage_certified=False,write_authorized=False,production_authorized=False,
        note='Comparatif indicatif des factures ouvertes TTC tous exercices enregistres et du solde comptable '
        'du compte principal dans l exercice choisi (avec ouverture). Avances et autres comptes restent separes. '
        'Absence de mouvement ou de facture ouverte ne vaut pas zero certifie. Aucun rapprochement de pieces, '
        'aucune compensation des avoirs ou reglements non affectes et aucune certification de couverture.')


def report(records,cid,body):
    co=l.row(l.COMPANY,records,cid,cid)
    fy=l.row(l.FY,records,body.year_id,cid)
    begin,end=l.iso(body.start_date),l.iso(body.end_date)
    fstart,fend=l.iso(l.val(fy,'start_date')),l.iso(l.val(fy,'end_date'))
    if l.val(co,'currency_code')!='MAD' or not all((begin,end,fstart,fend)) or not fstart<=begin<=end<=fend:
        b.fail('Periode invalide ou devise hors MAD.')
    accounts={rid:r for rid,(code,r) in records.items()
              if code==l.ACCOUNT and l.active(r) and r.get('company')==cid}
    parties={rid:r for rid,(code,r) in records.items()
             if code==pl.PARTY and l.active(r) and r.get('company')==cid and r.get('year') in ('',None)}
    bycode=defaultdict(list);allowed={}
    extra=pl.links(records,cid);policy=ap.current(records,cid)
    for pid,r in parties.items():
        code=l.val(r,'code')
        if l.text(code,120):bycode[code].append(pid)
        main=l.val(r,'account_id')
        allowed[pid]=({main} if isinstance(main,str) and main else set())|set(extra.get(pid,{}))
    scope={aid for aid,a in accounts.items() if l.val(a,'auxiliary_type') in ('customer','supplier','other')
           or l.sid(l.val(a,'code')).startswith(PREFIXES)}
    scope.update(aid for ids in allowed.values() for aid in ids)
    entries,lines=l.group(records)
    relevant=[];excluded=Counter();opening_count=0
    for e in entries.values():
        if e.get('company')!=cid or e.get('year')!=body.year_id:continue
        when=l.iso(l.val(e,'accounting_date'))
        if not when:b.fail('Date comptable invalide.')
        if when>end:continue
        if e['status']!='approved':
            excluded['unapproved_entries']+=1;continue
        j,opening,_=l.validate_entry(records,e,lines[e['id']])
        opening_count+=int(opening)
        relevant.append((when,not opening,l.val(e,'entry_number'),e['id'],j,e,opening))
    for code,r in records.values():
        if code!=l.ENTRY or not l.active(r) or l.managed(r) or r.get('company')!=cid or r.get('year')!=body.year_id:continue
        when=l.iso(l.val(r,'accounting_date'))
        if not when or when<=end:excluded['legacy_entries']+=1
    buckets=defaultdict(lambda:[l.ZERO]*4);controls=defaultdict(lambda:[l.ZERO]*4)
    issues=Counter();detail=[];source_count=0
    matching_groups=defaultdict(list);missing_code=invalid_code=0;preflight=[]
    reversed_ids={e.get('ledger_reversal_of') for _,__,___,____,j,e,opening in relevant
                  if e.get('ledger_reversal_of')}
    for when,_,__,eid,j,e,opening in sorted(relevant,key=lambda x:x[:4]):
        prior=opening or when<begin
        for line in sorted(lines[eid],key=lambda r:l.val(r,'line_number')):
            aid=l.val(line,'account_id');a=accounts[aid];raw=l.val(line,'auxiliary_code')
            if aid not in scope and raw in (None,''):continue
            source_count+=1
            if source_count>MAX_DETAIL:b.fail('Plus de 10 000 lignes auxiliaires : reduire le perimetre ou prevoir un export serveur par lots.',413)
            aux=raw if isinstance(raw,str) else ''
            pid='';reason=''
            if raw in (None,''):reason='missing_auxiliary'
            elif not l.text(raw,120):reason='invalid_auxiliary'
            elif policy and not ap.exact(aux,policy['values']['party_length']):reason='invalid_auxiliary'
            elif len(bycode.get(aux,[]))!=1:reason='ambiguous_auxiliary' if aux in bycode else 'unknown_auxiliary'
            else:
                candidate=bycode[aux][0];p=parties[candidate];role=l.val(a,'auxiliary_type')
                if aid not in allowed[candidate]:reason='account_not_linked'
                elif role in ('customer','supplier') and not l.truth(l.val(p,'is_'+role)):reason='party_role_mismatch'
                else:pid=candidate
            if reason:issues[reason]+=1
            key=(aid,pid,reason,'' if pid else aux)
            de,cr=l.amount(l.val(line,'debit')),l.amount(l.val(line,'credit'));idx=0 if prior else 2
            for v in (buckets[key],controls[aid]):v[idx]+=de;v[idx+1]+=cr
            blockers=source_match_blockers(a,parties.get(pid),line,reason,opening,
                eid in reversed_ids or bool(e.get('ledger_reversal_of')),policy)
            preflight.append(dict(line_id=line['id'],entry_id=eid,date=str(when),account_id=aid,
                account_code=l.val(a,'code'),party_id=pid or None,party_code=aux,
                debit=l.fmt(de),credit=l.fmt(cr),blockers=blockers))
            code=l.val(line,'matching_code')
            if code in (None,''):
                missing_code+=1
            elif not l.text(code,80) or code!=code.strip():
                invalid_code+=1
            else:
                blocked=reason or ('opening' if opening else
                    'reversal' if eid in reversed_ids or e.get('ledger_reversal_of') else '')
                matching_groups[aid,code].append(dict(line_id=line['id'],entry_id=eid,
                    account_code=l.val(a,'code'),party_id=pid,party_code=aux,
                    debit=de,credit=cr,blocked=blocked))
            if not prior:
                net=buckets[key][0]-buckets[key][1]+buckets[key][2]-buckets[key][3]
                detail.append(dict(line_id=line['id'],entry_id=eid,date=str(when),journal=l.val(j,'code'),
                    entry_number=l.val(e,'entry_number'),piece=l.val(e,'piece_reference'),account_id=aid,
                    account_code=l.val(a,'code'),party_id=pid or None,party_code=aux,reason=reason or None,
                    label=l.val(line,'label'),matching_code=l.val(line,'matching_code') or '',
                    debit=l.fmt(de),credit=l.fmt(cr),running_net=l.fmt(net)))
    balance=[];allocated=defaultdict(lambda:[l.ZERO]*4);unassigned=defaultdict(lambda:[l.ZERO]*4)
    for (aid,pid,reason,raw),v in sorted(buckets.items()):
        p=parties.get(pid);a=accounts[aid]
        balance.append(dict(account_id=aid,account_code=l.val(a,'code'),account_name=l.val(a,'name'),
            party_id=pid or None,party_code=l.val(p,'code') if p else raw,party_name=l.val(p,'legal_name') if p else None,
            reason=reason or None,**amounts(v)))
        target=allocated if pid else unassigned
        for i,x in enumerate(v):target[aid][i]+=x
    reconciliation=[]
    for aid,v in sorted(controls.items()):
        check=[v[i]-allocated[aid][i]-unassigned[aid][i] for i in range(4)]
        if any(check):b.fail('Ecart de conservation des lignes auxiliaires.',503)
        reconciliation.append(dict(account_id=aid,account_code=l.val(accounts[aid],'code'),
            general=amounts(v),allocated=amounts(allocated[aid]),unassigned=amounts(unassigned[aid]),
            conserved=True))
    return dict(engine=ENGINE,company_id=cid,revision=body.revision,year_id=body.year_id,
        start_date=body.start_date,end_date=body.end_date,currency='MAD',policy_active=policy is not None,
        balance=balance,lines=detail,reconciliation=reconciliation,issues=dict(issues),
        matching_review=matching_review(matching_groups,missing_code,invalid_code),
        matching_preflight=source_match_inventory(preflight),
        commercial_comparison=commercial_comparison(records,cid,end,balance,accounts,parties) if body.include_commercial_comparison else None,
        excluded=dict(excluded),source_line_count=source_count,opening_entry_count=opening_count,
        coverage_certified=False,production_authorized=False,
        note='Perimetre des ecritures controlees approuvees uniquement. Ouverture = a-nouveaux et mouvements anterieurs dans le meme exercice. Les soldes d avance et de dette restent separes par compte. Les codes de lettrage sont des references, pas une preuve de reglement. Pas de balance agee ni certification de couverture.')

@router.get('/workspaces/{wid}/auxiliary-ledger')
def options(wid:str,response:Response,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        sp,role=c.indexed_read(conn,wid,user);rec=c.record_map(json.loads(sp['state']))
        years=[dict(id=r['id'],label=l.val(r,'label'),start_date=l.val(r,'start_date'),end_date=l.val(r,'end_date'))
               for code,r in rec.values() if code==l.FY and l.active(r) and r.get('company')==sp['company_id']]
        response.headers['Cache-Control']='no-store'
        return dict(revision=sp['revision'],label=sp['label'],role=role,years=sorted(years,key=lambda r:r['start_date'] or '',reverse=True))

@router.post('/workspaces/{wid}/auxiliary-ledger/report',dependencies=[Depends(c.write_guard)])
def preview(wid:str,body:Selection,request:Request,response:Response,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        sp,role,state=b._space(conn,wid,user,request,body.revision)
        c.ensure_record_index(conn,sp)
        d=report(c.record_map(state),sp['company_id'],body)
        d['workspace_id']=wid;d['digest']=sb.digest(d)
        response.headers['Cache-Control']='no-store'
        return d


@router.post('/workspaces/{wid}/auxiliary-ledger/matching-preview',dependencies=[Depends(c.write_guard)])
def preview_matching(wid:str,body:MatchingPreview,request:Request,response:Response,user=Depends(c.require_user)):
    # Recompute the full report under the same revision and permission checks
    # as its original read endpoint. Do not trust the browser's source amounts.
    selection=Selection.model_validate(body.model_dump(include=set(Selection.model_fields)))
    with c.engine().begin() as conn:
        sp,role,state=b._space(conn,wid,user,request,selection.revision)
        c.ensure_record_index(conn,sp)
        d=report(c.record_map(state),sp['company_id'],selection)
        d['workspace_id']=wid;d['digest']=sb.digest(d)
        if d['digest']!=body.report_digest:b.fail('Sources modifiees : recalculer le rapport.',409)
        result=simulate_pairs(d['matching_preflight'],body.pairs)
        result.update(workspace_id=wid,revision=selection.revision,year_id=selection.year_id,
            as_of=selection.end_date,report_digest=d['digest'])
        result['simulation_digest']=sb.digest(result)
        response.headers['Cache-Control']='no-store'
        return result
