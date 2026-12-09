"""RC03.4 normalized FP&A recipe. Reuses the historical FP&A projection and
budget comparator. No posting, persistence, external access or certification."""
from calendar import monthrange
from datetime import timedelta
from decimal import Decimal, localcontext, ROUND_HALF_UP
from sqlalchemy import text
from . import normalized_budget_actual as b, normalized_commercial_drafts as d
from . import normalized_commercial_workflow as w, normalized_commercial_proposals as p
from . import normalized_commercial_allocations as a, planning_controls as pc, fpa_review as legacy
from fastapi import HTTPException

ZERO=Decimal(0)
FIXED='DF_FPA_FIXED_CASH_COST'
MAX_MONTHS=36


def number(v, kind='signed'):
    if type(v) not in (str,int,Decimal):p.fail('Decimal exact requis')
    try:return pc.amount(v,kind)
    except HTTPException:p.fail('Hypothese numerique invalide')


def fmt(v):return None if v is None else format(v.quantize(Decimal('.01'),rounding=ROUND_HALF_UP),'f')


def mapping(x,keys):
    if not isinstance(x,dict) or set(x)!=set(keys):p.fail('Parametres incomplets ou inconnus')
    return x


def prepare(c,company,login,scenario_id,period_ids):
    d._guard(c);co=p.ident(company);sid=p.ident(scenario_id)
    try:d._actor(c,co,login)
    except ValueError:w._reviewer(c,co,login)
    company_row=a._one(c,'core.company',co,co)
    if not p.flag(company_row['active']) or company_row['currency_code']!='MAD' or company_row['accounting_standard']!='CGNC':p.fail('CGNC MAD requis')
    scenario=a._valid(b._one(c,'planning.scenario',co,sid));p.ident(scenario['revision'])
    if scenario['scenario_type'] not in ('base','custom'):p.fail('Scenario de reference central requis')
    if not isinstance(period_ids,(list,tuple)) or not 1<=len(period_ids)<=MAX_MONTHS:p.fail('Horizon de 1 a 36 mois requis')
    ids=[p.ident(i) for i in period_ids]
    if len(set(ids))!=len(ids):p.fail('Periodes dupliquees')
    periods=[];years={}
    for i in ids:
        row=b._one(c,'core.period',co,i);yid=p.ident(row['fiscal_year_id']);year=b._one(c,'core.fiscal_year',co,yid);years[yid]=year
        start,end=p.day(row['start_date']),p.day(row['end_date'])
        if row['period_type']!='month' or start.day!=1 or end.day!=monthrange(start.year,start.month)[1] or (start.year,start.month)!=(end.year,end.month) or not p.day(year['start_date'])<=start<=end<=p.day(year['end_date']):p.fail('Mois civil entier requis')
        n=c.execute(text("SELECT count(*) FROM core.period WHERE company_id=:co AND period_type='month' AND start_date<=:end AND end_date>=:start"),dict(co=co,start=str(start),end=str(end))).scalar_one()
        if n!=1:p.fail('Periodes mensuelles chevauchantes')
        periods.append((start,end,row))
    periods.sort(key=lambda x:x[0]);ids=[x[2]['id'] for x in periods]
    if periods[0][0]!=p.day(scenario['start_date']) or periods[-1][1]!=p.day(scenario['end_date']) or any(x[1]+timedelta(days=1)!=y[0] for x,y in zip(periods,periods[1:])):p.fail('Couverture mensuelle exacte du scenario requise')
    rows=[dict(x) for x in c.execute(text("SELECT * FROM planning.assumption WHERE company_id=:co AND scenario_id=:sid AND deleted_at IS NULL ORDER BY id"),dict(co=co,sid=sid)).mappings()]
    # Keep legacy DF_PLAN_ conventions; fixed cash cost is an optional extra code.
    required={(None,pc.PREFIX+k):kind for k,kind in pc.OPEN.items()}
    required.update({(i,pc.PREFIX+k):kind for i in ids for k,kind in pc.DRIVERS.items()})
    found={};evidence=[]
    for row in rows:
        code=row['code']
        if not isinstance(code,str) or not (code.startswith(pc.PREFIX) or code==FIXED):continue
        key=(row['period_id'],code)
        if key not in required and not (code==FIXED and row['period_id'] in ids):p.fail('Hypothese geree hors grain ou inconnue')
        if key in found:p.fail('Hypothese dupliquee')
        a._valid(row);kind=required.get(key,'money');unit='fraction' if kind=='rate' else 'MAD'
        if row['unit']!=unit:p.fail('Unite hypothese invalide')
        p.string(row['justification'],4000)
        val=number(row['numeric_value'],kind)
        found[key]=val;evidence.append(row)
    if not set(required)<=set(found):p.fail('Hypotheses obligatoires manquantes')
    opening={k:found[None,pc.PREFIX+k] for k in pc.OPEN}
    drivers=[(start,end,{'id':str(row['id'])},{k:found[row['id'],pc.PREFIX+k] for k in pc.DRIVERS}) for start,end,row in periods]
    fixed={i:found.get((i,FIXED)) for i in ids}
    if any(fixed[int(x[2]['id'])] is not None and fixed[int(x[2]['id'])]>x[3]['CASH_COST'] for x in drivers):p.fail('Charges fixes superieures aux charges totales')
    sha=p.digest([company_row,scenario,periods,years,evidence]);return dict(company=co,scenario=sid,revision=scenario['revision'],ids=ids,opening=opening,drivers=drivers,fixed=fixed,evidence_ids=[x['id'] for x in evidence],sha=sha)


