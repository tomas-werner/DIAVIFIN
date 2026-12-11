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


class UnitAssignment(b.StrictBody):
    line_id:b.ID
    unit_id:b.ID
    justification:Annotated[StrictStr,Field(min_length=1,max_length=500)]

class CategoryBasis(b.StrictBody):
    category:Literal['terrain','etudes','administratif','construction','vrd','indirect','financement','autre']
    basis:Literal['unit','m2']
    justification:Annotated[StrictStr,Field(min_length=1,max_length=500)]

class DetailedCalculation(Calculation):
    cost_digest:HASH
    unit_assignments:list[UnitAssignment]=Field(max_length=MAX_LINES)
    category_bases:list[CategoryBasis]=Field(max_length=8)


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
                              label=l.val(u,'label'),surface=l.val(u,'surface_m2'),
                              building=l.val(u,'building') or None,unit_type=l.val(u,'unit_type') or None))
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


def detailed_units(src,body):
    """Allocate the existing selected project cost, never add a new cost pool.

    Direct assignments are explicit hypotheses and restricted to whole lines
    already attached to this project. Other project allocations use one
    justified category-specific key across every eligible unit. No inference
    from label, building, title deed or supplier. Missing buildings are kept
    separate within each program. This is not an inventory valuation.
    """
    base=Calculation.model_validate(body.model_dump(include=set(Calculation.model_fields)))
    cost=calculate(src,base)
    if body.cost_digest!=cost['digest']:b.fail('Calcul de cout modifie : actualiser.',409)
    units={u['id']:u for u in src['property_units']}
    codes=[str(u['code']).strip().casefold() for u in units.values() if l.text(u['code'],200)]
    if not units or len(units)!=len(src['property_units']) or len(codes)!=len(units) or len(set(codes))!=len(units):
        b.fail('Biens absents ou identites ambigues.')
    if any(not l.text(u.get('program_id'),128) for u in units.values()):
        b.fail('Programme du bien non identifie.')
    allocations=[r for r in cost['allocations'] if r['project_id']==src['project_id']]
    by_line={r['line_id']:r for r in allocations}
    if len(by_line)!=len(allocations):b.fail('Affectations projet dupliquees.',503)
    direct={r.line_id:r for r in body.unit_assignments}
    if len(direct)!=len(body.unit_assignments):b.fail('Ligne directe dupliquee.')
    for rid,r in direct.items():
        if rid not in by_line or by_line[rid]['basis']!='direct_project' or r.unit_id not in units or not r.justification.strip():
            b.fail('Affectation directe hors perimetre ou non justifiee.')
    needed={r['category'] for r in allocations if r['line_id'] not in direct}
    rules={r.category:r for r in body.category_bases}
    if len(rules)!=len(body.category_bases) or set(rules)!=needed or any(not r.justification.strip() for r in rules.values()):
        b.fail('Une cle justifiee par categorie de charges restant a repartir est requise.')
    keys={k:{uid:Decimal(1) if r.basis=='unit' else weight(u['surface'])
            for uid,u in units.items()} for k,r in rules.items()}
    details=[];by_unit=defaultdict(lambda:defaultdict(lambda:[ZERO,ZERO]))
    for line in allocations:
        rid=line['line_id'];category=line['category'];amount=Decimal(line['amount'])
        if amount!=amount.quantize(CENT):b.fail('Cout non exact au centime : regulariser la source.')
        if rid in direct:
            parts={direct[rid].unit_id:amount};basis='explicit_direct_unit'
            why=direct[rid].justification.strip();side=0
        else:
            parts=split(amount,keys[category]);basis=rules[category].basis
            why=rules[category].justification.strip();side=1
        for uid,value in parts.items():
            by_unit[uid][category][side]+=value
            details.append(dict(line_id=rid,unit_id=uid,category=category,basis=basis,
                amount=b.fmt(value),justification=why))
            if len(details)>100000:b.fail('Ventilation trop volumineuse : reduire le perimetre.',413)
    known=cost['project_cost'] is not None
    rows=[];groups=defaultdict(lambda:[ZERO,ZERO,0])
    for uid,u in sorted(units.items()):
        cats=by_unit[uid]
        d=sum((v[0] for v in cats.values()),ZERO);a=sum((v[1] for v in cats.values()),ZERO)
        building=u.get('building')
        if building is not None and not l.text(building,200):b.fail('Immeuble du bien invalide.')
        group=groups[(u['program_id'],building)];group[0]+=d;group[1]+=a;group[2]+=1
        rows.append(dict(unit_id=uid,code=u['code'],label=u['label'],program_id=u['program_id'],
            building=building,unit_type=u.get('unit_type'),surface=u['surface'],
            direct_cost=b.fmt(d) if known else None,distributed_cost=b.fmt(a) if known else None,
            allocated_cost=b.fmt(d+a) if known else None,
            categories=[dict(category=k,direct_cost=b.fmt(v[0]),distributed_cost=b.fmt(v[1]),amount=b.fmt(sum(v)))
                for k,v in sorted(cats.items())]))
    actual=sum((Decimal(r['amount']) for r in details),ZERO)
    if actual!=(Decimal(cost['project_cost']) if known else ZERO) or sum((g[0]+g[1] for g in groups.values()),ZERO)!=actual:
        b.fail('Conservation du cout projet non respectee.',503)
    for category in {r['category'] for r in allocations}:
        if sum((Decimal(r['amount']) for r in details if r['category']==category),ZERO)!=sum(
                (Decimal(r['amount']) for r in allocations if r['category']==category),ZERO):
            b.fail('Conservation de categorie non respectee.',503)
    buildings=[dict(program_id=k[0],building=k[1],unit_count=v[2],
        direct_cost=b.fmt(v[0]) if known else None,distributed_cost=b.fmt(v[1]) if known else None,
        allocated_cost=b.fmt(v[0]+v[1]) if known else None)
        for k,v in sorted(groups.items(),key=lambda x:(x[0][0],x[0][1] or ''))]
    result=dict(engine='diavifin.cost-unit-detail.design.v1',source_digest=src['digest'],
        cost_digest=cost['digest'],project_id=src['project_id'],currency='MAD',
        start=src['start'],cutoff=src['cutoff'],project_cost=cost['project_cost'],
        units=rows,buildings=buildings,allocations=details,
        property_issues=src['property_issues'],unit_count=len(units),
        missing_building_count=sum(u.get('building') is None for u in units.values()),
        project_cost_conserved=True,category_costs_conserved=True,
        cost_scope_complete=False,certified_inventory_valuation=False,
        production_authorized=False,simulation_only=True,
        note='Charges analytiques partielles uniquement. Affectations directes et cles documentees par categorie, '
        'sans preuve de lien physique. Les immeubles non renseignes restent distincts par programme. '
        'Aucun stock, cout patrimonial ou marge certifiee. Aucune ecriture.')
    result['digest']=sb.digest(result)
    return result


@router.post('/workspaces/{wid}/cost-price/unit-detail',dependencies=[Depends(c.write_guard)])
def compute_unit_detail(wid:str,body:DetailedCalculation,request:Request,response:Response,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        sp,_,state=b._space(conn,wid,user,request,body.revision)
        c.ensure_record_index(conn,sp)
        response.headers['Cache-Control']='no-store'
        return detailed_units(source(state,sp['company_id'],body),body)
