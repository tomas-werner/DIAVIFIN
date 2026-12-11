"""V5 investment and financing budgets on native planning records.

One MAD scenario / fiscal year; no new SQL table, actual accounting entry,
or approval. CAPEX is an acquisition plan, NOT assumed to be a payment.
Straight-line monthly depreciation, zero residual; start the commissioning
month if commissioned on day 1, otherwise the next month. This is a planning
convention, not a statutory or tax amortization rule.
Loans: one draw, nominal fixed annual rate / 12, month-end planning basis
(first interest/payment in the month following draw), interest paid during
principal grace, no fees or capitalization. Only explicit supported methods.
Existing assets/debt and payment terms need separate opening inputs.
"""
from collections import defaultdict
from decimal import Decimal, ROUND_HALF_UP, localcontext
from datetime import date, datetime, timezone
from typing import Annotated
from uuid import uuid4
import calendar

from fastapi import APIRouter, Depends, Request, Response
from pydantic import Field, StrictStr
from . import budget_builder as b, collaboration as c, accounting_ledger as l
from . import planning_controls as pc, statement_builder as sb, analytic_budget as ab

router=APIRouter(prefix='/api/collab',tags=['capital-budget'])
ENGINE='diavifin.capital-budget.v5.design.v1'
CAPEX='planning.capex_plan'
FIN='planning.financing_plan'
Z=Decimal(0)
MAX_MONTHS=600
MAX_SOURCES=250
DEBT_TYPES={'loan','debt','bank_loan'}
EQUITY_TYPES={'equity','capital'}
METHODS={'constant_principal','annuity','bullet'}

class ExpenseMapping(b.StrictBody):
    source_id: b.ID
    account_id: b.ID
    project_id: b.ID | None=None
    cost_center_id: b.ID | None=None

class Proposal(b.Selection):
    mappings: Annotated[list[ExpenseMapping],Field(max_length=MAX_SOURCES)]=Field(default_factory=list)

class Apply(Proposal):
    digest: Annotated[StrictStr,Field(pattern=r'^[a-f0-9]{64}$')]

def q(n):
    v=n.quantize(b.CENT,rounding=ROUND_HALF_UP)
    pc.amount(str(v))
    return v if v else Z.quantize(b.CENT)

def money(v):
    n=pc.amount(v,'money')
    if n!=n.quantize(b.CENT):
        b.fail('Montant en centimes exacts requis.')
    return q(n)

def integer(v,minimum,maximum):
    n=pc.amount(v,'money')
    if n!=n.to_integral_value() or not minimum<=n<=maximum:
        b.fail('Durée ou différé hors limites.')
    return int(n)

def month(dt):
    return dt.year*12+dt.month-1

def month_end(index):
    year,m0=divmod(index,12)
    return date(year,m0+1,calendar.monthrange(year,m0+1)[1])

def monthly_parts(amount,count):
    units=int(amount*100)
    base,remainder=divmod(units,count)
    return [Decimal(base+int(i<remainder)).scaleb(-2) for i in range(count)]

def investment(v):
    acquired=pc.when(v.get('planned_date'))
    amount=money(v.get('amount'))
    commissioned=v.get('commissioning_date')
    life=v.get('useful_life_months')
    if not commissioned or life in (None,''):
        return dict(acquisition_date=str(acquired),amount=b.fmt(amount),
                    depreciation_available=False,reason='missing_commissioning_or_life',schedule=[])
    start=pc.when(commissioned)
    if start<acquired:
        b.fail('Mise en service antérieure à l’acquisition.')
    count=integer(life,1,MAX_MONTHS)
    first=month(start)+(start.day!=1)
    parts=monthly_parts(amount,count)
    balance=amount;rows=[]
    for i,part in enumerate(parts):
        balance-=part
        rows.append(dict(date=str(month_end(first+i)),depreciation=b.fmt(part),remaining_book_value=b.fmt(balance)))
    return dict(acquisition_date=str(acquired),amount=b.fmt(amount),commissioning_date=str(start),
                useful_life_months=count,depreciation_available=True,schedule=rows)

