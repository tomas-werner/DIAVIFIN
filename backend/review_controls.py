"""RC1 pilot: deterministic group-package arithmetic and targeted risk/fiscal guards.
No regulatory/tax rates, no cross-workspace access, no claim of statutory consolidation.
"""
from collections import Counter, defaultdict
from decimal import Decimal, InvalidOperation
from datetime import date
import re
from fastapi import HTTPException

from .modules.risk.domain import review as _domain
from .modules.risk.domain.review import (
    PACK, ELIM, KEYS, MAX, SCALE, blank, dec, amt, code, label, safe,
    group, optional, risk_summary, actual_date, reference,
)

def fail(msg): raise HTTPException(422,msg)


def validate_review(previous,records):
    try:
        return _domain.validate_review(previous,records)
    except _domain.ReviewError as exc:
        fail(str(exc))


def review_summary(state,year_id,period_id,group_code):
    from .collaboration import record_map
    records=record_map(state)
    company_rows=[r for f,r in records.values() if f=='core.company' and not r.get('deleted')]
    if len(company_rows)!=1:fail('Société du dossier indisponible')
    co=company_rows[0];company=co['id'];currency=co['values'].get('currency_code')
    p=records.get(period_id)
    if not p or p[0]!='core.period' or p[1].get('company')!=company or p[1].get('year')!=year_id or p[1].get('deleted'):fail('Période hors dossier')
    in_scope=lambda r:not r.get('deleted') and r.get('company')==company and r.get('year')==year_id and r['values'].get('period_id')==period_id
    risks=[dict(id=r['id'],status=r['status'],**risk_summary(r['values'])) for f,r in records.values() if f=='risk.register' and in_scope(r)]
    result=None
    if group_code:
        if not code(group_code):fail('Code groupe invalide')
        ps=[r for f,r in records.values() if f==PACK and in_scope(r) and r['values'].get('group_code')==group_code];es=[r for f,r in records.values() if f==ELIM and in_scope(r) and r['values'].get('group_code')==group_code]
        try:result=group(ps,es,currency);result['all_approved']=all(r['status']=='approved' for r in ps+es)
        except ValueError as e:result={'valid':False,'errors':[str(e)]}
    return dict(currency=currency,risks=risks,group=result,engine='review-1.0-rc1',unit_scale=SCALE)
