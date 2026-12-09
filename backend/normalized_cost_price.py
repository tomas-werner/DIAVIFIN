"""RC03.1: analytical cost calculation from a validated, scoped local ledger.
Explicit classifications, direct acquisition review, cent-exact allocation.
Not a certified CGNC valuation, not a stock ledger, no production adapter.
"""
from collections import defaultdict
from decimal import Decimal, ROUND_HALF_UP
from fractions import Fraction
from datetime import timedelta
from . import normalized_budget_actual as b, normalized_commercial_proposals as p, normalized_commercial_allocations as a, normalized_auxiliary_reconciliation as r, normalized_commercial_drafts as d, normalized_commercial_workflow as w

CATEGORIES={'terrain','etudes','administratif','construction','vrd','indirect','financement','autre'}
EXCLUDED_JOURNALS={'opening','closing','result_closing','year_end_closing','result_transfer','result_allocation'}

def _capital(acc):
    # CGNC class 3 also includes receivables and recoverable tax.
    return acc['account_class']=='2' or (acc['account_class']=='3' and acc['code'].startswith('31'))

def _project(c,co,pid):return a._valid(b._one(c,'core.project',co,p.ident(pid)))
def _positive(v):
    z=p.dec(v)
    if z<=0 or z!=z.quantize(Decimal('0.000001')):p.fail('Cle positive avec six decimales au maximum requise')
    return z

