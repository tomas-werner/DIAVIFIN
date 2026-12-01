"""RC32.3E: documentary calendar over the existing fiscal register.
No inferred statutory dates, debt, filing, bank matching or source mutation.
"""
from collections import Counter, defaultdict
from datetime import timedelta
from typing import Literal
import csv, io, json
from fastapi import APIRouter, Depends
from fastapi.responses import Response
from pydantic import Field
from . import collaboration as c, accounting_reference as ar, business_cycle as b
from .bi_portfolio import csv_cell
from .vat_declaration_review import Digest

router=APIRouter(prefix='/api/collab',tags=['tax-calendar'])
OB='tax.obligation'; RET='tax.return_header'; PAY='tax.tax_payment'
NOTE=('Calendrier documentaire des enregistrements actuels, avec date de suivi choisie. '
      'Il ne reconstitue pas un historique des revisions. Aucune echeance legale calculee, '
      'aucune exhaustivite fiscale, preuve de depot ou paiement bancaire certifie. Les dates '
      'et montants proviennent du registre ; seuls les statuts documentes et approuves permettent '
      'de constater un accomplissement documentaire. Les obligations absentes du registre sont inconnues.')
FREQUENCIES={'month':'month','monthly':'month','mensuel':'month','mensuelle':'month','quarter':'quarter','quarterly':'quarter','trimestriel':'quarter','trimestrielle':'quarter','year':'year','annual':'year','annuel':'year','annuelle':'year','custom':'custom'}

class Request(ar.Strict):
    revision:int=Field(ge=0,le=2147483646,strict=True)
    year_id:str=Field(min_length=1,max_length=128)
    as_of:str=Field(pattern=r'^\d{4}-\d{2}-\d{2}$')
    horizon_days:int=Field(default=30,ge=0,le=365,strict=True)

class Export(Request):
    expected_digest:Digest
    dataset:Literal['tasks','obligations','issues','json']='json'


