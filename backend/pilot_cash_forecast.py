"""Monthly cash plan on native planning.cash_flow_plan, read-only.

Only planned cash, never P&L, invoices or debt schedules added automatically.
Use the commercial cycle at cutoff to check explicitly linked invoice dues.
Debt links are documentary references, not verified remaining principal.
Opening cash and monthly coverage are explicit operator hypotheses.
"""
from collections import Counter, defaultdict
from datetime import timedelta
from decimal import Decimal
from typing import Annotated, Literal
from fastapi import APIRouter, Depends, Request, Response
from pydantic import Field, StrictInt, StrictStr, StrictBool
from . import collaboration as c, budget_builder as b, accounting_ledger as l
from . import analytic_budget as ab, business_cycle as bc, planning_controls as pc
from . import statement_builder as sb, cash_opening_review as opening_review, cash_debt_review as debt_review, cash_forecast_store as store

router=APIRouter(prefix='/api/collab',tags=['pilot-cash-forecast'])
ENGINE='diavifin.pilot-cash-forecast.v1'
LIMIT=2000
ZERO=Decimal(0)
CLASSES=('operating','investing','financing')
AGING_BUCKETS=('not_due','1_30','31_60','61_90','over_90','unknown_due')
Money=Annotated[StrictStr,Field(pattern=r'^[0-9]{1,12}(\.[0-9]{1,4})?$',max_length=17)]
Signed=Annotated[StrictStr,Field(pattern=r'^-?[0-9]{1,12}(\.[0-9]{1,4})?$',max_length=18)]
Reason=Annotated[StrictStr,Field(min_length=1,max_length=500)]
Digest=Annotated[StrictStr,Field(pattern=r'^[a-f0-9]{64}$')]

class Selection(b.StrictBody):
    revision:StrictInt=Field(ge=0,le=2147483646)
    scenario_id:b.ID
    cutoff_period_id:b.ID
    scope:Literal['working','approved']='working'

class Coverage(b.StrictBody):
    period_id:b.ID
    confirmed:StrictBool
    reason:Annotated[StrictStr,Field(max_length=500)]

class Calculation(Selection):
    source_digest:Digest
    opening_cash:Signed|None
    opening_reason:Reason
    opening_basis:Literal['manual','controlled_book']='manual'
    opening_review_digest:Digest|None=None
    minimum_cash:Money|None
    coverage:list[Coverage]=Field(min_length=1,max_length=12)

def entered(values):
    seq=list(values)
    return sum(seq,ZERO) if seq else None

def amount(v,kind='money'):
    return pc.amount(v,kind)

def open_items(records,cid,cutoff):
    report,_,_=bc.analyze(records,cutoff)
    out=[];excluded=Counter()
    for inv in report['invoices']:
        r=records[inv['id']][1]
        if r.get('company')!=cid or inv['kind']!='invoice':continue
        if not inv['eligible'] or inv['open'] is None:
            excluded['invoice_not_eligible']+=1;continue
        if inv['currency']!='MAD':
            excluded['invoice_not_mad']+=1;continue
        direction='incoming' if inv['direction']=='sale' else 'outgoing'
        base=dict(invoice_id=inv['id'],number=inv['number'],party_id=inv['party_id'],
                  party=inv['party'],direction=direction)
        # Native cash plan supports explicit invoice_due_id only. Ordinary
        # invoices without a schedule remain visible, not auto matched.
        if inv['dues']:
            remaining=[Decimal(due['open']) for due in inv['dues']]
            if any(x<ZERO for x in remaining) or sum(remaining,ZERO)!=Decimal(inv['open']):
                b.fail('Echeancier ouvert non reconcilie.',503)
            for due in inv['dues']:
                left=Decimal(due['open'])
                if left>ZERO:out.append(dict(**base,due_id=due['id'],due_date=due['date'],open=b.fmt(left)))
        elif Decimal(inv['open'])>ZERO:
            out.append(dict(**base,due_id=None,due_date=l.val(r,'due_date') or None,open=inv['open']))
    if len(out)>LIMIT:b.fail('Trop d echeances ouvertes pour ce comparatif.',413)
    out.sort(key=lambda x:(x['due_date'] or '9999-12-31',x['invoice_id'],x['due_id'] or ''))
    return out,dict(excluded)