def financing(v):
    drawn=pc.when(v.get('draw_date'))
    principal=money(v.get('amount'))
    kind=v.get('financing_type')
    if kind in EQUITY_TYPES:
        if any(v.get(k) not in (None,'') for k in ('maturity_date','repayment_frequency','amortization_method')) or any(
            pc.amount(v[k],'money')!=0 for k in ('annual_rate','grace_months') if v.get(k) not in (None,'')):
            b.fail('Apport en capital : aucun échéancier de dette.')
        return dict(kind='equity',draw_date=str(drawn),amount=b.fmt(principal),schedule=[])
    if kind not in DEBT_TYPES:
        b.fail('Type de financement non pris en charge : loan, debt, bank_loan, equity ou capital.')
    maturity=pc.when(v.get('maturity_date'))
    count=month(maturity)-month(drawn)
    if maturity!=month_end(month(maturity)) or not 1<=count<=MAX_MONTHS:
        b.fail('Échéance de fin de mois, postérieure au mois du tirage, durée maximale 600 mois.')
    if v.get('repayment_frequency')!='monthly' or v.get('amortization_method') not in METHODS:
        b.fail('Échéancier mensuel explicite : constant_principal, annuity ou bullet.')
    method=v['amortization_method']
    grace=integer(v.get('grace_months') if v.get('grace_months') not in (None,'') else 0,0,count-1)
    annual=pc.amount(v.get('annual_rate'),'rate')
    repay_count=count-grace
    balance=principal;rows=[]
    # Decimal annuity with sufficient precision; final payment clears the
    # exact remaining principal after monthly cent rounding.
    with localcontext() as ctx:
        ctx.prec=50
        rate=annual/12
        if method=='annuity':
            payment=q(principal/repay_count if rate==0 else principal*rate/(1-(1+rate)**(-repay_count)))
        else:
            payment=None
        parts=monthly_parts(principal,repay_count) if method=='constant_principal' else []
        for i in range(1,count+1):
            opening=balance
            interest=q(opening*rate)
            if i<=grace or method=='bullet' and i<count:
                capital=Z
            elif i==count:
                capital=balance
            elif method=='constant_principal':
                capital=parts[i-grace-1]
            else:
                capital=min(balance,max(Z,payment-interest))
            balance-=capital
            rows.append(dict(date=str(month_end(month(drawn)+i)),opening_principal=b.fmt(opening),
                             principal=b.fmt(q(capital)),interest=b.fmt(interest),
                             installment=b.fmt(q(capital+interest)),remaining_principal=b.fmt(balance)))
    return dict(kind='debt',draw_date=str(drawn),maturity_date=str(maturity),amount=b.fmt(principal),
                annual_rate=b.fmt(annual),method=method,grace_months=grace,schedule=rows)

