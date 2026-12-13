"""Deterministic FP&A projection from already validated assumptions."""
from decimal import Decimal, ROUND_HALF_UP

Z=Decimal(0); Q=Decimal('0.0001')

class ProjectionError(ValueError):
    pass


def fail(message):
    raise ProjectionError(message)


def fmt(x):return None if x is None else format((x if x else Z).quantize(Q,rounding=ROUND_HALF_UP),'f')
def quant(x):return x.quantize(Q,rounding=ROUND_HALF_UP)


def run(opening,periods,case,opening_keys):
    name,sales_pct,cost_pct=case
    fixed,bfr,cash,debt,equity=(opening[k] for k in opening_keys)
    if fixed+bfr+cash!=debt+equity:fail('Bilan d’ouverture simplifié déséquilibré.')
    out=[];opening_cash=cash
    for a,b,p,v in periods:
        sales=quant(v['SALES']*(1+sales_pct/100));cost=quant(v['CASH_COST']*(1+cost_pct/100));depr=v['DEPR'];interest=v['INTEREST'];ebitda=sales-cost;ebit=ebitda-depr;ebt=ebit-interest;tax=quant(max(Z,ebt)*v['TAX_RATE']);net=ebt-tax
        dbfr=v['END_BFR']-bfr;cfo=net+depr-dbfr;cfi=-v['CAPEX'];cff=v['DEBT_DRAW']-v['DEBT_REPAY']+v['EQUITY_IN']-v['DIVIDENDS'];cash_open=cash;cash+=cfo+cfi+cff;fixed+=v['CAPEX']-depr;debt+=v['DEBT_DRAW']-v['DEBT_REPAY'];equity+=net+v['EQUITY_IN']-v['DIVIDENDS'];bfr=v['END_BFR'];gap=fixed+bfr+cash-debt-equity
        if fixed<0 or debt<0 or gap:fail('Trajectoire incohérente ('+name+', '+p['id']+') : actif immobilisé/dette négatifs ou bilan déséquilibré.')
        fcff=ebit-quant(max(Z,ebit)*v['TAX_RATE'])+depr-dbfr-v['CAPEX']
        vals=dict(sales=sales,cash_cost=cost,ebitda=ebitda,ebit=ebit,interest=interest,tax=tax,net=net,delta_bfr=dbfr,cfo=cfo,cfi=cfi,cff=cff,fcff=fcff,cash_open=cash_open,cash=cash,fixed=fixed,bfr=bfr,debt=debt,equity=equity,gap=gap,need=max(Z,-cash))
        out.append(dict(period_id=p['id'],start=str(a),end=str(b),**{k:fmt(x) for k,x in vals.items()}))
    mincash=min([opening_cash,*[Decimal(x['cash']) for x in out]])
    return {'case':name,'sales_pct':fmt(sales_pct),'cost_pct':fmt(cost_pct),'periods':out,'summary':{'sales':fmt(sum((Decimal(x['sales']) for x in out),Z)),'net':fmt(sum((Decimal(x['net']) for x in out),Z)),'cash_end':fmt(cash),'min_cash_period_end_including_opening':fmt(mincash),'peak_need':fmt(max(Z,-mincash))}}