def _split(amount,weights):
    """Largest remainder in exact rational cents; deterministic ties by key."""
    if not weights:p.fail('Cle de repartition vide')
    ws={k:Fraction(_positive(v)) for k,v in weights.items()};den=sum(ws.values())
    cents=int(abs(amount)*100);sign=-1 if amount<0 else 1
    exact={k:Fraction(cents)*v/den for k,v in ws.items()}
    floors={k:v.numerator//v.denominator for k,v in exact.items()}
    left=cents-sum(floors.values())
    for k in sorted(ws,key=lambda k:(-(exact[k]-floors[k]),k))[:left]:floors[k]+=1
    return {k:Decimal(sign*v)/100 for k,v in sorted(floors.items())}

def property_unit_plan(c,company,login,project,basis='m2'):
    """Read current validated units only; planned count and exclusions are visible."""
    d._guard(c);co=p.ident(company);pid=p.ident(project)
    try:d._actor(c,co,login)
    except ValueError:w._reviewer(c,co,login)
    _project(c,co,pid)
    if basis not in ('unit','m2'):p.fail('Base immobiliere invalide')
    args=dict(co=co,pid=pid);units=[];programs=[];issues=[];evidence=[]
    for pg in r._rows(c,'SELECT * FROM sector.property_program WHERE company_id=:co AND project_id=:pid ORDER BY id',args):
        if pg['deleted_at'] is not None or pg['validation_status']!='validated':
            issues.append({'kind':'program_not_validated','program_id':pg['id']});continue
        a._valid(pg);count=0
        evidence.append(pg)
        for u in r._rows(c,'SELECT * FROM sector.property_unit WHERE company_id=:co AND program_id=:pg ORDER BY id',dict(co=co,pg=pg['id'])):
            evidence.append(u)
            if u['deleted_at'] is not None or u['validation_status']!='validated' or u['state']=='cancelled':
                issues.append({'kind':'unit_excluded','unit_id':u['id']});continue
            a._valid(u)
            if u['state'] not in ('available','reserved','sold','blocked'):p.fail('Etat bien inconnu')
            # Missing/invalid surfaces never silently turn into equal weights.
            if basis=='m2' and u['surface_m2'] is None:p.fail('Surface manquante: '+str(u['id']))
            weight=Decimal(1) if basis=='unit' else _positive(u['surface_m2'])
            units.append({'key':str(p.ident(u['id'])),'label':p.string(u['unit_code']),'weight':str(weight)})
            count+=1
        programs.append(dict(program_id=pg['id'],planned_units=pg['planned_units'],selected_units=count))
        if pg['planned_units'] is None or pg['planned_units']!=count:issues.append({'kind':'planned_count_mismatch_or_missing','program_id':pg['id']})
    if not units:p.fail('Aucun bien eligible')
    return dict(basis=basis,units=units,origin='property_register_current',programs=programs,issues=issues,source_sha256=p.digest(evidence))

def calculate(c,company,login,scenario,periods,account_rules,*,acquisitions=None,allocations=None,unit_plans=None,property_bases=None):
    """Company-wide report, selected contiguous months, no inferred cost rules.
    account_rules: {account_id: category or 'exclude'} for class 6.
    acquisitions: {line_id: {category, reason, counterpart_accounts:[ids]}}.
    allocations: {unassigned_line_id: {project_id: positive_weight}}.
    unit_plans: {project_id: {basis:'unit'|'m2'|'equivalent',units:[{key,label,weight}]}}.
    property_bases: {project_id:'unit'|'m2'}; exclusive with manual unit plan.
    """
    d._guard(c);co=p.ident(company)
    if not isinstance(periods,(list,tuple)) or not periods or len(periods)>120:p.fail('Periodes uniques requises')
    for pid in periods:p.ident(pid)
    if len(set(periods))!=len(periods):p.fail('Periodes uniques requises')
    for seq in (account_rules,acquisitions,allocations,unit_plans,property_bases):
        if seq is not None and not isinstance(seq,dict):p.fail('Parametrage dictionnaire requis')
    acquisitions=acquisitions or {};allocations=allocations or {};unit_plans=unit_plans or {};property_bases=property_bases or {}
    for mapping in (account_rules,acquisitions,allocations,unit_plans,property_bases):
        for key in mapping:p.ident(key)
    if set(unit_plans)&set(property_bases):p.fail('Deux bases unitaires pour un projet')
    comps=sorted((b.compare(c,co,login,scenario,p.ident(pid)) for pid in periods),key=lambda x:x['start_date'])
    for i,x in enumerate(comps):
        if i and p.day(comps[i-1]['end_date'])+timedelta(days=1)!=p.day(x['start_date']):p.fail('Horizon mensuel non contigu')
    accounts={}
    def account(rid):
        rid=p.ident(rid)
        if rid not in accounts:accounts[rid]=a._valid(b._one(c,'accounting.account',co,rid))
        return accounts[rid]
    for rid,cat in account_rules.items():
        if account(rid)['account_class']!='6' or not isinstance(cat,str) or cat not in CATEGORIES|{'exclude'}:p.fail('Regle de charge invalide')
    entries={};lines={};expense_ids=set();capital_ids=set();evidence=[]
    for comp in comps:
        for row in comp['rows']:
            if row['account_code'].startswith('6'):expense_ids.update(row['actual_line_ids'])
        for h in r._rows(c,"SELECT * FROM accounting.journal_entry WHERE company_id=:co AND period_id=:pe AND posting_state='posted' AND validation_status='validated' AND deleted_at IS NULL ORDER BY id",dict(co=co,pe=comp['period_id'])):
            typ=b._one(c,'accounting.journal',co,h['journal_id'])['journal_type']
            if typ in EXCLUDED_JOURNALS:continue
            ls=r._rows(c,'SELECT * FROM accounting.journal_line WHERE company_id=:co AND entry_id=:eid ORDER BY id',dict(co=co,eid=h['id']))
            if h['id'] in entries:p.fail('Ecriture dupliquee')
            entries[h['id']]=(h,typ,ls);evidence.append([h,ls])
            for z in ls:
                lid=p.ident(z['id']);cl=account(z['account_id'])['account_class']
                if lid in lines:p.fail('Ligne dupliquee')
                lines[lid]=(z,h,typ,cl)
                if _capital(account(z['account_id'])):capital_ids.add(lid)
    if expense_ids!={lid for lid,(_,_,_,cl) in lines.items() if cl=='6'}:p.fail('Grain comptable non concordant')
    if not set(acquisitions)<=capital_ids:p.fail('Acquisition hors perimetre')
    # Only direct external purchase debits. All other entry lines must be
    # explicitly allowed class 4/5 or 34 counterpart accounts, and every class 2/3
    # line in the entry must be reviewed. Internal transfers are rejected.
    for lid,spec in acquisitions.items():
        if not isinstance(spec,dict) or set(spec)!={'category','reason','counterpart_accounts'} or spec['category'] not in CATEGORIES:p.fail('Justification acquisition invalide')
        p.string(spec['reason'],500);z,h,typ,_=lines[lid]
        if typ!='purchase' or p.money(z['debit'])<=0 or p.money(z['credit'])!=0 or h['source_document_id'] is None:p.fail('Acquisition directe documentee sur journal achat requise')
        p.ident(h['source_document_id'])
        allowed=spec['counterpart_accounts']
        if not isinstance(allowed,list) or not allowed or len(set(allowed))!=len(allowed):p.fail('Contreparties explicites requises')
        for aid in allowed:
            if account(aid)['account_class'] not in ('4','5') and not account(aid)['code'].startswith('34'):p.fail('Contrepartie acquisition non externe')
        _,_,ls=entries[h['id']]
        noncapital=[x for x in ls if not _capital(account(x['account_id']))]
        if not noncapital or any(x['account_id'] not in allowed for x in noncapital) or not any(p.money(x['credit'])>0 for x in noncapital) or any(p.money(x['debit'])>0 and not account(x['account_id'])['code'].startswith('34') for x in noncapital):p.fail('Transfert interne ou contrepartie non autorisee')
        if any(x['id'] not in acquisitions for x in ls if _capital(account(x['account_id']))):p.fail('Acquisition partiellement classee')
        if r._rows(c,"SELECT id FROM accounting.journal_entry WHERE company_id=:co AND source_document_id=:doc AND id<>:eid AND posting_state='posted' AND validation_status='validated' AND deleted_at IS NULL",dict(co=co,doc=h['source_document_id'],eid=h['id'])):p.fail('Document acquisition partage avec autre ecriture: revue requise')
    selected={};skipped=defaultdict(list)
    for lid in sorted(expense_ids|capital_ids):
        z,h,typ,cl=lines[lid];amount=p.money(z['debit'])-p.money(z['credit'])
        if cl=='6':
            cat=account_rules.get(z['account_id']);kind='expense'
            if any(_capital(account(x['account_id'])) for x in entries[h['id']][2]):
                skipped['expense_with_capital_or_stock_review'].append(dict(line_id=lid,entry_id=h['id'],account_id=z['account_id'],amount=b._fmt(amount),project_id=z['project_id']));continue
        else:cat=acquisitions[lid]['category'] if lid in acquisitions else None;kind='direct_acquisition'
        if cat is None or cat=='exclude':
            k='explicitly_excluded' if cat=='exclude' else 'unclassified_expense' if cl=='6' else 'capital_or_stock_not_selected'
            skipped[k].append(dict(line_id=lid,entry_id=h['id'],account_id=z['account_id'],amount=b._fmt(amount),project_id=z['project_id']));continue
        selected[lid]=(z,h,kind,cat,amount)
    if not set(allocations)<=set(selected):p.fail('Repartition sur ligne non retenue')
    result_rows=[];unassigned=[];totals=defaultdict(lambda:p.ZERO);proj_sources=defaultdict(list);project_cache={}
    def project(pid):
        if pid not in project_cache:project_cache[pid]=_project(c,co,pid)
        return project_cache[pid]
    for lid,(z,h,kind,cat,amount) in selected.items():
        pid=z['project_id']
        if pid is not None:
            if lid in allocations:p.fail('Double ventilation d une ligne deja affectee')
            project(pid);parts={pid:amount};basis='direct_project'
        elif lid in allocations:
            weights=allocations[lid]
            if not isinstance(weights,dict):p.fail('Cle par projet requise')
            for k in weights:project(p.ident(k))
            parts=_split(amount,weights);basis='explicit_weights'
        else:
            unassigned.append(dict(line_id=lid,amount=b._fmt(amount),category=cat));continue
        for dest,part in parts.items():
            item=dict(line_id=lid,entry_id=h['id'],period_id=h['period_id'],account_id=z['account_id'],account_code=account(z['account_id'])['code'],cost_center_id=z['cost_center_id'],category=cat,source_kind=kind,project_id=dest,allocation_basis=basis,amount=b._fmt(part))
            if kind=='direct_acquisition':item.update(source_document_id=h['source_document_id'],selection_reason=acquisitions[lid]['reason'],counterpart_accounts=sorted(acquisitions[lid]['counterpart_accounts']))
            result_rows.append(item);totals[(dest,cat)]+=part;proj_sources[dest].append(item)
    plans={}
    for pid,plan in unit_plans.items():
        project(pid)
        if not isinstance(plan,dict) or set(plan)!={'basis','units'}:p.fail('Plan unitaire manuel invalide')
        plans[pid]=dict(plan,origin='manual_unverified',issues=[])
    for pid,basis in property_bases.items():plans[pid]=property_unit_plan(c,co,login,pid,basis)
    projects=[]
    for pid in sorted(set(proj_sources)|set(plans)):
        rows=proj_sources[pid];total=sum((Decimal(x['amount']) for x in rows),p.ZERO) if rows else None
        plan=plans.get(pid);unit_result=None
        if plan is not None:
            basis=plan['basis'];units=plan['units']
            if basis not in ('unit','m2','equivalent') or not isinstance(units,list) or not units or len(units)>100000:p.fail('Base unitaire invalide')
            keys={};labels={}
            for u in units:
                if not isinstance(u,dict) or set(u)!={'key','label','weight'}:p.fail('Unite invalide')
                key=p.string(u['key'],120);labels[key]=p.string(u['label']);weight=_positive(u['weight'])
                if key in keys or (basis=='unit' and weight!=1):p.fail('Unite dupliquee ou poids incompatible')
                keys[key]=weight
            den=sum(keys.values());split=_split(total,keys) if total is not None else {}
            unit_result=dict(basis=basis,origin=plan['origin'],denominator=str(den),cost_per_basis=b._fmt((total/den).quantize(p.CENT,rounding=ROUND_HALF_UP)) if total is not None else None,units=[dict(key=k,label=labels[k],weight=str(keys[k]),allocated_cost=b._fmt(split[k]) if total is not None else None) for k in sorted(keys)],issues=plan['issues'],source_sha256=plan.get('source_sha256'),programs=plan.get('programs'))
        projects.append(dict(project_id=pid,total_selected_cost=b._fmt(total),categories={cat:b._fmt(v) for (pr,cat),v in sorted(totals.items()) if pr==pid},source_line_ids=sorted({x['line_id'] for x in rows}),unit_result=unit_result))
    selected_total=sum((x[4] for x in selected.values()),p.ZERO);distributed=sum((Decimal(x['amount']) for x in result_rows),p.ZERO);pending=sum((Decimal(x['amount']) for x in unassigned),p.ZERO)
    if distributed+pending!=selected_total:p.fail('Conservation des couts non respectee')
    result=dict(schema='diavifin.v5.rc031.cost-price.v1',company_id=co,scenario_id=scenario,period_ids=[x['period_id'] for x in comps],start_date=comps[0]['start_date'],end_date=comps[-1]['end_date'],currency='MAD',projects=projects,allocations=result_rows,unassigned=unassigned,excluded=dict(skipped),totals=dict(selected=b._fmt(selected_total) if selected else None,distributed=b._fmt(distributed) if result_rows else None,unassigned=b._fmt(pending) if unassigned else None),policy_sha256=p.digest([sorted(account_rules.items()),sorted(acquisitions.items()),sorted((lid,sorted(ws.items())) for lid,ws in allocations.items()),sorted(unit_plans.items()),sorted(property_bases.items())]),source_sha256=p.digest([comps,evidence,sorted(accounts.items()),sorted(project_cache.items()),sorted(plans.items())]),cost_scope_complete=False,certified_inventory_valuation=False,production_authorized=False,postgresql_runtime_verified=False)
    result['sha256']=p.digest(result);return result
