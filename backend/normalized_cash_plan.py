"""Read-only treasury scenario from checked normalized aging (disposable recipe).

Explicit forecast dates and amounts only. No automatic payment predictions,
commercial double counting, opening cash assumption, posting or plan writes.
"""
import argparse
from collections import defaultdict
from hashlib import sha256
import json
from pathlib import Path
import re
from . import normalized_matching as m
from .cloud_config import ROOT, load_project_env

MAX_BYTES=65536
MAX_ALLOCATIONS=500

def digest(value):
    return sha256(json.dumps(value,sort_keys=True,separators=(',',':'),
        ensure_ascii=False,allow_nan=False).encode('utf-8')).hexdigest()

def money(value):
    if value<0:raise ValueError('Negative gross exposure')
    return f'{value//100}.{value%100:02d}'

def month_index(day):
    return day.year*12+day.month-1

def parse(raw):
    if not isinstance(raw,str) or len(raw.encode('utf-8'))>MAX_BYTES:
        raise ValueError('Invalid scenario input size')
    req=json.loads(raw,object_pairs_hook=m.base.unique_object,parse_constant=m.base.bad_constant)
    if not isinstance(req,dict) or set(req)!={'aging','aging_digest','through','allocations'}:
        raise ValueError('Invalid scenario fields')
    aging=m.parse(json.dumps(req['aging'],ensure_ascii=False))
    if aging['action']!='aging':raise ValueError('Aging scope required')
    if not isinstance(req['aging_digest'],str) or not re.fullmatch(r'[0-9a-f]{64}',req['aging_digest']):
        raise ValueError('Aging digest required')
    start,end=m.iso(aging['as_of']),m.iso(req['through'])
    if end<=start or month_index(end)-month_index(start)>11:
        raise ValueError('Forecast horizon must be after cutoff and within 12 calendar months')
    rows=req['allocations']
    if not isinstance(rows,list) or len(rows)>MAX_ALLOCATIONS:
        raise ValueError('Too many explicit allocations')
    seen=set()
    for r in rows:
        if not isinstance(r,dict) or set(r)!={'line_id','forecast_on','amount','reason'} or not m.ident(r['line_id']) or not m.reason(r['reason']):
            raise ValueError('Invalid allocation')
        day=m.iso(r['forecast_on'])
        if not start<day<=end:raise ValueError('Forecast date outside horizon')
        m.amount(r['amount'])
        key=(r['line_id'],r['forecast_on'])
        if key in seen:raise ValueError('Duplicate line/date allocation')
        seen.add(key)
    return req

def preview(request,report):
    req=parse(json.dumps(request,ensure_ascii=False,allow_nan=False))
    a=req['aging']
    exposure=m.cash_exposure(a,report)
    if digest(report)!=req['aging_digest']:
        raise ValueError('Aging snapshot changed; refresh scenario')
    eligible={r['line_id']:r for r in exposure['lines'] if r['dated_exposure']}
    used=defaultdict(int);allocations=[]
    start,end=m.iso(a['as_of']),m.iso(req['through'])
    months={i:[0,0] for i in range(month_index(start),month_index(end)+1)}
    for r in req['allocations']:
        source=eligible.get(r['line_id'])
        if source is None:raise ValueError('Blocked, undated, settled or unknown line')
        incoming=source['party_type']=='customer'
        residual=m.cents(source['residual_debit' if incoming else 'residual_credit'])
        value=m.amount(r['amount']);used[r['line_id']]+=value
        if used[r['line_id']]>residual:raise ValueError('Forecast exceeds accounting residual')
        months[month_index(m.iso(r['forecast_on']))][0 if incoming else 1]+=value
        allocations.append(dict(**r,direction='incoming' if incoming else 'outgoing',
            original_due_date=source['due_date']))
    by_direction={'incoming':[0,0,0],'outgoing':[0,0,0]}
    remaining=[]
    for lid,r in sorted(eligible.items()):
        direction='incoming' if r['party_type']=='customer' else 'outgoing'
        gross=m.cents(r['residual_debit' if direction=='incoming' else 'residual_credit'])
        left=gross-used[lid]
        v=by_direction[direction];v[0]+=gross;v[1]+=used[lid];v[2]+=left
        remaining.append(dict(line_id=lid,direction=direction,original_due_date=r['due_date'],
            source_residual=money(gross),allocated=money(used[lid]),unallocated=money(left)))
    summary=[dict(direction=d,source_residual=money(v[0]),allocated=money(v[1]),unallocated=money(v[2]))
        for d,v in by_direction.items()]
    for i,d in enumerate(('incoming','outgoing')):
        v=by_direction[d]
        if v[0]!=v[1]+v[2] or v[1]!=sum(x[i] for x in months.values()):
            raise ValueError('Forecast amount conservation failed')
    monthly=[dict(month=f'{idx//12:04d}-{idx%12+1:02d}',incoming=money(v[0]),outgoing=money(v[1]),
        net_variation=('-' if v[0]<v[1] else '')+money(abs(v[0]-v[1])))
        for idx,v in months.items()]
    return dict(scope='explicit_trade_cash_scenario_recipe',recipe_only=True,production_authorized=False,
        company_id=a['company_id'],fiscal_year_id=a['fiscal_year_id'],as_of=a['as_of'],through=req['through'],
        currency='MAD',aging_digest=req['aging_digest'],scenario_digest=digest(req),
        allocations=allocations,monthly=monthly,remaining=remaining,summary=summary,
        excluded_exposure=[r for r in exposure['summary'] if r['category'] in ('blocked','unknown_due','opposite_side','settled')],
        source_coverage_complete=report['coverage_complete'],amounts_conserved=True,
        treasury_coverage_certified=False,opening_cash_known=False,closing_cash_computed=False,
        actual_cash_flows_verified=False,commercial_flows_added=False,plan_persisted=False,write_authorized=False)

def execute(raw,env=None):
    req=parse(raw)
    with m.restricted_connection(env) as conn:
        report=m.execute_one(conn,req['aging'])
        return preview(req,report)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--recipe-only',required=True,action='store_true')
    p.add_argument('--input',required=True,type=Path);a=p.parse_args()
    try:
        if not a.input.is_file() or a.input.stat().st_size>MAX_BYTES:raise ValueError('Invalid input')
        load_project_env(ROOT/'.env')
        result=execute(a.input.read_text(encoding='utf-8'))
        print(json.dumps(result,ensure_ascii=False));return 0
    except Exception:
        print(json.dumps({'status':'blocked_or_failed','production_authorized':False}));return 2

if __name__=='__main__':raise SystemExit(main())
