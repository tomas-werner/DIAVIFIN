"""Analytical cost design on the authoritative pilot, read-only.

Reuse the controlled budget actuals and the exact-cent normalized allocator.
No implied inventory valuation, accounting posting, or acquisition cost.
A common explicit key for eligible unassigned expenses is a scenario choice;
costs already assigned to a project must never be split a second time.
"""
from collections import Counter, defaultdict
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Annotated, Literal
from fastapi import APIRouter, Depends, Request, Response
from pydantic import Field, StrictInt, StrictStr
from . import collaboration as c, accounting_ledger as l, analytic_budget as ab
from . import budget_builder as b, statement_builder as sb, planning_controls as pc
from .normalized_cost_price import _split, CATEGORIES, EXCLUDED_JOURNALS

router=APIRouter(prefix='/api/collab',tags=['pilot-cost-price'])
MAX_LINES=3000
ZERO=Decimal(0)
CENT=Decimal('0.01')
HASH=Annotated[StrictStr,Field(pattern=r'^[a-f0-9]{64}$')]
Weight=Annotated[StrictStr,Field(pattern=r'^[0-9]{1,9}(\.[0-9]{1,6})?$',max_length=16)]
Category=Literal['terrain','etudes','administratif','construction','vrd','indirect','financement','autre','exclude']

class Selection(b.StrictBody):
    revision:StrictInt=Field(ge=0,le=2147483646)
    scenario_id:b.ID
    cutoff_period_id:b.ID
    project_id:b.ID

class Rule(b.StrictBody):
    account_id:b.ID
    category:Category
    justification:Annotated[StrictStr,Field(min_length=1,max_length=500)]

class Share(b.StrictBody):
    project_id:b.ID
    weight:Weight

class Calculation(Selection):
    source_digest:HASH
    rules:list[Rule]=Field(max_length=500)
    shares:list[Share]=Field(max_length=150)
    allocation_reason:Annotated[StrictStr,Field(max_length=500)]
    unit_basis:Literal['none','unit','m2']='none'


def total(values):
    seq=list(values)
    return sum(seq,ZERO) if seq else None

def weight(raw):
    try:
        if isinstance(raw,bool):raise ValueError()
        d=Decimal(str(raw))
        if not d.is_finite() or not ZERO<d<=Decimal('999999999.999999') or d!=d.quantize(Decimal('0.000001')):
            raise ValueError()
        return d
    except (ValueError,TypeError,InvalidOperation):
        b.fail('Ponderation positive exacte requise (six decimales maximum).')

def split(amount,weights):
    if amount!=amount.quantize(CENT) or not weights:
        b.fail('Repartition au centime impossible.',503)
    result=_split(amount,{k:weight(v) for k,v in weights.items()})
    if sum(result.values(),ZERO)!=amount:
        b.fail('Conservation des couts non respectee.',503)
    return result