def report(rec,cid,q):
    if len(rec)>50000:ar.fail('Dossier trop volumineux.',413)
    co=rec.get(cid)
    if not co or co[0]!='core.company' or not ar.active(co[1]):ar.fail('Societe absente.')
    currency=b.currency(ar.val(co[1],'currency_code'))
    if currency!='MAD':ar.fail('Calendrier documentaire limite aux dossiers en MAD.')
    fy=ar.record(rec,q.year_id,'core.fiscal_year',cid)
    ys,ye,cut=[b.iso(v) for v in (ar.val(fy,'start_date'),ar.val(fy,'end_date'),q.as_of)]
    if not ys or not ye or ys>ye or not cut:ar.fail('Exercice ou date de suivi invalide.')
    try: horizon=cut+timedelta(days=q.horizon_days)
    except OverflowError:ar.fail('Horizon invalide.')
    active={i:(k,r) for i,(k,r) in rec.items() if ar.active(r) and r.get('company')==cid}
    def get(i,k):
        p=active.get(i) if isinstance(i,str) else None
        return p[1] if p and p[0]==k else None
    def text(v):return v.strip() if isinstance(v,str) else ''
    def present(v):return v is not None and v!=''
    def money(v):
        n=b.d(v);return n if n is not None and n>=0 else None
    issues=[];bad=defaultdict(set);tasks=[];obligations=[]
    def issue(rid,code,message):
        if code not in bad[rid]:
            bad[rid].add(code);issues.append({'record_id':rid,'code':code,'message':message})
    def dates(r):
        a,z=b.iso(ar.val(r,'valid_from')),b.iso(ar.val(r,'valid_until'))
        return a,z,bool(a and (not present(ar.val(r,'valid_until')) or z and a<=z))
    def period(r):
        v=r['values'];p=get(v.get('period_id'),'core.period')
        if not p or r.get('year')!=q.year_id or p.get('year')!=q.year_id or ar.val(p,'fiscal_year_id')!=q.year_id:return None,None,None
        a,z=b.iso(ar.val(p,'start_date')),b.iso(ar.val(p,'end_date'))
        return (p,a,z) if a and z and ys<=a<=z<=ye else (None,None,None)
    periods={i:r for i,(k,r) in active.items() if k=='core.period' and r.get('year')==q.year_id}
    scoped={k:[] for k in (RET,PAY)}
    for i,(k,r) in active.items():
        if k in scoped and (r.get('year')==q.year_id or b.sid(ar.val(r,'period_id')) in periods):scoped[k].append(r)
    by_ob=defaultdict(list);by_return=defaultdict(list)
    for r in scoped[RET]+scoped[PAY]:
        by_ob[b.sid(ar.val(r,'obligation_id'))].append(r)
    for r in scoped[PAY]:
        if present(ar.val(r,'return_id')):by_return[b.sid(ar.val(r,'return_id'))].append(r)
    ret_ids={r["id"] for r in scoped[RET]}
    all_ob={i:r for i,(k,r) in active.items() if k==OB}
    included={i:r for i,r in all_ob.items() if i in by_ob or not dates(r)[2] or (dates(r)[0]<=ye and (dates(r)[1] is None or dates(r)[1]>=ys))}
    # Invalid reference data remains visible as a control issue, not silently omitted.
    for i,r in sorted(included.items()):
        v=r['values'];a,z,valid=dates(r);freq=FREQUENCIES.get(text(v.get('frequency')).casefold())
        if not valid:issue(i,'OBLIGATION_DATES','Dates de validite absentes ou incoherentes.')
        if not text(v.get('tax_code')) or not text(v.get('regime')):issue(i,'OBLIGATION_LABEL','Impot ou regime non documente.')
        if not freq:issue(i,'FREQUENCY_UNMAPPED','Frequence libre non reconnue ; aucun calendrier automatique.')
        if r.get('status')!='approved':issue(i,'OBLIGATION_UNAPPROVED','Obligation non approuvee.')
        if not present(v.get('responsible_user_id')):issue(i,'RESPONSIBLE_MISSING','Responsable non renseigne dans le registre.')
        if present(v.get('source_document_id')) and not get(v.get('source_document_id'),'documents.document'):issue(i,'OBLIGATION_DOCUMENT_INVALID','Reference documentaire absente ou hors societe.')
        rs=by_ob[i];nret=sum(x["id"] in ret_ids for x in rs);npay=len(rs)-nret
        if not rs:issue(i,'NO_SCHEDULE','Aucun depot ni paiement enregistre pour cet exercice ; verifier la planification.')
        obligations.append({'id':i,'tax_code':text(v.get('tax_code')),'regime':text(v.get('regime')),'frequency':text(v.get('frequency')),'valid_from':str(a) if a else None,'valid_until':str(z) if z else None,'responsible_id':b.sid(v.get('responsible_user_id')) or None,'source_status':r.get('status'),'returns':nret,'payments':npay,'schedule_status':'registered' if rs else 'not_planned'})
    if not included:issue(q.year_id,'EMPTY_OBLIGATIONS','Aucune obligation documentee pour cet exercice ; exhaustivite inconnue.')
    # Compare only existing accounting periods to existing schedules. No legal frequency inference.
    # Keep coverage advisory and bounded: no synthetic due dates or tasks.
    period_types=defaultdict(list)
    for pid,p in periods.items():
        a,z=b.iso(ar.val(p,'start_date')),b.iso(ar.val(p,'end_date'))
        kind=text(ar.val(p,'period_type'))
        if a and z and ys<=a<=z<=ye and ar.val(p,'fiscal_year_id')==q.year_id:
            period_types[kind].append((pid,a,z))
    if sum(len(period_types.get(FREQUENCIES.get(text(ar.val(r,'frequency')).casefold()),[])) for r in included.values())>250000:
        ar.fail('Périmètre de couverture trop volumineux.',413)
    for ob in obligations:
        oid=ob['id'];r=included[oid];a,z,valid=dates(r);freq=FREQUENCIES.get(text(ar.val(r,'frequency')).casefold())
        covered={b.sid(ar.val(x,'period_id')) for x in by_ob[oid]}
        candidates=sorted(pid for pid,ps,pe in period_types.get(freq,[]) if valid and a<=ps and (z is None or pe<=z)) if freq in ('month','quarter','year') else []
        missing=[pid for pid in candidates if pid not in covered]
        ob['matching_period_count']=len(candidates);ob['periods_without_schedule']=missing
        if missing:issue(oid,'PERIOD_WITHOUT_SCHEDULE','Periode comptable de la frequence declaree sans depot ni paiement enregistre ; a verifier, sans presomption legale.')
    # Count duplicate grains across scoped rows and references across all active payments in the company.
    ret_keys=Counter((b.sid(ar.val(r,'obligation_id')),b.sid(ar.val(r,'period_id'))) for r in scoped[RET])
    pay_keys=Counter((b.sid(ar.val(r,'obligation_id')),b.sid(ar.val(r,'period_id')),str(ar.val(r,'installment_no') or '')) for r in scoped[PAY])
    remit_refs=Counter();treasury_refs=Counter()
    for k,r in active.values():
        if k!=PAY:continue
        v=r['values'];amt=money(v.get('paid_amount'));ref=text(v.get('payment_reference')).casefold();pid=b.sid(v.get('payment_id'))
        if amt is not None and amt>0 and ref:remit_refs[ref]+=1
        if pid:treasury_refs[pid]+=1
    def common(r,k):
        rid=r['id'];v=r['values'];oid=b.sid(v.get('obligation_id'));ob=all_ob.get(oid);p,ps,pe=period(r)
        if not p:issue(rid,'PERIOD_INVALID','Periode absente, hors exercice ou dates incoherentes.')
        if not ob:issue(rid,'OBLIGATION_INVALID','Obligation absente, supprimee ou hors societe.')
        else:
            a,z,valid=dates(ob)
            if not valid or not p or not (a<=ps and (z is None or pe<=z)):issue(rid,'OBLIGATION_SCOPE','Periode non entierement couverte par les dates de l obligation.')
            if ob.get('status')!='approved':issue(rid,'OBLIGATION_UNAPPROVED','Obligation non approuvee.')
            if not text(ar.val(ob,'tax_code')) or not text(ar.val(ob,'regime')):issue(rid,'OBLIGATION_LABEL','Impot ou regime non documente.')
            freq=FREQUENCIES.get(text(ar.val(ob,'frequency')).casefold())
            if k==RET and freq and p and freq!=ar.val(p,'period_type'):issue(rid,'FREQUENCY_PERIOD','Frequence documentaire et type de periode differents.')
        if r.get('status')!='approved':issue(rid,'UNAPPROVED','Enregistrement non approuve.')
        if present(v.get('source_document_id')) and not get(v.get('source_document_id'),'documents.document'):issue(rid,'DOCUMENT_INVALID','Justificatif reference absent ou hors societe.')
        return {'record_id':rid,'obligation_id':oid,'tax_code':text(ar.val(ob,'tax_code')) if ob else '', 'regime':text(ar.val(ob,'regime')) if ob else '', 'responsible_id':b.sid(ar.val(ob,'responsible_user_id')) or None if ob else None,'period_id':b.sid(v.get('period_id')),'period_start':str(ps) if ps else None,'period_end':str(pe) if pe else None,'source_status':r.get('status')},ps,pe
    def add(meta,kind,due,done=None,expected=None,paid=None,remaining=None,ref=None,complete=False,no_amount=False,extra=None):
        rid=meta['record_id'];day=due
        if not day:issue(rid,'DUE_DATE_INVALID','Echeance absente ou invalide.')
        timing='unknown' if not day else 'overdue' if day<cut else 'due_today' if day==cut else 'upcoming' if day<=horizon else 'later'
        if bad[rid]:status='needs_review'
        elif complete:status='completed_late' if day and done and done>day else 'completed'
        elif no_amount:status='no_amount_due'
        else:status=timing
        tasks.append({**meta,'task_id':rid+':'+kind,'kind':kind,'due_date':str(day) if day else None,'event_date':str(done) if done else None,'timing':timing,'status':status,'days_to_due':(day-cut).days if day else None,'expected_amount':b.fmt(expected),'paid_as_of':b.fmt(paid),'remaining_as_of':b.fmt(remaining),'reference':ref or None,**(extra or {})})
    # First evaluate payment rows so a linked header does not imply settlement.
    for r in sorted(scoped[PAY],key=lambda x:x['id']):
        v=r['values'];rid=r['id'];meta,ps,pe=common(r,PAY);oid=meta['obligation_id'];pid=meta['period_id'];link=v.get('return_id');ref=text(v.get('payment_reference'));treasury=b.sid(v.get('payment_id'));due=b.iso(v.get('due_date'));done=b.iso(v.get('paid_on'));expected=money(v.get('expected_amount'));declared=money(v.get('paid_amount'))
        if pay_keys[(oid,pid,str(v.get('installment_no') or ''))]>1:issue(rid,'DUPLICATE_PAYMENT','Plusieurs paiements pour le meme grain obligation/periode/acompte.')
        if present(v.get('installment_no')) and not b.integer(v.get('installment_no')):issue(rid,'INSTALLMENT_INVALID','Numero d acompte invalide.')
        if present(link):
            ret=get(link,RET)
            if not ret or ret.get('year')!=q.year_id or ar.val(ret,'period_id')!=pid or ar.val(ret,'obligation_id')!=oid:issue(rid,'RETURN_LINK_INVALID','Declaration liee incompatible.')
            elif ret.get('status')!='approved' or ret_keys[(oid,pid)]>1:issue(rid,'RETURN_LINK_UNVERIFIED','Declaration liee non approuvee ou dupliquee.')
        if treasury and (not get(treasury,'treasury.payment') or treasury_refs[treasury]>1):issue(rid,'TREASURY_LINK_INVALID','Lien de tresorerie absent ou reutilise ; verification manuelle.')
        if expected is None:issue(rid,'EXPECTED_AMOUNT_INVALID','Montant attendu absent ou invalide.')
        if present(v.get('paid_amount')) and declared is None:issue(rid,'PAID_AMOUNT_INVALID','Montant declare paye invalide.')
        if (present(v.get('paid_on')) and (not done or declared is None)) or (declared is not None and declared>0 and not done):issue(rid,'PAID_DATE_INVALID','Date et montant de paiement incoherents.')
        if declared is not None and declared>0 and (not ref or remit_refs[ref.casefold()]>1):issue(rid,'PAYMENT_REFERENCE_INVALID','Reference de paiement absente ou reutilisee ; ventilation a verifier.')
        if expected is not None and declared is not None and declared>expected:issue(rid,'OVERPAYMENT','Montant declare superieur au montant attendu.')
        # A missing amount stays unknown. An explicit future payment does not reduce the balance at cut-off.
        observed=declared if declared is not None and (declared==0 or done and done<=cut) else None
        remaining=expected-observed if expected is not None and observed is not None else None
        if bad[rid] or not due:observed=remaining=None
        no_amount=expected==0 and (declared is None or declared==0)
        complete=expected is not None and expected>0 and observed==expected and done is not None and done<=cut
        add(meta,'payment',due,done,expected,observed,remaining,ref,complete,no_amount,{'return_id':b.sid(link) or None,'installment_no':b.integer(v.get('installment_no')),'reported_paid':b.fmt(declared),'treasury_payment_id':treasury or None,'header_due_date':None,'partial_payment':bool(expected is not None and observed is not None and 0<observed<expected),'event_after_cutoff':bool(done and done>cut)})
    for r in sorted(scoped[RET],key=lambda x:x['id']):
        v=r['values'];rid=r['id'];meta,ps,pe=common(r,RET);oid=meta['obligation_id'];pid=meta['period_id'];due=b.iso(v.get('filing_due_date'));done=b.iso(v.get('filed_on'));state=v.get('status') or 'pending';ref=text(v.get('reference'));pay_due=b.iso(v.get('payment_due_date'));linked=by_return[rid]
        if ret_keys[(oid,pid)]>1:issue(rid,'DUPLICATE_RETURN','Plusieurs declarations actives pour la meme obligation/periode ; identifier la version de reference.')
        if state not in ('pending','filed','corrected','closed') or (state=='pending' and present(v.get('filed_on'))) or (state!='pending' and (not done or not ref)):issue(rid,'FILING_EVIDENCE_INVALID','Statut, date ou reference de depot incoherents ou absents.')
        if present(v.get('filed_on')) and (not done or ps and done<ps):issue(rid,'FILING_DATE_INVALID','Date de depot invalide ou anterieure a la periode.')
        if present(v.get('payment_due_date')) and not pay_due:issue(rid,'HEADER_PAYMENT_DATE_INVALID','Date de paiement de la declaration invalide.')
        if pay_due and linked and not any(b.iso(ar.val(x,'due_date'))==pay_due for x in linked):issue(rid,'HEADER_PAYMENT_DATE_DIFFERS','Echeance de paiement de la declaration non retrouvee parmi les paiements lies ; verifier.')
        add(meta,'filing',due,done,ref=ref,complete=state in ('filed','corrected','closed') and done is not None and done<=cut,extra={'return_id':rid,'filing_status':state,'event_after_cutoff':bool(done and done>cut),'header_due_date':str(pay_due) if pay_due else None})
        if present(v.get('payment_due_date')) and not linked:
            issue(rid,'PAYMENT_SCHEDULE_MISSING','Echeance de paiement renseignee, mais aucun paiement/acompte lie au registre.')
            # Separate unplanned payment task, never count a header amount as an installment.
            add(meta,'payment_to_document',pay_due,ref=ref,extra={'return_id':rid,'header_due_date':str(pay_due) if pay_due else None})
    for x in tasks:x['issue_codes']=sorted(bad[x['record_id']])
    for x in obligations:x['issue_codes']=sorted(bad[x['id']])
    tasks.sort(key=lambda x:(x['due_date'] is None,x['due_date'] or '',x['task_id']))
    issues.sort(key=lambda x:(x['record_id'],x['code']))
    result={'engine':'diavifin.tax-calendar.rc323e.v1','revision':q.revision,'company_id':cid,'year_id':q.year_id,'currency':currency,'as_of':q.as_of,'horizon_days':q.horizon_days,'horizon_until':str(horizon),'obligations':obligations,'tasks':tasks,'issues':issues,'counts':dict(Counter(x['status'] for x in tasks)),'timing_counts':dict(Counter(x['timing'] for x in tasks if x['status'] not in ('completed','completed_late','no_amount_due'))),'unplanned_obligations':sum(x['schedule_status']=='not_planned' for x in obligations),'legal_deadlines_verified':False,'coverage_verified':False,'tax_return_eligible':False,'published':False,'note':NOTE}
    result['digest']=ar.digest(result);return result


