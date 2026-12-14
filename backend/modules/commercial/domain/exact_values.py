"""Exact normalized commercial input values and deterministic evidence digest."""
from datetime import date
from decimal import Decimal, InvalidOperation
from hashlib import sha256
import json

CENT=Decimal('0.01')
ZERO=Decimal('0.00')

def fail(message):raise ValueError(message)
def ident(x):
    if type(x) is not int or not 1<=x<10**18:fail('Identifiant invalide')
    return x

def string(x,n=240):
    if not isinstance(x,str) or not x.strip() or len(x)>n or any(ord(c)<32 for c in x):fail('Texte requis ou invalide')
    return x

def day(x):
    if type(x) is date:return x
    if not isinstance(x,str) or len(x)!=10:fail('Date ISO requise')
    try:r=date.fromisoformat(x)
    except ValueError:fail('Date invalide')
    if r.isoformat()!=x:fail('Date ISO requise')
    return r

def dec(x):
    if type(x) not in (str,int,Decimal):fail('Montant decimal exact requis')
    try:d=Decimal(x)
    except (InvalidOperation,ValueError):fail('Montant invalide')
    if not d.is_finite() or not ZERO<=d<10**16:fail('Montant hors limites')
    return d

def money(x):
    d=dec(x)
    if d!=d.quantize(CENT):fail('Arrondi manuel requis: montant non representable au centime')
    return d.quantize(CENT)

def flag(x):
    if type(x) is bool:return x
    if type(x) is int and x in (0,1):return bool(x) # SQLite fixture
    fail('Booleen invalide')

def digest(x):return sha256(json.dumps(x,sort_keys=True,ensure_ascii=False,separators=(',',':'),default=str).encode()).hexdigest()

