"""Analytical cost classification and exact cent distribution, no SQL."""
from decimal import Decimal
from fractions import Fraction

CATEGORIES={'terrain','etudes','administratif','construction','vrd','indirect','financement','autre'}
EXCLUDED_JOURNALS={'opening','closing','result_closing','year_end_closing','result_transfer','result_allocation'}

def _capital(acc):
    # CGNC class 3 also includes receivables and recoverable tax.
    return acc['account_class']=='2' or (acc['account_class']=='3' and acc['code'].startswith('31'))

def positive(v, dec):
    z=dec(v)
    if z<=0 or z!=z.quantize(Decimal('0.000001')):raise ValueError('Cle positive avec six decimales au maximum requise')
    return z

def split(amount,weights,dec):
    """Largest remainder in exact rational cents; deterministic ties by key."""
    if not weights:raise ValueError('Cle de repartition vide')
    ws={k:Fraction(positive(v,dec)) for k,v in weights.items()};den=sum(ws.values())
    cents=int(abs(amount)*100);sign=-1 if amount<0 else 1
    exact={k:Fraction(cents)*v/den for k,v in ws.items()}
    floors={k:v.numerator//v.denominator for k,v in exact.items()}
    left=cents-sum(floors.values())
    for k in sorted(ws,key=lambda k:(-(exact[k]-floors[k]),k))[:left]:floors[k]+=1
    return {k:Decimal(sign*v)/100 for k,v in sorted(floors.items())}