def commercial_aging(items,cutoff):
    """Age documented open invoice dues, never certify the auxiliary ledger.

    Amounts are positive gross residuals, separately by cash direction; no
    offset with unallocated payments or credit notes. Due today is not overdue.
    Explicitly linked future flows remain only a comparative planning measure.
    """
    totals={d:{k:[ZERO,ZERO,ZERO,0] for k in AGING_BUCKETS} for d in ('incoming','outgoing')}
    seen=set()
    for item in items:
        identity=(item['invoice_id'],item['due_id'])
        if identity in seen or item['direction'] not in totals:
            b.fail('Identite ou sens echeance divergent.',503)
        seen.add(identity)
        due=l.iso(item['due_date']) if item['due_date'] else None
        if item['due_date'] and due is None:b.fail('Date echeance invalide.',503)
        days=(cutoff-due).days if due is not None else None
        bucket=('unknown_due' if days is None else 'not_due' if days<=0 else
            '1_30' if days<=30 else '31_60' if days<=60 else '61_90' if days<=90 else 'over_90')
        gross=Decimal(item['open'])
        linked=Decimal(item['explicit_linked_plan']) if item['explicit_linked_plan'] is not None else ZERO
        unlinked=Decimal(item['remaining_not_explicitly_linked'])
        if gross<=ZERO or min(linked,unlinked)<ZERO or linked+unlinked!=gross:
            b.fail('Echeance et flux lies non reconcilies.',503)
        item.update(aging_bucket=bucket,days_overdue=max(0,days) if days is not None else None)
        v=totals[item['direction']][bucket]
        v[0]+=gross;v[1]+=linked;v[2]+=unlinked;v[3]+=1
    summary=[]
    for direction,buckets in totals.items():
        rows=[dict(bucket=k,open=b.fmt(v[0]),explicit_linked_plan=b.fmt(v[1]),
            remaining_not_explicitly_linked=b.fmt(v[2]),item_count=v[3]) for k,v in buckets.items()]
        sums=[sum((v[i] for v in buckets.values()),ZERO) for i in range(3)]
        if sums[0]!=sums[1]+sums[2]:b.fail('Balance agee commerciale non reconciliee.',503)
        summary.append(dict(direction=direction,buckets=rows,open=b.fmt(sums[0]),
            explicit_linked_plan=b.fmt(sums[1]),remaining_not_explicitly_linked=b.fmt(sums[2]),
            overdue=b.fmt(sum((buckets[k][0] for k in ('1_30','31_60','61_90','over_90')),ZERO)),
            unknown_due=b.fmt(buckets['unknown_due'][0])))
    return dict(as_of=cutoff.isoformat(),currency='MAD',summary=summary,
        item_count=len(items),reconciled_to_included_open_items=True,
        commercial_coverage_certified=False,ledger_reconciled=False,
        cash_flows_generated=False,production_authorized=False)


