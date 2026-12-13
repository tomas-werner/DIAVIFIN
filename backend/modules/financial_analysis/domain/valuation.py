"""DCF arithmetic only; caller owns evidence, input validation and precision context."""
from decimal import Decimal

def calc(origin,flows,mode,rate,growth,terminal,net_debt,nonop,format_value):
    if not 0<rate<=2:return None,'Taux DCF hors domaine (0, 200%].'
    last=flows[-1];prev=origin
    if mode=='gordon':
        if not -1<growth<rate or last['amount']<=0:return None,'Gordon : WACC > g > -100% et dernier FCFF positif.'
        for f in flows:
            if not 364<=(f['date']-prev).days<=367:return None,'Gordon : FCFF annuels consecutifs requis.'
            prev=f['date']
        tv=last['amount']*(1+growth)/(rate-growth)
    else:tv=terminal if mode=='explicit' else Decimal(0)
    # Keep full precision through the enterprise-to-equity bridge.
    present=[f['amount']/(1+rate)**(Decimal((f['date']-origin).days)/365) for f in flows]
    pv=sum(present,Decimal(0));tpv=tv/(1+rate)**(Decimal((last['date']-origin).days)/365)
    ev=pv+tpv;eq=ev-net_debt+nonop
    return {'pv_fcff':format_value(pv),'terminal_value':format_value(tv),'pv_terminal':format_value(tpv),'enterprise_value':format_value(ev),'equity_value':format_value(eq),'terminal_share_pct':format_value(tpv/ev*100) if ev>0 else None,'present_values':[format_value(x) for x in present]},None
