"""V5 working-capital and treasury budget, native pilot records, read only.

One fiscal year/scenario in MAD, monthly target balances. Derived forecast
and stored manual cash plan are deliberately separate alternatives.
No payment scheduling from DSO/DPO averages, statutory tax calculation,
actual ledger entry, automatic approval or persistence. All monetary
inputs are net of recoverable VAT; gross VAT cash movements are excluded.
The forecast covers selected modeled flows, not a certified cash balance.
"""
from collections import defaultdict, Counter
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request, Response
from pydantic import Field, StrictStr
from . import budget_builder as b, capital_budget as cap
from . import collaboration as c, accounting_ledger as l
from . import planning_controls as pc, statement_builder as sb, analytic_budget as ab

router=APIRouter(prefix='/api/collab',tags=['working-capital-budget'])
ENGINE='diavifin.working-capital-budget.v5.design.v1'
DRIVER='planning.working_capital_driver'
CASH='planning.cash_flow_plan'
Z=Decimal(0)
MONEY=Annotated[StrictStr,Field(pattern=r'^[0-9]{1,12}(\.[0-9]{1,2})?$',max_length=15)]
SIGNED=Annotated[StrictStr,Field(pattern=r'^-?[0-9]{1,12}(\.[0-9]{1,2})?$',max_length=16)]
REASON=Annotated[StrictStr,Field(min_length=1,max_length=500)]
CATEGORIES=('sales','consumption','cash_expense','excluded')

class Opening(b.StrictBody):
    cash: SIGNED
    receivables: MONEY
    inventory: MONEY
    suppliers: MONEY

class AccountMapping(b.StrictBody):
    account_id: b.ID
    category: Literal['sales','consumption','cash_expense','excluded']
    justification: REASON

class CapexPayment(b.StrictBody):
    source_id: b.ID
    expected_date: Annotated[StrictStr,Field(pattern=r'^[0-9]{4}-[0-9]{2}-[0-9]{2}$')]
    amount: MONEY

class AdditionalFlows(b.StrictBody):
    # Explicit amounts for flows absent from the modelled sales/costs/new
    # capital sources. Zero must be supplied, not inferred from absence.
    period_id: b.ID
    operating_in: MONEY
    operating_out: MONEY
    investing_in: MONEY
    investing_out: MONEY
    financing_in: MONEY
    financing_out: MONEY
    justification: REASON

class Derived(b.Selection):
    opening: Opening
    accounts: Annotated[list[AccountMapping],Field(min_length=1,max_length=500)]
    capex_payments: Annotated[list[CapexPayment],Field(max_length=1000)]
    additional_flows: Annotated[list[AdditionalFlows],Field(min_length=1,max_length=12)]
    no_overlap_confirmed: Literal[True]

class Manual(b.Selection):
    opening_cash: SIGNED

def q(v):
    return cap.q(v)

def money(v,signed=False):
    d=pc.amount(v,'signed' if signed else 'money')
    if d!=d.quantize(b.CENT):b.fail('Montant en centimes exacts requis.')
    return q(d)

def formatted(values):
    return {k:b.fmt(q(v)) for k,v in values.items()}

