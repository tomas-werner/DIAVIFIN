"""Finite-horizon investment measures, without SQL or I/O."""
from decimal import Decimal, localcontext, ROUND_HALF_UP

ZERO=Decimal(0)

def fmt(v):return None if v is None else format(v.quantize(Decimal('.01'),rounding=ROUND_HALF_UP),'f')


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
