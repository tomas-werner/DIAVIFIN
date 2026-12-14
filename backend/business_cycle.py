"""RC16: server-side commercial exposure and controlled draft allocations.
Current saved data, date cutoff, exact decimals. No ledger posting, FX or inferred settlement.
"""
from collections import defaultdict
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP, localcontext
import json, re
from uuid import uuid4
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from typing import Literal
from . import collaboration as c

router=APIRouter(prefix='/api/collab',tags=['business-cycle'])
from .modules.commercial.domain import cycle as _cycle
from .modules.commercial.domain.cycle import (
    INV, LINE, DUE, PAY, ALLOC, CREDIT, PARTY, CODES, ZERO, Q, MAX,
    sid, d, iso, currency, integer, fmt, valid_text, truth, approved,
    invoice_amounts, analyze,
)

def fail(msg,status=422):raise HTTPException(status,msg)
def validate_business_cycle(previous,records):
    try:
        return _cycle.validate_business_cycle(previous,records)
    except _cycle.CommercialValidationError as exc:
        fail(str(exc))


def allocation_open(records,row):
    try:
        return _cycle.allocation_open(records,row)
    except _cycle.CommercialValidationError as exc:
        fail(str(exc))

class Allocation(BaseModel):
    model_config=ConfigDict(extra='forbid')
    revision:int=Field(ge=0,le=2147483646)
    kind:Literal['payment','credit']
    invoice_id:str=Field(min_length=1,max_length=128)
    source_id:str=Field(min_length=1,max_length=128)
    due_id:str|None=Field(default=None,max_length=128)
    year_id:str=Field(min_length=1,max_length=128)
    allocated_on:str=Field(min_length=10,max_length=10)
    amount:str=Field(min_length=1,max_length=32)

@router.get('/workspaces/{wid}/business-cycle')
def report(wid:str,as_of:str=Query(min_length=10,max_length=10),user=Depends(c.require_user)):
    dt=iso(as_of)
    if not dt:fail('Date de coupure invalide.')
    with c.engine().begin() as conn:
        space,role=c.indexed_read(conn,wid,user);rec=c.record_map(json.loads(space['state']));data,_,_=analyze(rec,dt)
        data.update(revision=space['revision'],label=space['label'],can_create=role in ('editor','reviewer'),years=[{'id':rid,'label':sid(r['values'].get('label')),'start':sid(r['values'].get('start_date')),'end':sid(r['values'].get('end_date'))} for rid,(code,r) in rec.items() if code=='core.fiscal_year' and not r.get('deleted') and not truth(r['values'].get('closed'))]);return data

@router.post('/workspaces/{wid}/business-cycle/allocations',dependencies=[Depends(c.write_guard)])
def create(wid:str,b:Allocation,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        space,role=c.lock_workspace(conn,wid,user)
        if role not in ('editor','reviewer'):fail('Lecture seule.',403)
        if b.revision!=space['revision']:fail('Dossier modifié : actualiser avant de lettrer.',409)
        amount=d(b.amount);dt=iso(b.allocated_on)
        if amount is None or amount<=0 or not dt:fail('Montant ou date invalide.')
        if b.kind=='credit' and b.due_id:fail('Avoir sur échéancier non pris en charge.')
        state=json.loads(space['state']);rec=c.record_map(state);cid=space['company_id'];stamp=datetime.now(timezone.utc).isoformat();rid=str(uuid4());code=ALLOC if b.kind=='payment' else CREDIT
        v={'invoice_id':b.invoice_id,'allocated_on':str(dt),'source_type':'manual'}
        if code==ALLOC:v.update(payment_id=b.source_id,invoice_amount=fmt(amount),payment_amount=fmt(amount),invoice_due_id=b.due_id or None)
        else:v.update(credit_note_id=b.source_id,amount=fmt(amount))
        row={'id':rid,'company':cid,'year':b.year_id,'values':v,'status':'draft','version':1,'created':stamp,'updated':stamp};allocation_open(rec,row)
        state['rows'].setdefault(code,[]).append(row)
        result=c.commit_workspace(conn,space,role,user,state);return {'id':rid,'revision':result['revision'],'status':'draft'}