def wcapital(rec,cid,scenario,year,periods):
    ids={p['id'] for _,_,p in periods};result={}
    for form,r in rec.values():
        if form!=DRIVER or r.get('deleted') or r['values'].get('scenario_id')!=scenario['id']:continue
        v=r['values']
        p=l.row(l.PERIOD,rec,v.get('period_id'),cid,year['id'])
        if r.get('company')!=cid or r.get('year')!=year['id'] or r['status'] not in b.WORK:
            b.fail('Hypothèse BFR hors périmètre.')
        if p['id'] not in ids:b.fail('Hypothèse BFR non mensuelle ou hors horizon : isoler les hypothèses alternatives.')
        if p['id'] in result:b.fail('Une seule hypothèse BFR par mois.')
        for key in ('collection_profile','payment_profile'):
            if v.get(key) not in (None,'',{},[],'{}','[]','null'):
                b.fail('Profil d’échéances présent : la méthode DSO/DPO ne le remplace pas.')
        bad=v.get('bad_debt_ratio')
        if bad not in (None,'') and pc.amount(bad,'rate')!=0:
            b.fail('Pertes clients à modéliser séparément ; ratio de créances douteuses non nul.')
        days={}
        for key in ('dso_days','dpo_days','dio_days'):
            n=pc.amount(v.get(key),'money')
            if n>3650:b.fail('Délai BFR hors limites.')
            days[key]=n
        result[p['id']]=dict(values=days,source_id=r['id'],source_sha256=sb.digest(r))
    if set(result)!=ids:b.fail('Renseigner DSO, DPO et DIO pour chaque mois, y compris les zéros.')
    return result

def account_projection(rec,co,s,y,periods,body):
    native,other=b.native_rows(rec,co,s,y,periods,body.plan_type)
    if any(b.grain(rec,co['id'],r['account_id'],r['project_id'],r['cost_center_id'])[1][0] in '67' for r in other):
        b.fail('Lignes de gestion non mensuelles présentes : résoudre leur grain avant projection.')
    mapping={}
    for m in body.accounts:
        if m.account_id in mapping or not m.justification.strip():
            b.fail('Affectation de compte dupliquée ou justification absente.')
        account=l.row(l.ACCOUNT,rec,m.account_id,co['id']);code=l.val(account,'code')
        if not isinstance(code,str) or not code.startswith(('6','7')):
            b.fail('Affecter uniquement les comptes de gestion.')
        if m.category=='sales' and not code.startswith(('711','712')):
            b.fail('Compte 711/712 requis pour les ventes.')
        if m.category=='consumption' and not code.startswith(('611','612')):
            b.fail('Compte 611/612 requis pour les consommations.')
        if m.category=='cash_expense' and (not code.startswith('6') or code.startswith(('619','631','639','659'))):
            b.fail('Dotations, intérêts et reprises de provision à traiter hors charges décaissées immédiates.')
        mapping[m.account_id]=m
    ids={p['id'] for _,_,p in periods}
    all_grains=defaultdict(set);values={pid:defaultdict(lambda:Z) for pid in ids};proof=[]
    for (pid,aid,project,center),(r,amount,code) in native.items():
        if code[0] not in '67':continue
        m=mapping.get(aid)
        if m is None:b.fail('Compte de gestion sans catégorie : '+code)
        all_grains[(aid,project,center)].add(pid)
        amount=money(str(amount),signed=True)
        if m.category=='sales' and amount>0 or m.category in ('consumption','cash_expense') and amount<0:
            b.fail('Montant de gestion de signe incompatible : '+code)
        values[pid][m.category]+= -amount if m.category=='sales' else amount
        proof.append(dict(id=r['id'],sha256=sb.digest(r),period_id=pid,account_id=aid,
                          account_code=code,category=m.category,amount=b.fmt(amount),justification=m.justification))
    if {x[0] for x in all_grains}!=set(mapping):
        b.fail('Affectation de compte sans ligne budgétaire ou budget absent.')
    if any(seen!=ids for seen in all_grains.values()):
        b.fail('Postes mensuels incomplets : saisir zéro explicitement ou compléter les montants.')
    # Require explicit source rows for all three modeled categories. This
    # avoids turning a missing sales or cost budget into an assumed zero.
    if not {'sales','consumption','cash_expense'}<={m.category for m in mapping.values()}:
        b.fail('Ventes, consommations et autres charges décaissables doivent être renseignées, même à zéro.')
    return values,sorted(proof,key=lambda x:x['id'])

