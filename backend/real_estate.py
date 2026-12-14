"""RC19: current property register and documentary reconciliation, not an accounting ledger.
Company base currency only; linked treasury receipt is evidence, not another flow.
"""
from collections import Counter, defaultdict
from datetime import date
from decimal import Decimal
from hashlib import sha256
import csv, io, json, unicodedata
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from . import collaboration as c, business_cycle as bc

from .modules.real_estate.domain import register as _domain
from .modules.real_estate.domain.register import (
    PROGRAM, UNIT, SALE, PAY, CODES, ZERO, CATEGORIES, UNIT_STATES,
    SALE_STATES, MAX_ROWS, text, key, missing,
)
from .modules.commercial.domain import cycle as _commercial

EXPORT_FIELDS={
 'sales':'id program program_id unit_id unit_code land_title unit_label buyer state workflow price advance_expected advance_received advance_remaining advance_due advance_status overdue company_received daam_received notary_balance notary_reference payment_count eligible'.split(),
 'payments':'id sale_id category status expected expected_on declared_received verified_received received_on notary_received notary_remitted notary_balance payment_id payment_method cheque_number notary_reference payment_status'.split(),
 'stock':'id program_id program unit_code label land_title state workflow list_price estimated_cost active_sales'.split(),
 'issues':'code record_id message blocking'.split(),
}
router=APIRouter(prefix='/api/collab',tags=['real-estate'])

def amount(v):return _domain.amount(v, _commercial)


def analyze(records,cutoff,include_treasury=True):
    try:
        return _domain.analyze(records,cutoff,include_treasury,bc=_commercial)
    except _domain.PropertyValidationError as exc:
        raise HTTPException(422,str(exc)) from exc


def validate_real_estate(previous,records):
    try:
        return _domain.validate_real_estate(previous,records,bc=_commercial)
    except _domain.PropertyValidationError as exc:
        raise HTTPException(422,str(exc)) from exc


def snapshot(conn,wid,user,cutoff):
    space,_=c.indexed_read(conn,wid,user);records=c.record_map(json.loads(space['state']));data=analyze(records,cutoff)
    data.update(revision=space['revision'],label=space['label']);data['digest']=sha256(c.dumps(data).encode()).hexdigest();return data

def cutoff_date(as_of):
    dt=bc.iso(as_of)
    if not dt:raise HTTPException(422,'Date de coupure invalide.')
    return dt

@router.get('/workspaces/{wid}/real-estate')
def estate_route(wid:str,as_of:str=Query(min_length=10,max_length=10),view:str=Query(default='sales',pattern='^(sales|payments|stock|issues)$'),offset:int=Query(default=0,ge=0,le=MAX_ROWS*20),limit:int=Query(default=50,ge=1,le=100),search:str=Query(default='',max_length=120),advance_status:str=Query(default='',pattern='^(|paid|partial|unpaid|undocumented|unverified|unknown|not_required|review)$'),user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        data=snapshot(conn,wid,user,cutoff_date(as_of));rows=data[view];needle=key(search)
        if needle:rows=[r for r in rows if any(needle in key(v) for v in r.values() if isinstance(v,str))]
        if view=='sales' and advance_status:
            states={'partial','unpaid','undocumented','unverified','unknown'} if advance_status=='review' else {advance_status}
            rows=[r for r in rows if r['advance_status'] in states]
        return {**{k:v for k,v in data.items() if k not in ('sales','payments','stock','issues')},'view':view,'rows':rows[offset:offset+limit],'total':len(rows),'offset':offset,'limit':limit}

def safe_csv(value):
    if value is None:return ''
    if isinstance(value,bool):return 'true' if value else 'false'
    s=str(value);return "'"+s if s.lstrip().startswith(('=','+','-','@','\t','\r','\n')) else s

@router.get('/workspaces/{wid}/real-estate/export')
def estate_export(wid:str,as_of:str=Query(min_length=10,max_length=10),digest:str=Query(pattern='^[0-9a-f]{64}$'),view:str=Query(default='sales',pattern='^(sales|payments|stock|issues)$'),user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        data=snapshot(conn,wid,user,cutoff_date(as_of))
        if data['digest']!=digest:raise HTTPException(409,'Sources modifiées : recalculer le registre avant export.')
        rows=data[view];out=io.StringIO(newline='');w=csv.writer(out,delimiter=';');fields=EXPORT_FIELDS[view];w.writerow(['revision','as_of','currency','digest',*fields])
        for row in rows:w.writerow([data['revision'],as_of,data['currency'] or '',digest,*[safe_csv(row.get(f)) for f in fields]])
        return Response('\ufeff'+out.getvalue(),media_type='text/csv; charset=utf-8',headers={'Content-Disposition':f'attachment; filename="DIAVIFIN_immobilier_{view}.csv"','Cache-Control':'no-store'})
