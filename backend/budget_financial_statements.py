"""V5 integrated monthly financial forecast on native planning records.

Reuses the working-capital, CAPEX and financing calculators. Read-only
management statements, not statutory CGNC statements, tax advice, real
ledger entries or workflow approval. Single MAD scenario/fiscal year.
All opening balances and additional charges/flows are explicit.
Only the simplified perimeter below is supported; no balancing plug.
"""
from collections import defaultdict
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request, Response
from pydantic import Field
from . import budget_builder as b, working_capital_budget as wc, capital_budget as cap
from . import collaboration as c, statement_builder as sb, planning_controls as pc

router=APIRouter(prefix='/api/collab',tags=['budget-financial-statements'])
ENGINE='diavifin.budget-financial-statements.v5.design.v1'
Z=Decimal(0)
RATE=Annotated[str,Field(pattern=r'^(0(\.[0-9]{1,4})?|1(\.0{1,4})?)$')]

class Opening(wc.Opening):
    fixed_net: wc.MONEY
    financing_debt: wc.MONEY
    equity: wc.SIGNED
    capex_payables: wc.MONEY
    justification: wc.REASON

class Account(wc.AccountMapping):
    category: Literal['sales','consumption','cash_expense','depreciation','interest','income_tax']

class ExistingObligations(b.StrictBody):
    period_id: b.ID
    opening_asset_depreciation: wc.MONEY
    opening_debt_interest: wc.MONEY
    opening_debt_principal: wc.MONEY
    opening_capex_payables_paid: wc.MONEY
    income_tax_rate: RATE
    dividends: wc.MONEY
    justification: wc.REASON

class Projection(b.Selection):
    opening: Opening
    accounts: Annotated[list[Account],Field(min_length=1,max_length=500)]
    capex_payments: Annotated[list[wc.CapexPayment],Field(max_length=1000)]
    existing_obligations: Annotated[list[ExistingObligations],Field(min_length=1,max_length=12)]
    model_perimeter_confirmed: Literal[True]

def money(v,signed=False):
    return wc.money(v,signed)

def fmt(values):
    return wc.formatted(values)

def model_inputs(state,cid,body):
    rec,co,s,y,periods=b.horizon(state,cid,body.scenario_id)
    ids=[p['id'] for _,_,p in periods]
    obligations={}
    for x in body.existing_obligations:
        if x.period_id not in ids or x.period_id in obligations or not x.justification.strip():
            b.fail('Obligations d’ouverture dupliquées, hors horizon ou sans justification.')
        obligations[x.period_id]={
            k:money(getattr(x,k)) for k in ('opening_asset_depreciation','opening_debt_interest',
                'opening_debt_principal','opening_capex_payables_paid','dividends')}
        obligations[x.period_id]['income_tax_rate']=pc.amount(x.income_tax_rate,'rate')
    if set(obligations)!=set(ids):
        b.fail('Renseigner toutes les obligations mensuelles, y compris les zéros.')
    if not body.opening.justification.strip():
        b.fail('Justifier le bilan d’ouverture.')
    opening={k:money(getattr(body.opening,k),signed=k in ('cash','equity'))
             for k in ('cash','receivables','inventory','suppliers','fixed_net','financing_debt','equity','capex_payables')}
    if opening['fixed_net']+opening['receivables']+opening['inventory']+opening['cash'] != (
        opening['suppliers']+opening['financing_debt']+opening['equity']+opening['capex_payables']):
        b.fail('Le bilan d’ouverture doit être équilibré sans compte d’ajustement.')
    # Require explicit reconciliation of financial expense budget lines;
    # never add the amount in planning.budget_line on top of the schedule.
    native,other=b.native_rows(rec,co,s,y,periods,body.plan_type)
    mapping={}
    for item in body.accounts:
        if item.account_id in mapping or not item.justification.strip():
            b.fail('Affectation de compte dupliquée ou non justifiée.')
        _,code=b.grain(rec,cid,item.account_id)
        if item.category in ('depreciation','interest','income_tax') and not code.startswith(
            {'depreciation':'619','interest':'631','income_tax':'670'}[item.category]):
            b.fail('Compte 619, 631 ou 670 incompatible avec sa nature de charge.')
        mapping[item.account_id]=item
    derived_mapping=[wc.AccountMapping(account_id=x.account_id,
        category=x.category if x.category in ('sales','consumption','cash_expense') else 'excluded',
        justification=x.justification) for x in body.accounts]
    base=wc.Derived(revision=body.revision,scenario_id=body.scenario_id,plan_type=body.plan_type,
        opening=wc.Opening(**{k:getattr(body.opening,k) for k in ('cash','receivables','inventory','suppliers')}),
        accounts=derived_mapping,capex_payments=body.capex_payments,no_overlap_confirmed=True,
        additional_flows=[wc.AdditionalFlows(period_id=pid,operating_in='0',operating_out='0',
            investing_in='0',investing_out='0',financing_in='0',financing_out='0',
            justification='Base BFR : les obligations et impôts sont intégrés dans le pont financier.') for pid in ids])
    # Compute working-capital and the capital schedules once from the same
    # state, with no arbitrary additional flows or manual plan mixed in.
    cash_plan=wc.direct(state,cid,base)
    capital=cap.report(state,cid,cap.Proposal(revision=body.revision,scenario_id=body.scenario_id,plan_type=body.plan_type))
    if capital['depreciation_sources_incomplete']:
        b.fail('Compléter la mise en service et la durée de tous les investissements modélisés.')
    by_capital={x['period_id']:x for x in capital['monthly']}
    recorded=defaultdict(lambda:defaultdict(lambda:Z));presence=defaultdict(set)
    for (pid,aid,project,center),(r,amount,code) in native.items():
        if code[0] not in '67':
            continue
        category=mapping[aid].category
        if category in ('depreciation','interest','income_tax'):
            if amount<0:b.fail('Reprise ou montant négatif hors modèle : '+code)
            recorded[pid][category]+=money(str(amount))
            presence[pid].add(category)
    return opening,obligations,cash_plan,capital,by_capital,recorded,presence