def capital_projection(state,cid,body,periods):
    report=cap.report(state,cid,cap.Proposal(revision=body.revision,scenario_id=body.scenario_id,plan_type=body.plan_type))
    ids={p['id'] for _,_,p in periods}
    month_lookup={cap.month(a):p['id'] for a,_,p in periods}
    investments={x['source_id']:x for x in report['sources'] if x['form']==cap.CAPEX}
    paid=defaultdict(lambda:Z);monthly=defaultdict(lambda:Z);seen=set();schedule=[]
    for item in sorted(body.capex_payments,key=lambda x:(x.source_id,x.expected_date)):
        source=investments.get(item.source_id)
        if source is None:b.fail('Décaissement CAPEX sans acquisition correspondante.')
        dt=pc.when(item.expected_date);amount=money(item.amount)
        if dt<pc.when(source['acquisition_date']) or (item.source_id,dt) in seen:
            b.fail('Paiement CAPEX anticipé ou doublon de date : échéancier explicite distinct requis.')
        seen.add((item.source_id,dt));paid[item.source_id]+=amount
        pid=month_lookup.get(cap.month(dt))
        if pid is not None:monthly[pid]+=amount
        schedule.append(dict(source_id=item.source_id,date=str(dt),period_id=pid,amount=b.fmt(amount)))
    if any(paid[rid]!=Decimal(x['amount']) or not any(p['source_id']==rid for p in schedule)
           for rid,x in investments.items()):
        b.fail('Échéancier de paiement explicite et intégral requis pour chaque acquisition, y compris hors horizon.')
    result={}
    for r in report['monthly']:
        pid=r['period_id']
        if pid not in ids:b.fail('Horizon capital divergent.')
        # No source for a new financing family means no MODELLED new
        # financing flow, not proof that no real obligation exists.
        result[pid]=dict(capex_cash=monthly[pid],
            debt_draws=Decimal(r['debt_draws'] or '0'),
            equity_contributions=Decimal(r['equity_contributions'] or '0'),
            new_principal=Decimal(r['principal'] or '0'),new_interest=Decimal(r['interest'] or '0'))
    return result,report['digest'],schedule,report['outside_horizon']