def source(state,cid,body):
    records,co,scenario,year,periods=b.horizon(state,cid,body.scenario_id)
    if body.scope=='approved' and scenario['status']!='approved':
        b.fail('Scenario non approuve.')
    ids=[p['id'] for _,_,p in periods]
    if body.cutoff_period_id not in ids:b.fail('Arrete hors scenario.')
    i=ids.index(body.cutoff_period_id);cutoff=periods[i][1]
    future=periods[i+1:]
    if not future:b.fail('Aucun mois futur dans le scenario.')
    pmap={p['id']:(start,end,p) for start,end,p in periods}
    future_ids={p['id'] for _,_,p in future}
    items,exclusions=open_items(records,cid,cutoff)
    dues={x['due_id']:x for x in items if x['due_id'] is not None}
    rows=[];skipped=Counter();due_rows=defaultdict(list);debt_rows=defaultdict(list)
    debt=debt_review.review(records,cid,cutoff)
    debt_by_id={r['schedule_id']:r for r in debt['schedules']}
    debt_caps={}
    candidates=[r for r in ab.live(records,'planning.cash_flow_plan',cid)
                if l.val(r,'scenario_id')==scenario['id']]
    if len(candidates)>LIMIT:b.fail('Trop de flux dans le scenario.',413)
    for r in sorted(candidates,key=lambda x:x['id']):
        v=r['values'];pid=v.get('period_id')
        if r['status'] not in b.WORK or body.scope=='approved' and r['status']!='approved':
            skipped['outside_workflow_scope']+=1;continue
        if pid not in pmap or r.get('year')!=year['id']:
            b.fail('Flux hors grain mensuel du scenario : isoler les lignes divergentes.')
        start,end,_=pmap[pid];dt=pc.when(v.get('expected_date'))
        if not start<=dt<=end:b.fail('Date du flux hors periode.')
        if pid not in future_ids:
            skipped['at_or_before_cutoff']+=1;continue
        direction=v.get('direction');kind=v.get('flow_class')
        if kind not in (*CLASSES,'internal_transfer') or direction not in ('incoming','outgoing') or not l.text(v.get('label'),500):
            b.fail('Flux sans classe, sens ou libelle valable.')
        pc.same_unit(v,co)
        if v['currency_code']!='MAD':b.fail('Flux en devise etrangere : convertir explicitement avant simulation.')
        amt=amount(v.get('amount'))
        row=dict(id=r['id'],period_id=pid,date=dt.isoformat(),label=v['label'],
            direction=direction,flow_class=kind,amount=b.fmt(amt),status=r['status'],
            party_id=v.get('party_id') or None,invoice_due_id=v.get('invoice_due_id') or None,
            debt_schedule_id=v.get('debt_schedule_id') or None,issue=None,
            internal_transfer=kind=='internal_transfer',eligible=kind!='internal_transfer')
        if row['party_id']:l.row('operations.party',records,row['party_id'],cid)
        did=row['invoice_due_id'];sid=row['debt_schedule_id']
        def block(reason):
            row['eligible']=False;row['issue']=reason
        if row['internal_transfer']:
            if did or sid:block('transfer_with_external_link')
            else:skipped['internal_transfer']+=1
        elif did and sid:block('multiple_documentary_links')
        elif did:
            due=dues.get(did)
            if (not due or due['direction']!=direction or kind not in ('operating','investing')
                or row['party_id'] is not None and row['party_id']!=due['party_id']):
                block('invoice_due_not_open_or_incompatible')
            else:due_rows[did].append(row)
        elif sid:
            item=debt_by_id.get(sid) if isinstance(sid,str) else None
            if not item or direction!='outgoing' or kind not in ('financing','operating'):
                block('debt_schedule_incompatible')
            elif not item['net_documentary_usable']:
                block('debt_schedule_net_unresolved')
            else:
                debt_caps[sid]=Decimal(item['total_remaining'])
                row.update(financing_id=item['financing_id'],schedule_version=item['schedule_version'],
                           debt_due_date=item['due_date'],debt_gross_due=item['total_due'],
                           debt_paid=item['total_paid'],debt_net_due=item['total_remaining'],
                           debt_balance_verified=False)
                debt_rows[sid].append(row)
        rows.append(row)
    for did,group in due_rows.items():
        if sum((Decimal(x['amount']) for x in group),ZERO)>Decimal(dues[did]['open']):
            for x in group:x.update(eligible=False,issue='invoice_due_overplanned')
    for sid,group in debt_rows.items():
        if sum((Decimal(x['amount']) for x in group),ZERO)>debt_caps[sid]:
            for x in group:x.update(eligible=False,issue='debt_net_due_overplanned')
    for item in debt['schedules']:
        group=debt_rows.get(item['schedule_id'],[])
        planned=entered(Decimal(x['amount']) for x in group if x['eligible'])
        item['explicit_linked_plan']=b.fmt(planned)
        item['remaining_not_explicitly_linked']=b.fmt(Decimal(item['total_remaining'])-(planned or ZERO)) if item['net_documentary_usable'] else None
    for item in items:
        group=due_rows.get(item['due_id'],[]) if item['due_id'] else []
        planned=entered(Decimal(x['amount']) for x in group if x['eligible'])
        item.update(explicit_linked_plan=b.fmt(planned),
                    remaining_not_explicitly_linked=b.fmt(Decimal(item['open'])-(planned or ZERO)))
    result=dict(engine=ENGINE,revision=body.revision,company_id=cid,scenario=ab.brief(scenario),
        year_id=year['id'],scope=body.scope,cutoff_period_id=body.cutoff_period_id,cutoff=cutoff.isoformat(),
        currency='MAD',months=[ab.brief(p) for _,_,p in future],flows=rows,open_items=items,
        commercial_aging=commercial_aging(items,cutoff),
        opening_review=opening_review.review(records,cid,year['id'],cutoff.isoformat()),debt_review=debt,
        skipped=dict(skipped),commercial_exclusions=exclusions,
        debt_documentary_reference_count=sum(bool(x['debt_schedule_id']) and x['eligible'] for x in rows),
        cash_balance_certified=False,production_authorized=False,
        note='Plan de flux natif futur uniquement. Les echeances ouvertes au cutoff sont un comparatif, jamais des flux ajoutes. Les liens dette sont plafonnes au reste documentaire net des remboursements effectifs approuves, sans certification du capital restant du. Les virements internes sont exclus du total societe. Aucun solde bancaire ni completude certifie.')
    result['digest']=sb.digest(result)
    return result