def balance(fixed,ar,stock,ap,capex_payable,debt,equity,cash):
    ta=max(cash,Z);tp=max(-cash,Z)
    ac=ar+stock;pc_total=ap+capex_payable
    assets=fixed+ac+ta;liabilities=equity+debt+pc_total+tp
    frf=equity+debt-fixed;bfg=ac-pc_total;tn=ta-tp
    if assets!=liabilities or frf-bfg!=tn:
        raise RuntimeError('Integrated balance/functional bridge mismatch')
    return fmt(dict(fixed_assets_net=fixed,receivables=ar,inventory=stock,
        operating_current_assets=ac,treasury_assets=ta,total_assets=assets,
        equity=equity,financing_debt=debt,suppliers=ap,capex_payables=capex_payable,
        current_liabilities=pc_total,treasury_liabilities=tp,total_liabilities=liabilities,
        stable_resources=equity+debt,frf=frf,bfg=bfg,tn=tn,operating_bfr=ac-ap,
        nonoperating_bfr=-capex_payable,balance_difference=assets-liabilities))

def forecast(state,cid,body):
    opening,obligations,cash_plan,capital,by_capital,recorded,presence=model_inputs(state,cid,body)
    fixed_old=opening['fixed_net'];fixed_new=Z
    old_debt=opening['financing_debt'];new_debt=Z
    old_capex_ap=opening['capex_payables'];new_capex_ap=Z
    equity=opening['equity'];cash=opening['cash']
    initial=balance(fixed_old,opening['receivables'],opening['inventory'],opening['suppliers'],
                    old_capex_ap,old_debt,equity,cash)
    rows=[];reconciliations=[];total=defaultdict(lambda:Z)
    for r in cash_plan['monthly']:
        pid=r['period_id'];ob=obligations[pid];cp=by_capital[pid]
        n=lambda k:Decimal(r[k])
        cpv=lambda k:Decimal(cp[k] or '0')
        sales=n('sales');consumption=n('consumption');other_cost=n('cash_expenses')
        acquisitions=cpv('acquisitions');new_depr=cpv('depreciation')
        old_depr=ob['opening_asset_depreciation'];depr=old_depr+new_depr
        interest=n('new_interest')+ob['opening_debt_interest']
        operating_surplus=sales-consumption-other_cost
        operating_result=operating_surplus-depr
        pretax=operating_result-interest
        # Simplified effective income-tax assumption applied to positive
        # monthly pretax income. Same-period settlement. No loss carryforward,
        # minimum contribution, deferred tax or statutory tax computation.
        tax=cap.q(max(pretax,Z)*ob['income_tax_rate'])
        net=pretax-tax
        caf=net+depr
        expected={'depreciation':depr,'interest':interest,'income_tax':tax}
        for category,value in expected.items():
            present=category in presence[pid]
            entered=recorded[pid][category] if present else None
            if present and entered!=value:
                b.fail('Écart entre le budget saisi et le calcul '+category+' ('+pid+'). Corriger les sources ; aucun double comptage.')
            reconciliations.append(dict(period_id=pid,category=category,
                budget_entered=b.fmt(entered),projected=b.fmt(value),
                status='matched' if present else 'model_only_not_persisted'))
        fixed_old-=old_depr;fixed_new+=acquisitions-new_depr
        old_debt-=ob['opening_debt_principal'];new_debt+=n('debt_draws')-n('new_principal')
        old_capex_ap-=ob['opening_capex_payables_paid'];new_capex_ap+=acquisitions-n('capex_cash')
        if min(fixed_old,fixed_new,old_debt,new_debt,old_capex_ap,new_capex_ap)<0:
            b.fail('Amortissement, remboursement ou paiement supérieur au solde correspondant.')
        equity+=net+n('equity_contributions')-ob['dividends']
        previous_cash=cash
        # Cash plan already includes the interest of NEW loans. Subtract
        # opening-debt interest and income tax once; do not subtract depreciation.
        cfo=n('cfo')-ob['opening_debt_interest']-tax
        cfi=n('cfi')-ob['opening_capex_payables_paid']
        cff=n('cff')-ob['opening_debt_principal']-ob['dividends']
        cash+=cfo+cfi+cff
        if cfo!=caf-n('delta_bfr'):
            raise RuntimeError('Indirect and direct operating cash flow mismatch')
        ar,stock,ap=n('receivables_close'),n('inventory_close'),n('suppliers_close')
        bs=balance(fixed_old+fixed_new,ar,stock,ap,old_capex_ap+new_capex_ap,old_debt+new_debt,equity,cash)
        cpc=dict(sales=sales,consumption=consumption,other_cash_expenses=other_cost,
                 operating_cash_surplus=operating_surplus,depreciation=depr,
                 operating_result=operating_result,interest=interest,pretax_result=pretax,
                 income_tax=tax,net_result=net,caf=caf)
        for k,v in cpc.items():total[k]+=v
        # Gross financing flows within this defined perimeter; resource/use
        # bridge is separate from the CPC and does not add subtotal rows.
        resources=dict(caf=max(caf,Z),capital_contributions=n('equity_contributions'),loan_draws=n('debt_draws'))
        uses=dict(negative_caf=max(-caf,Z),acquisitions=acquisitions,
                  loan_principal=n('new_principal')+ob['opening_debt_principal'],dividends=ob['dividends'])
        stable_resources=sum(resources.values(),Z);stable_uses=sum(uses.values(),Z)
        previous=initial if not rows else rows[-1]['balance']
        delta_frf=Decimal(bs['frf'])-Decimal(previous['frf'])
        delta_bfg=Decimal(bs['bfg'])-Decimal(previous['bfg'])
        delta_tn=Decimal(bs['tn'])-Decimal(previous['tn'])
        if stable_resources-stable_uses!=delta_frf or delta_frf-delta_bfg!=delta_tn:
            raise RuntimeError('Financing and functional variations mismatch')
        for k,v in {'cfo':cfo,'cfi':cfi,'cff':cff,'stable_resources_flows':stable_resources,
                    'stable_uses_flows':stable_uses,'dividends':ob['dividends']}.items():total[k]+=v
        rows.append(dict(period_id=pid,start=r['start'],end=r['end'],cpc=fmt(cpc),balance=bs,
            cash_flow=fmt(dict(opening=previous_cash,operating=cfo,investing=cfi,financing=cff,
                              variation=cash-previous_cash,closing=cash,
                              need=max(-cash,Z))),
            financing=dict(resources=fmt(resources),uses=fmt(uses),
                **fmt(dict(delta_frf=delta_frf,delta_bfg=delta_bfg,delta_tn=delta_tn,
                           stable_resources=stable_resources,stable_uses=stable_uses))),
            simplified_esg=fmt(dict(sales=sales,consumption=consumption,
                other_cash_expenses=other_cost,operating_cash_surplus=operating_surplus,
                operating_result=operating_result,pretax_result=pretax,net_result=net,
                caf=caf,self_financing=caf-ob['dividends'])),
            source_period_id=pid))
    last=rows[-1]['balance']
    cumulative=dict(total,cash_open=opening['cash'],cash_close=cash,
        delta_frf=Decimal(last['frf'])-Decimal(initial['frf']),
        delta_bfg=Decimal(last['bfg'])-Decimal(initial['bfg']),
        delta_tn=cash-opening['cash'],self_financing=total['caf']-total['dividends'],
        peak_cash_need=max([Z,-opening['cash'],*[-Decimal(r['cash_flow']['closing']) for r in rows]]))
    result=dict(engine=ENGINE,company_id=cid,scenario_id=body.scenario_id,revision=body.revision,
        year_id=cash_plan['year_id'],plan_type=body.plan_type,currency='MAD',
        opening_balance=initial,monthly=rows,closing_balance=last,summary=fmt(cumulative),
        budget_reconciliation=reconciliations,capital_source_sha256=capital['digest'],
        working_capital_source_sha256=cash_plan['digest'],assumptions=body.model_dump(),
        statutory_esg=None,statutory_cpc=None,statutory_balance=None,
        complete_budget_certified=False,production_authorized=False,
        note='États de gestion simplifiés, non réglementaires. FRF = ressources stables − immobilisations nettes ; BFG inclut les dettes CAPEX courantes ; TN = trésorerie nette. CAF = résultat + seules dotations modélisées. Impôt effectif mensuel payé immédiatement. Pas de TVA, cessions, provisions, crédit-bail, autres postes de bilan ou ventilation CGNC complète. Un solde négatif est un besoin de financement et non un crédit accordé. Aucun flux manuel ni compte d’ajustement ajouté.')
    result['digest']=sb.digest(result)
    return result

@router.post('/workspaces/{wid}/budget-financial-statements/report',dependencies=[Depends(c.write_guard)])
def report(wid:str,body:Projection,request:Request,response:Response,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        sp,_,state=b._space(conn,wid,user,request,body.revision)
        response.headers['Cache-Control']='no-store'
        return forecast(state,sp['company_id'],body)