def source(state,cid,body):
    records,co,scenario,year,periods=b.horizon(state,cid,body.scenario_id)
    project=l.row('core.project',records,body.project_id,cid)
    pids=[p['id'] for _,_,p in periods]
    if body.cutoff_period_id not in pids:b.fail('Arrete hors horizon.')
    selected=periods[:pids.index(body.cutoff_period_id)+1]
    projects=sorted([dict(id=r['id'],code=l.val(r,'code'),name=l.val(r,'name'),status=r['status'])
                     for r in ab.live(records,'core.project',cid)],key=lambda x:x['id'])
    if len(projects)>150:b.fail('Trop de projets pour cette simulation.',413)
    _,grouped=l.group(records)
    entries={};lines=[];capital=[];seen=set();excluded=Counter()
    for start,end,p in selected:
        report=ab.report(state,cid,ab.Request(revision=body.revision,scenario_id=scenario['id'],
                     period_id=p['id'],plan_type='budget',budget_scope='working'))
        excluded.update(report['excluded'])
        for r in report['rows']:
            if not r['account_code'].startswith('6'):continue
            subtotal=ZERO
            for rid in r['actual_line_ids']:
                if rid in seen:b.fail('Ligne comptable dupliquee.',503)
                seen.add(rid)
                z=l.row(l.LINE,records,rid,cid,year['id'])
                h=l.row(l.ENTRY,records,l.val(z,'entry_id'),cid,year['id'])
                if h['id'] not in entries:
                    j,opening,_=l.validate_entry(records,h,grouped[h['id']])
                    if h['status']!='approved' or not l.managed(h):
                        b.fail('Ecriture non controlee.',503)
                    accounts=[l.row(l.ACCOUNT,records,l.val(x,'account_id'),cid) for x in grouped[h['id']]]
                    # Mixed postings may capitalize/reclassify costs; do not
                    # count their class-6 lines as an independent acquisition.
                    mixed=any(l.val(a,'code').startswith(('2','31')) for a in accounts)
                    special=opening or l.val(j,'journal_type') in EXCLUDED_JOURNALS
                    entries[h['id']]=(mixed,special)
                mixed,special=entries[h['id']]
                amount=l.amount(l.val(z,'debit'))-l.amount(l.val(z,'credit'))
                subtotal+=amount
                if l.val(z,'account_id')!=r['account_id'] or (l.val(z,'project_id') or '')!=r['project_id'] or (l.val(z,'cost_center_id') or '')!=r['cost_center_id']:
                    b.fail('Grain comptable divergent.',503)
                lines.append(dict(id=rid,entry_id=h['id'],period_id=p['id'],
                    account_id=r['account_id'],account_code=r['account_code'],account_name=r['account_name'],
                    project_id=r['project_id'] or None,cost_center_id=r['cost_center_id'] or None,
                    cost_center_code=r['cost_center_code'],label=l.val(z,'label'),date=l.val(h,'accounting_date'),
                    amount=b.fmt(amount),exclusion='closing_or_opening' if special else 'capital_or_stock_mixed' if mixed else None))
                if len(lines)>MAX_LINES:b.fail('Trop de lignes : reduire le perimetre.',413)
            if r['actual_line_ids'] and (r['actual'] is None or subtotal!=Decimal(r['actual'])):
                b.fail('Total de charges divergent.',503)
        # Separate inventory of controlled balance-sheet stock/CAPEX movements,
        # not a cost pool. Include entries without a class-6 counterpart.
        for h in ab.live(records,l.ENTRY,cid):
            dt=l.iso(l.val(h,'accounting_date'))
            if h.get('year')!=year['id'] or not l.managed(h) or h['status']!='approved' or not dt or not start<=dt<=end:continue
            candidates=[]
            for z in grouped[h['id']]:
                account=l.row(l.ACCOUNT,records,l.val(z,'account_id'),cid)
                code=l.val(account,'code')
                if isinstance(code,str) and code.startswith(('2','31')):
                    candidates.append((z,code))
            if not candidates:continue
            j,opening,_=l.validate_entry(records,h,grouped[h['id']])
            for z,code in candidates:
                capital.append(dict(id=z['id'],account_code=code,project_id=l.val(z,'project_id'),
                    period_id=p['id'],kind='stock' if code.startswith('31') else 'immobilisation',
                    amount=b.fmt(l.amount(l.val(z,'debit'))-l.amount(l.val(z,'credit'))),
                    closing_or_opening=opening or l.val(j,'journal_type') in EXCLUDED_JOURNALS))
                if len(capital)>MAX_LINES:b.fail('Trop de mouvements patrimoniaux.',413)
    account_map={}
    for line in lines:
        if line['exclusion'] is None:
            account_map[line['account_id']]=dict(id=line['account_id'],code=line['account_code'],name=line['account_name'])
    if len(account_map)>500:b.fail('Trop de comptes a classer.',413)
    programs=[];units=[];issues=[]
    for pg in ab.live(records,'sector.property_program',cid):
        if l.val(pg,'project_id')!=project['id']:continue
        if pg['status']!='approved':
            issues.append(dict(kind='program_not_approved',id=pg['id']));continue
        count=0
        for u in ab.live(records,'sector.property_unit',cid):
            if l.val(u,'program_id')!=pg['id']:continue
            if u['status']!='approved' or l.val(u,'state') not in ('available','reserved','sold','blocked'):
                issues.append(dict(kind='unit_excluded',id=u['id']));continue
            units.append(dict(id=u['id'],program_id=pg['id'],code=l.val(u,'unit_code'),
                              label=l.val(u,'label'),surface=l.val(u,'surface_m2')))
            count+=1
        planned=l.val(pg,'planned_units')
        programs.append(dict(id=pg['id'],planned_units=planned,eligible_units=count))
        try:matches=not isinstance(planned,bool) and Decimal(str(planned))==count
        except (InvalidOperation,TypeError,ValueError):matches=False
        if not matches:issues.append(dict(kind='planned_count_mismatch_or_missing',id=pg['id']))
    if len(units)>2000:b.fail('Trop de biens pour cette simulation.',413)
    result=dict(engine='diavifin.pilot-cost-price.v1',revision=body.revision,company_id=cid,
        scenario_id=scenario['id'],year_id=year['id'],project_id=project['id'],project=l.val(project,'name'),
        start=selected[0][0].isoformat(),cutoff=selected[-1][1].isoformat(),currency='MAD',
        projects=projects,accounts=sorted(account_map.values(),key=lambda x:(x['code'],x['id'])),
        lines=sorted(lines,key=lambda x:(x['date'],x['id'])),capital_movements=sorted(capital,key=lambda x:x['id']),
        property_units=sorted(units,key=lambda x:x['id']),programs=sorted(programs,key=lambda x:x['id']),
        property_issues=sorted(issues,key=lambda x:(x['kind'],x['id'])),excluded_sources=dict(excluded),
        cost_scope_complete=False,production_authorized=False)
    result['digest']=sb.digest(result)
    return result

