"""Pure planning validations; legacy HTTP mapping belongs outside the domain."""
from datetime import date
from decimal import Decimal, InvalidOperation
import re

class PlanningValidationError(ValueError):
    pass

def fail(msg):
    raise PlanningValidationError(msg)

def when(v):
    try:
        d=date.fromisoformat(v)
        if d.isoformat()!=v:raise ValueError()
        return d
    except (ValueError,TypeError):fail('Date prévisionnelle invalide.')
def amount(v,kind='signed'):
    try:
        if isinstance(v,bool):raise ValueError()
        d=Decimal(str(v))
        if not d.is_finite() or d.as_tuple().exponent < -4 or abs(d)>Decimal('900719925474.0991') or (kind!='signed' and d<0) or (kind=='rate' and d>1):raise ValueError()
        return d
    except (ValueError,InvalidOperation,TypeError):fail('Montant ou fraction prévisionnelle invalide.')
def closed(r):return r['values'].get('closed') in (True,'true','1')
def locked(r):return r['status']!='draft'
def revision(v):
    try:
        if isinstance(v,bool) or int(v)<1 or Decimal(str(v))!=int(v):raise ValueError()
    except (ValueError,TypeError,InvalidOperation,OverflowError):fail('Révision positive entière obligatoire.')
def same_unit(v,company):
    try:
        code=v.get('currency_code');fx=Decimal(str(v.get('fx_rate_to_base')))
        if not isinstance(code,str) or not re.fullmatch(r'[A-Z]{3}',code) or not fx.is_finite() or fx<=0 or fx.as_tuple().exponent< -10 or fx>=Decimal('10000000000') or code==company['values'].get('currency_code') and fx!=1:raise ValueError()
    except (ValueError,InvalidOperation,TypeError):fail('Devise ou taux de conversion invalide (taux 1 pour la devise de base).')