def daily_projection(src,months,opening,minimum):
    """End-of-day plan from exactly the same eligible flows as monthly totals.

    A confirmed month permits zero on days without planned flows. An unusable
    month exposes entered amounts only and breaks the balance chain. Same-day
    receipts and payments are netted together; no intraday ordering is assumed.
    """
    by_day=defaultdict(list)
    for flow in src['flows']:
        by_day[(flow['period_id'],flow['date'])].append(flow)
    days=[];balance=opening
    cutoff=pc.when(src['cutoff'])
    previous=cutoff
    for month in months:
        p=month['period'];start=pc.when(p['start_date']);end=pc.when(p['end_date'])
        if start!=previous+timedelta(days=1) or end<start:
            b.fail('Calendrier quotidien non continu.',503)
        if (end-cutoff).days>366:b.fail('Horizon quotidien superieur a 366 jours.',413)
        usable=month['coverage_usable']
        incoming=ZERO;outgoing=ZERO;count=0;blocked=0
        day=start
        while day<=end:
            raw=by_day.pop((p['id'],day.isoformat()),[])
            valid=[x for x in raw if x['eligible']]
            inc=entered(Decimal(x['amount']) for x in valid if x['direction']=='incoming')
            out=entered(Decimal(x['amount']) for x in valid if x['direction']=='outgoing')
            ci=(inc or ZERO) if usable else None
            co=(out or ZERO) if usable else None
            net=ci-co if usable else None
            begin=balance
            balance=begin+net if begin is not None and net is not None else None
            gap=max(ZERO,minimum-balance) if minimum is not None and balance is not None else None
            n=len(valid);errors=sum(bool(x['issue']) for x in raw)
            incoming+=inc or ZERO;outgoing+=out or ZERO;count+=n;blocked+=errors
            days.append(dict(period_id=p['id'],date=day.isoformat(),coverage_usable=usable,
                planned_incoming_entered=b.fmt(inc),planned_outgoing_entered=b.fmt(out),
                incoming=b.fmt(ci),outgoing=b.fmt(co),net_cash_flow=b.fmt(net),
                opening_cash=b.fmt(begin),closing_cash=b.fmt(balance),
                funding_gap_to_minimum=b.fmt(gap),eligible_flow_count=n,blocked_flow_count=errors))
            day+=timedelta(days=1)
        if (b.fmt(balance)!=month['closing_cash'] or count!=month['eligible_flow_count']
                or blocked!=month['blocked_flow_count']):
            b.fail('Conservation des flux quotidiens non respectee.',503)
        if usable and (incoming!=Decimal(month['incoming']) or outgoing!=Decimal(month['outgoing'])):
            b.fail('Totaux quotidiens et mensuels divergents.',503)
        previous=end
    if by_day:b.fail('Flux hors calendrier quotidien.',503)
    complete=opening is not None and all(m['coverage_usable'] for m in months)
    points=([(cutoff.isoformat(),opening)]+[(r['date'],Decimal(r['closing_cash'])) for r in days]) if complete else []
    low_date,low=min(points,key=lambda x:x[1]) if points else (None,None)
    gap=None if minimum is None or low is None else max(ZERO,minimum-low)
    first_shortfall=next((dt for dt,value in points if value<minimum),None) if minimum is not None else None
    return days,dict(daily_trajectory_complete=complete,daily_day_count=len(days),
        lowest_daily_cash=b.fmt(low),lowest_daily_cash_date=low_date,
        peak_daily_funding_gap=b.fmt(gap),peak_daily_funding_gap_date=low_date if gap is not None and gap>ZERO else None,
        first_daily_shortfall_date=first_shortfall)