def current(wid,q,user):
    with c.engine().begin() as conn:
        space,_=c.indexed_read(conn,wid,user)
        if space['revision']!=q.revision:ar.fail('Dossier modifie : actualiser et recalculer.',409)
        return report(c.record_map(json.loads(space['state'])),space['company_id'],q)

@router.post('/workspaces/{wid}/tax-calendar',dependencies=[Depends(c.write_guard)])
def preview(wid:str,q:Request,user=Depends(c.require_user)):
    return current(wid,q,user)

@router.post('/workspaces/{wid}/tax-calendar/export',dependencies=[Depends(c.write_guard)])
def export(wid:str,q:Export,user=Depends(c.require_user)):
    r=current(wid,q,user)
    if r['digest']!=q.expected_digest:ar.fail('Calendrier modifie : recalculer.',409)
    if q.dataset=='json':return Response(json.dumps(r,ensure_ascii=False),media_type='application/json',headers={'Cache-Control':'no-store'})
    meta='company_id year_id currency revision as_of horizon_days digest legal_deadlines_verified coverage_verified'.split()
    keys={'tasks':'task_id record_id kind obligation_id tax_code regime responsible_id period_id period_start period_end source_status due_date event_date timing status days_to_due expected_amount reported_paid paid_as_of remaining_as_of reference return_id installment_no treasury_payment_id header_due_date filing_status partial_payment event_after_cutoff issue_codes','obligations':'id tax_code regime frequency valid_from valid_until responsible_id source_status returns payments schedule_status matching_period_count periods_without_schedule issue_codes','issues':'record_id code message'}[q.dataset].split()
    numeric={'expected_amount','reported_paid','paid_as_of','remaining_as_of','days_to_due','installment_no','returns','payments','matching_period_count'}
    out=io.StringIO(newline='');w=csv.writer(out,delimiter=';',lineterminator='\r\n',quoting=csv.QUOTE_ALL);w.writerow(meta+keys)
    for x in r[q.dataset]:w.writerow([csv_cell(r[k]) for k in meta]+[x.get(k) if k in numeric else csv_cell('|'.join(x[k]) if k in ('issue_codes','periods_without_schedule') else x.get(k)) for k in keys])
    return Response('\ufeff'+out.getvalue(),media_type='text/csv; charset=utf-8',headers={'Content-Disposition':f'attachment; filename="DIAVIFIN_CALENDRIER_{q.dataset}.csv"','Cache-Control':'no-store'})