def direct(state,cid,body):
    rec,co,s,y,periods=b.horizon(state,cid,body.scenario_id)
    drivers=wcapital(rec,cid,s,y,periods)
    accounts,account_proof=account_projection(rec,co,s,y,periods,body)
    capital,capital_proof,payments,capital_outside=capital_projection(state,cid,body,periods)
    ids={p['id'] for _,_,p in periods}
    other={}
    fields=('operating_in','operating_out','investing_in','investing_out','financing_in','financing_out')
    for item in body.additional_flows:
        if item.period_id not in ids or item.period_id in other or not item.justification.strip():
            b.fail('Flux complémentaires dupliqués, hors horizon ou sans justification.')
        other[item.period_id]={k:money(getattr(item,k)) for k in fields}
    if set(other)!=ids:b.fail('Renseigner les flux complémentaires de chaque mois, même à zéro.')
    cash=money(body.opening.cash,signed=True)
    ar=money(body.opening.receivables);stock=money(body.opening.inventory);ap=money(body.opening.suppliers)
    opening_bfr=ar+stock-ap;start_cash=cash;rows=[]
    for a,z,p in periods:
        pid=p['id'];days=Decimal((z-a).days+1)
        d=drivers[pid]['values'];budget=accounts[pid];extra=other[pid];fin=capital[pid]
        sales=budget['sales'];consumption=budget['consumption'];expense=budget['cash_expense']
        ar_end=q(sales*d['dso_days']/days)
        stock_end=q(consumption*d['dio_days']/days)
        purchase=q(consumption+stock_end-stock)
        if purchase<0:b.fail('Cible de stock incompatible avec une politique d’achats non négatifs.')
        ap_end=q(purchase*d['dpo_days']/days)
        receipts=q(ar+sales-ar_end)
        supplier_payments=q(ap+purchase-ap_end)
        if receipts<0 or supplier_payments<0:
            b.fail('Cible DSO/DPO irréalisable avec les flux du mois : utiliser un échéancier détaillé.')
        bfr=ar_end+stock_end-ap_end;previous_bfr=ar+stock-ap
        delta_bfr=bfr-previous_bfr
        # Exact identity for this simplified cash bridge, before other
        # immediate cash expenses and complementary flows.
        if receipts-supplier_payments!=sales-consumption-delta_bfr:
            raise RuntimeError('Working capital cash bridge mismatch')
        operating=receipts-supplier_payments-expense-fin['new_interest']+extra['operating_in']-extra['operating_out']
        investing=-fin['capex_cash']+extra['investing_in']-extra['investing_out']
        financing=fin['debt_draws']+fin['equity_contributions']-fin['new_principal']+extra['financing_in']-extra['financing_out']
        closing=cash+operating+investing+financing
        rows.append(dict(period_id=pid,start=str(a),end=str(z),days=int(days),
            driver_id=drivers[pid]['source_id'],driver_sha256=drivers[pid]['source_sha256'],
            **{k:b.fmt(v) for k,v in d.items()},
            **formatted(dict(sales=sales,consumption=consumption,cash_expenses=expense,excluded_signed_budget=budget['excluded'],
            receivables_open=ar,receivables_close=ar_end,inventory_open=stock,inventory_close=stock_end,
            suppliers_open=ap,suppliers_close=ap_end,purchases=purchase,bfr_open=previous_bfr,bfr_close=bfr,
            delta_bfr=delta_bfr,customer_receipts=receipts,supplier_payments=supplier_payments,
            **fin,**extra,cfo=operating,cfi=investing,cff=financing,cash_open=cash,cash_close=closing,
            cash_need=max(Z,-closing)))))
        ar,stock,ap,cash=ar_end,stock_end,ap_end,closing
    totals={k:sum((Decimal(r[k]) for r in rows),Z) for k in
            ('sales','consumption','purchases','customer_receipts','supplier_payments','cfo','cfi','cff','capex_cash','new_interest','new_principal')}
    totals.update(cash_open=start_cash,cash_close=cash,bfr_open=opening_bfr,bfr_close=ar+stock-ap,
                  delta_bfr=ar+stock-ap-opening_bfr,
                  peak_need=max([Z,-start_cash,*[-Decimal(r['cash_close']) for r in rows]]))
    result=dict(engine=ENGINE,mode='derived',revision=body.revision,company_id=cid,scenario_id=s['id'],year_id=y['id'],
        currency='MAD',plan_type=body.plan_type,monthly=rows,summary=formatted(totals),
        account_sources=account_proof,capital_digest=capital_proof,capex_payments=payments,
        capital_outside_horizon=capital_outside,additional_flows=[x.model_dump() for x in body.additional_flows],
        manual_cash_plan_included=False,complete_budget_certified=False,production_authorized=False,
        note='Simulation de cibles mensuelles, pas échéancier individuel. Clients = ventes × DSO / jours ; stocks = consommations × DIO / jours ; fournisseurs = achats × DPO / jours. Intérêts des nouvelles dettes classés en exploitation par convention de simulation. Les flux complémentaires sont supposés distincts sur déclaration de l’utilisateur. TVA, fiscalité, créances douteuses et obligations d’ouverture non calculées automatiquement. Besoin mesuré aux bornes des mois.')
    result['digest']=sb.digest(result)
    return result