def calculate(src,body):
    if src['digest']!=body.source_digest:b.fail('Sources modifiees : actualiser le plan.',409)
    if not body.opening_reason.strip():b.fail('Justifier le solde de depart, meme inconnu.')
    cov={x.period_id:x for x in body.coverage}
    if len(cov)!=len(body.coverage) or set(cov)!={p['id'] for p in src['months']}:
        b.fail('Confirmer chaque mois futur une seule fois.')
    if any(x.confirmed and not x.reason.strip() for x in body.coverage):
        b.fail('Justification de couverture obligatoire.')
    opening=None if body.opening_cash is None else amount(body.opening_cash,'signed')
    review=src['opening_review']
    if body.opening_basis=='controlled_book':
        if body.opening_review_digest!=review['digest']:b.fail('Diagnostic de solde modifie : recharger.',409)
        if not review['book_assumption_available'] or opening is None or opening!=Decimal(review['controlled_book_total']):
            b.fail('Solde comptable non reutilisable ou montant divergent.')
    elif body.opening_review_digest is not None:b.fail('Empreinte de reprise incompatible avec une hypothese manuelle.')
    minimum=None if body.minimum_cash is None else amount(body.minimum_cash)
    balance=opening;months=[]
    for p in src['months']:
        raw=[x for x in src['flows'] if x['period_id']==p['id']]
        valid=[x for x in raw if x['eligible']]
        issues=[x for x in raw if x['issue']]
        confirmed=cov[p['id']].confirmed and not issues
        inc=entered(Decimal(x['amount']) for x in valid if x['direction']=='incoming')
        out=entered(Decimal(x['amount']) for x in valid if x['direction']=='outgoing')
        # An absent direction means zero only after explicit confirmation
        # of full month coverage and no unresolved blocked documentary link.
        complete_in=(inc or ZERO) if confirmed else None
        complete_out=(out or ZERO) if confirmed else None
        net=complete_in-complete_out if confirmed else None
        begin=balance
        balance=begin+net if begin is not None and net is not None else None
        gap=max(ZERO,minimum-balance) if minimum is not None and balance is not None else None
        classes={}
        for k in CLASSES:
            part=[x for x in valid if x['flow_class']==k]
            val=entered((Decimal(x['amount']) if x['direction']=='incoming' else -Decimal(x['amount'])) for x in part)
            classes[k]=b.fmt((val or ZERO) if confirmed else val)
        months.append(dict(period=p,coverage_confirmed_by_operator=cov[p['id']].confirmed,
            coverage_usable=confirmed,coverage_reason=cov[p['id']].reason,blocked_flow_count=len(issues),
            planned_incoming_entered=b.fmt(inc),planned_outgoing_entered=b.fmt(out),
            incoming=b.fmt(complete_in),outgoing=b.fmt(complete_out),net_cash_flow=b.fmt(net),
            net_by_class=classes,opening_cash=b.fmt(begin),closing_cash=b.fmt(balance),
            funding_gap_to_minimum=b.fmt(gap),eligible_flow_count=len(valid)))
    complete=all(m['coverage_usable'] for m in months)
    ending=balance
    # Funding measured at cutoff and month ends, not intra-month.
    gaps=([max(ZERO,minimum-opening)]+[Decimal(m['funding_gap_to_minimum']) for m in months]
          if complete and opening is not None and minimum is not None and ending is not None else None)
    days,daily_metrics=daily_projection(src,months,opening,minimum)
    result=dict(engine=ENGINE,source_digest=src['digest'],assumptions_digest=sb.digest(body.model_dump(exclude={'report_digest','format'})),cutoff=src['cutoff'],currency='MAD',
        opening_cash=b.fmt(opening),opening_reason=body.opening_reason,opening_basis=body.opening_basis,
        opening_review_digest=review['digest'],opening_book_total=review['controlled_book_total'],
        minimum_cash=b.fmt(minimum),
        months=months,days=days,metrics=dict(total_incoming=b.fmt(sum((Decimal(m['incoming']) for m in months),ZERO)) if complete else None,
            total_outgoing=b.fmt(sum((Decimal(m['outgoing']) for m in months),ZERO)) if complete else None,
            closing_cash=b.fmt(ending),peak_funding_gap=b.fmt(max(gaps)) if gaps is not None else None,
            months_with_usable_coverage=sum(m['coverage_usable'] for m in months),
            future_month_count=len(months),**daily_metrics),coverage_confirmed_by_operator=complete,
        cash_balance_certified=False,assumptions_persisted=False,production_authorized=False,
        note='Simulation de tresorerie : solde initial justifie + encaissements - decaissements. Un mois incomplet interrompt la chaine de soldes. Besoins de financement distingues : cutoff et fins de mois, puis cutoff et fins de jour selon les dates prevues. Les flux du meme jour sont compenses sans ordre intrajournalier. Le besoin quotidien reste inconnu si la trajectoire est incomplete. Pas de financement automatique, ni conversion du rolling forecast de resultat en flux de tresorerie.')
    result['digest']=sb.digest(result)
    return result