def calculate(src,body):
    if body.source_digest!=src['digest']:b.fail('Sources modifiees : actualiser.',409)
    rules={x.account_id:x for x in body.rules}
    if len(rules)!=len(body.rules) or set(rules)!={x['id'] for x in src['accounts']}:
        b.fail('Classer explicitement chaque compte eligible, sans doublon.')
    if any(not x.justification.strip() for x in body.rules):b.fail('Justification de classement obligatoire.')
    weights={x.project_id:weight(x.weight) for x in body.shares}
    if len(weights)!=len(body.shares) or not set(weights)<={x['id'] for x in src['projects']}:
        b.fail('Cle de repartition hors societe ou dupliquee.')
    if weights and not body.allocation_reason.strip():b.fail('Justifier la cle commune.')
    selected=[];allocations=[];unassigned=[];excluded=[]
    for line in src['lines']:
        amt=Decimal(line['amount'])
        rule=rules.get(line['account_id'])
        if line['exclusion'] or rule is None or rule.category=='exclude':
            excluded.append(dict(**line,reason=line['exclusion'] or 'explicit_exclusion',
                                 justification=rule.justification if rule else None))
            continue
        selected.append(amt)
        if line['project_id']:
            parts={line['project_id']:amt};basis='direct_project'
        elif weights:
            parts=split(amt,weights);basis='explicit_common_weights'
        else:
            unassigned.append(dict(**line,category=rule.category));continue
        for pid,part in parts.items():
            allocations.append(dict(line_id=line['id'],period_id=line['period_id'],account_id=line['account_id'],
                  account_code=line['account_code'],project_id=pid,cost_center_id=line['cost_center_id'],
                  cost_center_code=line['cost_center_code'],category=rule.category,
                  basis=basis,amount=b.fmt(part)))
    selected_total=total(selected)
    distributed=total(Decimal(x['amount']) for x in allocations)
    pending=total(Decimal(x['amount']) for x in unassigned)
    if (distributed or ZERO)+(pending or ZERO)!=(selected_total or ZERO):
        b.fail('Conservation des charges non respectee.',503)
    groups=defaultdict(list);categories=defaultdict(list);centers=defaultdict(list)
    for x in allocations:
        amt=Decimal(x['amount']);groups[x['project_id']].append(amt)
        if x['project_id']==src['project_id']:
            categories[x['category']].append(amt)
            centers[(x['cost_center_id'] or '',x['cost_center_code'] or '')].append(amt)
    cost=total(groups[src['project_id']])
    unit_result=None
    if body.unit_basis!='none':
        units=src['property_units']
        if not units:b.fail('Aucun bien immobilier approuve eligible.')
        keys={};codes=set()
        for u in units:
            if not l.text(u['code'],200) or u['code'].strip().casefold() in codes:
                b.fail('Code de bien absent ou duplique.')
            codes.add(u['code'].strip().casefold())
            keys[u['id']]=Decimal(1) if body.unit_basis=='unit' else weight(u['surface'])
        parts=split(cost,keys) if cost is not None else {}
        den=sum(keys.values(),ZERO)
        unit_result=dict(basis=body.unit_basis,denominator=b.fmt(den),
            cost_per_basis=b.fmt((cost/den).quantize(CENT,rounding=ROUND_HALF_UP)) if cost is not None else None,
            units=[dict(id=u['id'],code=u['code'],label=u['label'],weight=b.fmt(keys[u['id']]),
                        allocated_cost=b.fmt(parts.get(u['id']))) for u in units],
            completeness_verified=False,issues=src['property_issues'])
    result=dict(source_digest=src['digest'],project_id=src['project_id'],currency='MAD',
        start=src['start'],cutoff=src['cutoff'],total_selected_cost=b.fmt(selected_total),
        total_allocated=b.fmt(distributed),unassigned_cost=b.fmt(pending),project_cost=b.fmt(cost),
        excluded_charge_total=b.fmt(total(Decimal(x['amount']) for x in excluded)),
        projects=[dict(**p,allocated_cost=b.fmt(total(groups[p['id']]))) for p in src['projects']],
        categories=[dict(category=k,amount=b.fmt(total(v))) for k,v in sorted(categories.items())],
        centers=[dict(cost_center_id=k[0] or None,code=k[1],amount=b.fmt(total(v))) for k,v in sorted(centers.items())],
        allocations=allocations,unassigned=unassigned,excluded=excluded,unit_result=unit_result,
        stock_movement_count=sum(x['kind']=='stock' for x in src['capital_movements']),
        capex_movement_count=sum(x['kind']=='immobilisation' for x in src['capital_movements']),
        capital_movements=src['capital_movements'],cost_scope_complete=False,
        certified_inventory_valuation=False,production_authorized=False,
        note='Charges de classe 6 controlees et classees sur la periode, nettes des credits. Ce cout analytique partiel ne vaut pas cout de revient complet du bien. Les mouvements de stocks et immobilisations ne sont pas inclus. Cle commune seulement pour les charges sans projet. Aucun chiffre manquant transforme en zero; aucune ecriture, validation ou marge certifiee.')
    result['digest']=sb.digest(result)
    return result

@router.post('/workspaces/{wid}/cost-price/source',dependencies=[Depends(c.write_guard)])
def preview(wid:str,body:Selection,request:Request,response:Response,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        sp,_,state=b._space(conn,wid,user,request,body.revision)
        c.ensure_record_index(conn,sp)
        response.headers['Cache-Control']='no-store'
        return source(state,sp['company_id'],body)

@router.post('/workspaces/{wid}/cost-price/calculate',dependencies=[Depends(c.write_guard)])
def compute(wid:str,body:Calculation,request:Request,response:Response,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        sp,_,state=b._space(conn,wid,user,request,body.revision)
        c.ensure_record_index(conn,sp)
        response.headers['Cache-Control']='no-store'
        return calculate(source(state,sp['company_id'],body),body)