def report(state,cid,body):
    rec,co,s,y,periods=b.horizon(state,cid,body.scenario_id)
    months={month(a):p['id'] for a,_,p in periods}
    start,end=periods[0][0],periods[-1][1]
    sources=[];outside=[]
    for form,r in rec.values():
        if form not in (CAPEX,FIN) or r.get('deleted') or r['values'].get('scenario_id')!=s['id']:
            continue
        v=r['values']
        if r.get('company')!=cid or r.get('year')!=y['id'] or r['status'] not in b.WORK or v.get('currency_code')!='MAD':
            b.fail('Source hors société, exercice, devise ou statut exploitable.')
        dt=pc.when(v.get('planned_date' if form==CAPEX else 'draw_date'))
        if dt<start:
            # Not safe to silently exclude an earlier asset/loan that could
            # produce current-year depreciation or interest.
            b.fail('Source antérieure à l’horizon : renseigner les soldes et échéanciers d’ouverture séparément.')
        if dt>end:
            outside.append(r['id']);continue
        if form==CAPEX and v.get('project_id'):
            l.row('core.project',rec,v['project_id'],cid)
        item=investment(v) if form==CAPEX else financing(v)
        sources.append(dict(source_id=r['id'],form=form,label=v.get('label'),source_status=r['status'],
                            source_sha256=sb.digest(r),project_id=v.get('project_id') or None,**item))
    if len(sources)+len(outside)>MAX_SOURCES:
        b.fail('Trop de sources CAPEX/financement.',413)
    sources.sort(key=lambda x:x['source_id'])
    known={x['source_id']:x for x in sources}
    # Empty family stays unknown; periods with an explicitly modelled source
    # and no movement have a known zero for THAT source only.
    capex=[x for x in sources if x['form']==CAPEX]
    debt=[x for x in sources if x.get('kind')=='debt']
    equity=[x for x in sources if x.get('kind')=='equity']
    dep_complete=bool(capex) and all(x['depreciation_available'] for x in capex)
    totals={pid:defaultdict(lambda:Z) for pid in months.values()}
    monthly_expenses=defaultdict(list)
    for x in sources:
        dt=pc.when(x['acquisition_date'] if x['form']==CAPEX else x['draw_date'])
        field='acquisitions' if x['form']==CAPEX else 'debt_draws' if x['kind']=='debt' else 'equity_contributions'
        totals[months[month(dt)]][field]+=Decimal(x['amount'])
        for line in x['schedule']:
            pid=months.get(month(pc.when(line['date'])))
            if pid is None:continue
            if x['form']==CAPEX:
                totals[pid]['depreciation']+=Decimal(line['depreciation'])
                monthly_expenses[x['source_id']].append((pid,Decimal(line['depreciation'])))
            else:
                for key in ('principal','interest','installment'):
                    totals[pid][key]+=Decimal(line[key])
                monthly_expenses[x['source_id']].append((pid,Decimal(line['interest'])))
    def has(k):
        return bool(capex) if k=='acquisitions' else dep_complete if k=='depreciation' else bool(equity) if k=='equity_contributions' else bool(debt)
    fields=('acquisitions','depreciation','debt_draws','equity_contributions','principal','interest','installment')
    monthly=[dict(period_id=pid,**{k:b.fmt(q(totals[pid][k])) if has(k) else None for k in fields}) for pid in months.values()]
    summary={k:b.fmt(q(sum((totals[pid][k] for pid in months.values()),Z))) if has(k) else None for k in fields}
    # Explicitly map depreciation and interest ONLY to accounting expense
    # budgets. Draws, CAPEX and principal repayments are not CPC expenses.
    native,other=b.native_rows(rec,co,s,y,periods,body.plan_type)
    groups=defaultdict(list);mapped=set()
    for m in sorted(body.mappings,key=lambda x:x.source_id):
        x=known.get(m.source_id)
        if not x or m.source_id in mapped or x.get('kind')=='equity' or x['form']==CAPEX and not x['depreciation_available']:
            b.fail('Affectation absente, dupliquée ou source de charge non calculable.')
        mapped.add(m.source_id)
        if x['project_id'] and x['project_id']!=m.project_id:
            b.fail('Projet différent de la source CAPEX.')
        key,code=b.grain(rec,cid,m.account_id,m.project_id,m.cost_center_id)
        l.line_axes(rec,{'project_id':m.project_id,'cost_center_id':m.cost_center_id},cid,new_assignment=True)
        if not code.startswith('619' if x['form']==CAPEX else '631'):
            b.fail('Compte 619 de dotations ou 631 de charges d’intérêts requis.')
        for pid,amount in monthly_expenses[m.source_id]:
            groups[(pid,*key)].append(dict(source_id=m.source_id,source_sha256=x['source_sha256'],amount=b.fmt(amount)))
    lines=[];conflicts=[]
    for (pid,aid,project,center),items in sorted(groups.items()):
        key=(pid,aid,project,center)
        if key in native:
            conflicts.append(dict(kind='existing_monthly_line',record_id=native[key][0]['id']))
        overlaps=[r['id'] for r in other if (r['account_id'],r['project_id'] or '',r['cost_center_id'] or '')==(aid,project,center)]
        if overlaps:conflicts.append(dict(kind='non_monthly_source',record_ids=sorted(overlaps),period_id=pid))
        trace='CAPEX/financement | '+sb.digest(items)+' | Sources : '+','.join(x['source_id'] for x in items)
        if len(trace)>4000:b.fail('Trop de sources regroupées.',413)
        lines.append(dict(scenario_id=s['id'],period_id=pid,account_id=aid,project_id=project or None,
            cost_center_id=center or None,plan_type=body.plan_type,currency_code='MAD',fx_rate_to_base='1',
            amount=b.fmt(q(sum((Decimal(x['amount']) for x in items),Z))),justification=trace))
    eligible={x['source_id'] for x in sources if x.get('kind')=='debt' or x.get('depreciation_available')}
    editable=s['status']=='draft' and not pc.closed(y) and not any(pc.closed(p) for _,_,p in periods)
    result=dict(engine=ENGINE,company_id=cid,scenario_id=s['id'],year_id=y['id'],revision=body.revision,
        plan_type=body.plan_type,currency='MAD',periods=[ab.brief(p) for _,_,p in periods],sources=sources,
        outside_horizon=sorted(outside),monthly=monthly,summary=summary,
        depreciation_sources_incomplete=[x['source_id'] for x in capex if not x['depreciation_available']],
        unmapped_expense_sources=sorted(eligible-mapped),lines=lines,conflicts=conflicts,
        can_create=editable and bool(lines) and not conflicts,production_authorized=False,
        complete_budget_certified=False,
        note='Nouveaux investissements et financements saisis uniquement. Amortissement linéaire mensuel à partir du premier mois complet, valeur résiduelle nulle. Dette à taux fixe, intérêt nominal/12, échéances fin de mois à partir du mois suivant le tirage. Acquisition ≠ décaissement ; soldes d’ouverture, fiscalité, frais, TVA et délais de paiement non inclus.')
    result['digest']=sb.digest(result)
    return result

@router.post('/workspaces/{wid}/capital-budget/report',dependencies=[Depends(c.write_guard)])
def calculate(wid:str,body:Proposal,request:Request,response:Response,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        sp,_,state=b._space(conn,wid,user,request,body.revision)
        response.headers['Cache-Control']='no-store'
        return report(state,sp['company_id'],body)

@router.post('/workspaces/{wid}/capital-budget/create-drafts',dependencies=[Depends(c.write_guard)])
def create(wid:str,body:Apply,request:Request,response:Response,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        sp,role,state=b._space(conn,wid,user,request,body.revision)
        if role not in ('editor','reviewer'):b.fail('Lecture seule.',403)
        result=report(state,sp['company_id'],body)
        if result['digest']!=body.digest or not result['can_create']:
            b.fail('Prévision modifiée, verrouillée ou déjà saisie.',409)
        stamp=datetime.now(timezone.utc).isoformat();ids=[]
        for values in result['lines']:
            rid=str(uuid4());ids.append(rid)
            state['rows'].setdefault(b.LINE,[]).append(dict(id=rid,company=sp['company_id'],year=result['year_id'],
                status='draft',version=1,created=stamp,updated=stamp,values=values))
        committed=c.commit_workspace(conn,sp,role,user,state)
        response.headers['Cache-Control']='no-store'
        return dict(revision=committed['revision'],created_count=len(ids),record_ids=ids,status='draft',
                    production_authorized=False)