@router.post('/workspaces/{wid}/cash-forecast/source',dependencies=[Depends(c.write_guard)])
def preview(wid:str,body:Selection,request:Request,response:Response,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        sp,_,state=b._space(conn,wid,user,request,body.revision)
        c.ensure_record_index(conn,sp)
        response.headers['Cache-Control']='no-store'
        return source(state,sp['company_id'],body)

@router.post('/workspaces/{wid}/cash-forecast/calculate',dependencies=[Depends(c.write_guard)])
def compute(wid:str,body:Calculation,request:Request,response:Response,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        sp,_,state=b._space(conn,wid,user,request,body.revision)
        c.ensure_record_index(conn,sp)
        response.headers['Cache-Control']='no-store'
        return calculate(source(state,sp['company_id'],body),body)


class CashSave(b.StrictBody):
    calculation:Calculation
    reference:Annotated[StrictStr,Field(min_length=1,max_length=200)]
    expected_version:StrictInt=Field(ge=0,le=store.MAX_VERSIONS)
    preview_digest:Digest

class CashLoad(Selection):
    version_no:StrictInt=Field(ge=1,le=store.MAX_VERSIONS)

class CashCompare(Selection):
    base_version:StrictInt=Field(ge=1,le=store.MAX_VERSIONS)
    target_version:StrictInt=Field(ge=1,le=store.MAX_VERSIONS)


@router.post('/workspaces/{wid}/cash-forecast/save',dependencies=[Depends(c.write_guard)])
def save(wid:str,body:CashSave,request:Request,response:Response,user=Depends(c.require_user)):
    q=body.calculation
    with c.engine().begin() as conn:
        sp,role,state=b._space(conn,wid,user,request,q.revision)
        if role not in ('editor','reviewer'):b.fail('Lecture seule.',403)
        c.ensure_record_index(conn,sp)
        src=source(state,sp['company_id'],q);result=calculate(src,q)
        row,receipt=store.create(state,src,q.model_dump(),result,body.reference,body.expected_version,
            body.preview_digest,user['id'],c.record_map(state))
        committed=c.commit_workspace(conn,sp,role,user,state,server_cash_forecast_id=row['id'])
        response.headers['Cache-Control']='no-store'
        return dict(receipt=receipt,revision=committed['revision'],production_authorized=False)


def historical_context(conn,wid,user,request,body):
    sp,_,state=b._space(conn,wid,user,request,body.revision)
    c.ensure_record_index(conn,sp)
    return c.record_map(state),store.scope(sp['company_id'],body.scenario_id,body.cutoff_period_id,body.scope)


@router.post('/workspaces/{wid}/cash-forecast/history',dependencies=[Depends(c.write_guard)])
def history(wid:str,body:Selection,request:Request,response:Response,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        records,key=historical_context(conn,wid,user,request,body)
        response.headers['Cache-Control']='no-store'
        return store.history(records,key)


@router.post('/workspaces/{wid}/cash-forecast/load',dependencies=[Depends(c.write_guard)])
def load(wid:str,body:CashLoad,request:Request,response:Response,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        records,key=historical_context(conn,wid,user,request,body)
        response.headers['Cache-Control']='no-store'
        return store.load(records,key,body.version_no)


@router.post('/workspaces/{wid}/cash-forecast/compare',dependencies=[Depends(c.write_guard)])
def compare(wid:str,body:CashCompare,request:Request,response:Response,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        records,key=historical_context(conn,wid,user,request,body)
        response.headers['Cache-Control']='no-store'
        return store.compare(records,key,body.base_version,body.target_version)