def manual(state,cid,body):
    rec,co,s,y,periods=b.horizon(state,cid,body.scenario_id)
    dates={p['id']:(a,z) for a,z,p in periods};groups=defaultdict(list);outside=[]
    links=Counter()
    for form,r in rec.values():
        if form!=CASH or r.get('deleted') or r['values'].get('scenario_id')!=s['id']:continue
        v=r['values']
        if r.get('company')!=cid or r.get('year')!=y['id'] or r['status'] not in b.WORK:
            b.fail('Flux hors périmètre.')
        p=l.row(l.PERIOD,rec,v.get('period_id'),cid,y['id']);dt=pc.when(v.get('expected_date'))
        if p['id'] not in dates:
            outside.append(r['id']);continue
        a,z=dates[p['id']]
        if not a<=dt<=z or v.get('currency_code')!='MAD':
            b.fail('Date ou devise de trésorerie incompatible.')
        pc.same_unit(v,co)
        category=v.get('flow_class');direction=v.get('direction')
        if category not in ('operating','investing','financing','internal_transfer') or direction not in ('incoming','outgoing'):
            b.fail('Nature ou sens du flux invalide.')
        amount=money(v.get('amount'))
        for key,table in (('invoice_due_id','operations.invoice_due'),('debt_schedule_id','treasury.debt_schedule')):
            if v.get(key):
                l.row(table,rec,v[key],cid)
                links[(key,v[key])]+=1
        groups[p['id']].append(dict(id=r['id'],sha256=sb.digest(r),date=str(dt),label=v.get('label'),
            flow_class=category,direction=direction,amount=b.fmt(amount),invoice_due_id=v.get('invoice_due_id'),
            debt_schedule_id=v.get('debt_schedule_id')))
    if sum(map(len,groups.values()))+len(outside)>10000:b.fail('Plan de trésorerie trop volumineux.',413)
    cash=money(body.opening_cash,signed=True);rows=[]
    for a,z,p in periods:
        source=sorted(groups[p['id']],key=lambda x:(x['date'],x['id']))
        # Absence of all rows in a month is not a forecast of zero.
        sums={key:Z for key in ('operating','investing','financing','internal_transfer')}
        for r in source:
            sums[r['flow_class']]+=Decimal(r['amount'])*(1 if r['direction']=='incoming' else -1)
        net=sum((sums[k] for k in ('operating','investing','financing')),Z)
        close=cash+net if cash is not None and source else None
        rows.append(dict(period_id=p['id'],start=str(a),end=str(z),source_count=len(source),sources=source,
            **{k:b.fmt(q(v)) if source else None for k,v in sums.items()},
            cash_open=b.fmt(cash),cash_close=b.fmt(close),net_external=b.fmt(q(net)) if source else None))
        cash=close
    result=dict(engine=ENGINE,mode='manual',revision=body.revision,company_id=cid,scenario_id=s['id'],year_id=y['id'],
        currency='MAD',plan_type_applicable=False,monthly=rows,cash_close=b.fmt(cash),
        repeated_reference_warnings=[dict(field=k,reference_id=rid,count=n) for (k,rid),n in sorted(links.items()) if n>1],
        outside_horizon=sorted(outside),derived_projection_included=False,
        complete_budget_certified=False,production_authorized=False,
        note='Plan saisi au niveau scénario, indépendant de budget/forecast. Transferts internes exclus du net externe, solde des transferts présenté séparément. Références répétées à contrôler (échelonnement possible). Une période sans ligne interrompt la prévision de solde. Ne jamais additionner ce plan à la projection BFR calculée.')
    result['digest']=sb.digest(result)
    return result

@router.post('/workspaces/{wid}/working-capital-budget/derived',dependencies=[Depends(c.write_guard)])
def derived_route(wid:str,body:Derived,request:Request,response:Response,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        sp,_,state=b._space(conn,wid,user,request,body.revision)
        response.headers['Cache-Control']='no-store'
        return direct(state,sp['company_id'],body)

@router.post('/workspaces/{wid}/working-capital-budget/manual',dependencies=[Depends(c.write_guard)])
def manual_route(wid:str,body:Manual,request:Request,response:Response,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        sp,_,state=b._space(conn,wid,user,request,body.revision)
        response.headers['Cache-Control']='no-store'
        return manual(state,sp['company_id'],body)