def investment(flows,initial,monthly_rate):
    """Finite-horizon FCFF, time-zero outlay not included in forecast CAPEX.
    Unique sign change required for an IRR. No terminal value or interpolation
    of payback within a month. Rates are monthly internally, annualized output."""
    with localcontext() as ctx:
        ctx.prec=40
        def npv(rate):return -initial+sum((v/(1+rate)**i for i,v in enumerate(flows,1)),ZERO)
        cash=[-initial,*flows];signs=[x>0 for x in cash if x];changes=sum(x!=y for x,y in zip(signs,signs[1:]));irr=None;monthly_irr=None
        if changes==1 and initial>0:
            lo,hi=Decimal('-.95'),Decimal('10')
            if npv(lo)>=0>=npv(hi):
                for _ in range(130):
                    mid=(lo+hi)/2
                    if npv(mid)>0:lo=mid
                    else:hi=mid
                monthly_irr=(lo+hi)/2
                irr=((1+monthly_irr)**12-1)*100
        cumulative=-initial;payback=None
        for i,v in enumerate(flows,1):
            cumulative+=v
            if payback is None and cumulative>=0:payback=i
        return dict(npv=fmt(npv(monthly_rate)),annual_irr_pct=fmt(irr),monthly_irr_pct=fmt(monthly_irr*100) if monthly_irr is not None else None,payback_month_end=payback,sign_changes=changes,discounted_at_month_end=True,terminal_value_included=False)


def report(c,company,login,scenario_id,period_ids,request):
    src=prepare(c,company,login,scenario_id,period_ids)
    mapping(request,{'source_sha256','favorable','adverse','actual_period_ids','investment'})
    if request['source_sha256']!=src['sha']:p.fail('Sources modifiees depuis preparation')
    cases=[('base',ZERO,ZERO)]
    for name in ('favorable','adverse'):
        cfg=mapping(request[name],{'sales_pct','cost_pct'})
        sales,cost=number(cfg['sales_pct']),number(cfg['cost_pct'])
        if not (-100<=sales<=200 and -100<=cost<=200) or (name=='favorable' and (sales<0 or cost>0)) or (name=='adverse' and (sales>0 or cost<0)):p.fail('Choc ou sens incoherent')
        cases.append((name,sales,cost))
    invest=request['investment'];inv=None
    if invest is not None:
        mapping(invest,{'initial_outlay','annual_discount_rate','reference','outside_forecast_capex_confirmed'})
        initial=number(invest['initial_outlay'],'money');rate=number(invest['annual_discount_rate'],'rate');p.string(invest['reference'],500)
        if initial<=0 or invest['outside_forecast_capex_confirmed'] is not True:p.fail('Investissement initial distinct des CAPEX futurs requis')
        with localcontext() as ctx:
            ctx.prec=40; monthly=(1+rate)**(Decimal(1)/12)-1
        inv=(initial,monthly)
    results=[]
    for case in cases:
        try:res=legacy.run(src['opening'],src['drivers'],case)
        except HTTPException as exc:p.fail(str(exc.detail))
        for row in res['periods']:
            row['period_id']=int(row['period_id'])
            sales=Decimal(row['sales']);cash_cost=Decimal(row['cash_cost']);fixed=src['fixed'][row['period_id']]
            # Apply the same cost shock to both components; no volume elasticity inferred.
            if fixed is not None:fixed=legacy.quant(fixed*(1+case[2]/100))
            variable=cash_cost-fixed if fixed is not None else None
            contribution=sales-variable if variable is not None else None
            row['break_even_revenue_cash']=fmt(fixed*sales/contribution) if contribution is not None and sales>0 and contribution>0 else None
        res['investment']=investment([Decimal(x['fcff']) for x in res['periods']],*inv) if inv is not None else None
        results.append(res)
    actual=request['actual_period_ids']
    if not isinstance(actual,list):p.fail('Periodes realisees explicites requises')
    actual=[p.ident(i) for i in actual]
    if len(set(actual))!=len(actual) or not set(actual)<=set(src['ids']):p.fail('Periodes realisees incompatibles')
    actuals=[b.compare(c,company,login,scenario_id,i) for i in src['ids'] if i in actual]
    # No direct comparison of accounting expenses to cash costs (different scope).
    result=dict(schema='diavifin.v5.rc034.normalized-fpa.v1',company_id=company,scenario_id=scenario_id,revision=src['revision'],currency='MAD',source_sha256=src['sha'],assumption_ids=src['evidence_ids'],period_ids=src['ids'],cases=results,actual_budget_comparisons=actuals,investment_assumption=invest,scope='monthly simplified opening balance and declared drivers; base and sales/cost shocks; no certification, terminal value, automatic FX or cash balance guarantee',production_authorized=False,postgresql_runtime_verified=False)
    result['sha256']=p.digest(result);return result
