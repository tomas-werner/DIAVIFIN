"""Conditional reconciliation of committed cost envelopes and controlled actuals.

A contract amount or payment is not a class-6 charge. The operator supplies
a committed cost envelope on the selected horizon and assigns whole eligible
ledger lines explicitly. Signed debit-credit amounts come from the server.
Nothing here posts entries, validates a contract, or authorizes expenditure.
"""
from collections import defaultdict
from decimal import Decimal
from typing import Annotated
from pydantic import Field,StrictStr
from . import accounting_ledger as l, budget_builder as b, planning_controls as pc, statement_builder as sb

MAX_LINES=2000
Money=Annotated[StrictStr,Field(pattern=r'^[0-9]{1,12}(\.[0-9]{1,4})?$',max_length=17)]
Reason=Annotated[StrictStr,Field(min_length=1,max_length=500)]
ZERO=Decimal(0)

class Envelope(b.StrictBody):
    contract_id:b.ID
    committed_cost:Money
    reason:Reason

class Assignment(b.StrictBody):
    line_id:b.ID
    contract_id:b.ID

def actual_inventory(records,src):
    cid=src['company_id'];project=src['project']['id'];year=src['year_id']
    lines=[];seen=set()
    for month in src['monthly']:
        ids=month['actual_line_ids']
        if not month['actual_in_scope'] and (ids or month['actual'] is not None):
            b.fail('Realise hors arrete.',503)
        if len(lines)+len(ids)>MAX_LINES:b.fail('Trop de lignes a rapprocher : reduire le perimetre.',413)
        subtotal=ZERO
        for rid in ids:
            if rid in seen:b.fail('Ligne comptable dupliquee dans le comparatif.',503)
            seen.add(rid)
            r=l.row(l.LINE,records,rid,cid,year);v=r['values']
            e=l.row(l.ENTRY,records,v['entry_id'],cid,year)
            account=l.row(l.ACCOUNT,records,v['account_id'],cid)
            code=l.val(account,'code');dt=l.val(e,'accounting_date')
            period=month['period']
            if (not l.managed(r) or not l.managed(e) or r['status']!='approved'
                or e['status']!='approved' or v.get('project_id')!=project
                or not isinstance(code,str) or not code.startswith('6')
                or not period['start_date']<=dt<=period['end_date']):
                b.fail('Ligne hors perimetre comptable controle.',503)
            value=l.amount(v['debit'])-l.amount(v['credit'])
            subtotal+=value
            lines.append(dict(id=rid,entry_id=e['id'],date=dt,
                              period_id=period['id'],account_id=account['id'],
                              account_code=code,account_name=l.val(account,'name'),
                              cost_center_id=v.get('cost_center_id') or None,
                              piece_reference=l.val(e,'piece_reference'),
                              label=v.get('label'),amount=b.fmt(value)))
        if (month['actual'] is None)!=(not ids) or (ids and subtotal!=Decimal(month['actual'])):
            b.fail('Le detail comptable ne correspond pas au realise.',503)
    lines.sort(key=lambda x:(x['date'],x['account_code'],x['id']))
    actual=sum((Decimal(x['amount']) for x in lines),ZERO)
    if (src['actual_entered'] is None)!=(not lines) or (lines and actual!=Decimal(src['actual_entered'])):
        b.fail('Total du realise incoherent.',503)
    result=dict(source_digest=src['digest'],lines=lines,
                contracts=[dict(id=x['id'],reference=x['reference'],
                                after_horizon=x['after_horizon']) for x in src['contracts']],
                actual_entered=src['actual_entered'],production_authorized=False)
    result['digest']=sb.digest(result)
    return result

def calculate(inventory,body):
    if inventory['digest']!=body.inventory_digest:
        b.fail('Inventaire comptable modifie : recharger les sources.',409)
    contracts={x['id']:x for x in inventory['contracts']}
    env={x.contract_id:x for x in body.envelopes}
    if len(env)!=len(body.envelopes) or set(env)!=set(contracts):
        b.fail('Une enveloppe justifiee par marche est requise.')
    lines={x['id']:x for x in inventory['lines']}
    by_contract=defaultdict(list);used=set()
    for assignment in body.assignments:
        rid=assignment.line_id;cid=assignment.contract_id
        if rid in used or rid not in lines or cid not in contracts:
            b.fail('Ecriture en double ou rattachement hors perimetre.')
        if contracts[cid]['after_horizon']:
            b.fail('Affectation interdite a un marche hors horizon.')
        used.add(rid);by_contract[cid].append(lines[rid])
    rows=[]
    for cid,ct in contracts.items():
        e=env[cid];cost=pc.amount(e.committed_cost,'money')
        if not e.reason.strip():b.fail('Justification non vide obligatoire.')
        if ct['after_horizon'] and cost!=ZERO:b.fail('Marche hors horizon : enveloppe nulle obligatoire.')
        linked=by_contract[cid]
        actual=sum((Decimal(x['amount']) for x in linked),ZERO)
        remaining=max(ZERO,cost-actual);overrun=max(ZERO,actual-cost)
        # Match the existing commitments amount contract (four decimals, cap).
        pc.amount(b.fmt(remaining),'money')
        rows.append(dict(contract_id=cid,reference=ct['reference'],committed_cost=b.fmt(cost),
                         actual_assigned=b.fmt(actual),actual_line_count=len(linked),
                         actual_line_ids=sorted(x['id'] for x in linked),remaining_cost=b.fmt(remaining),
                         recognized_overrun=b.fmt(overrun),negative_actual=actual<ZERO,
                         reason=e.reason.strip()))
    unassigned=[x for rid,x in lines.items() if rid not in used]
    total=lambda key:b.fmt(sum((Decimal(r[key]) for r in rows),ZERO))
    result=dict(inventory_digest=inventory['digest'],source_digest=inventory['source_digest'],
                rows=rows,actual_assigned=total('actual_assigned'),
                unassigned_actual=b.fmt(sum((Decimal(x['amount']) for x in unassigned),ZERO)),
                unassigned_count=len(unassigned),actual_entered=inventory['actual_entered'],
                remaining_commitments=total('remaining_cost'),recognized_overruns=total('recognized_overrun'),
                conditional=True,production_authorized=False,
                note='Enveloppes de charges engagees sur le meme horizon, non montants bruts de marche. Affectations explicites d ecritures entieres. Les charges non affectees restent dans le realise total. Zero affecte ne prouve pas zero realise. Le reste est max(0, enveloppe - realise net affecte) ; les depassements deja reconnus sont distincts. Aucune couverture certifiee ni validation.')
    result['digest']=sb.digest(result)
    return result


def completion_preview(src,inventory,body):
    """Conditional project estimate at completion in the class-6 budget basis.

    Contract remaining costs are rebuilt from explicit actual assignments.
    Other commitments and not-yet-committed work are disjoint operator
    hypotheses. Invoices, certificates, payments and stock are not added.
    Neither a missing actual nor a missing budget is converted to zero.
    """
    if src['digest']!=body.source_digest or inventory['source_digest']!=src['digest']:
        b.fail('Sources modifiees : recalculer le rapprochement.',409)
    reconciled=calculate(inventory,body)
    if inventory['actual_entered']!=src['actual_entered']:
        b.fail('Realise source divergent.',503)
    def reason(value):
        if not value.strip():b.fail('Justification non vide obligatoire.')
        return value.strip()
    other=pc.amount(body.other_committed_cost,'money')
    uncommitted=pc.amount(body.uncommitted_future_cost,'money')
    remaining=Decimal(reconciled['remaining_commitments'])
    etc=remaining+other+uncommitted
    actual=Decimal(src['actual_entered']) if src['actual_entered'] is not None else None
    budget=Decimal(src['budget_entered']) if src['budget_entered'] is not None else None
    assigned=Decimal(reconciled['actual_assigned'])
    unassigned=Decimal(reconciled['unassigned_actual'])
    if actual is not None and assigned+unassigned!=actual:
        b.fail('Conservation du realise non respectee.',503)
    if actual is None and (assigned or unassigned or inventory['lines']):
        b.fail('Realise inconnu avec mouvements.',503)
    complete_budget=(budget is not None and src['budget_missing_grains']==0
        and bool(src['monthly']) and all(x['budget'] is not None for x in src['monthly']))
    # Only explicit operator coverage can unlock a conditional forecast.
    # It never proves historical or accounting completeness.
    conditional=body.coverage_confirmed
    eac=actual+etc if conditional and actual is not None else None
    consumed=actual+remaining+other if conditional and actual is not None else None
    availability=budget-consumed if complete_budget and consumed is not None else None
    variance=budget-eac if complete_budget and eac is not None else None
    markets=[]
    for row in reconciled['rows']:
        actual_market=Decimal(row['actual_assigned'])
        rest=Decimal(row['remaining_cost'])
        markets.append(dict(contract_id=row['contract_id'],reference=row['reference'],
            committed_cost=row['committed_cost'],actual_assigned=row['actual_assigned'],
            remaining_committed_cost=row['remaining_cost'],
            estimated_cost_at_completion=b.fmt(actual_market+rest),
            recognized_overrun=row['recognized_overrun'],
            actual_line_count=row['actual_line_count'],negative_actual=row['negative_actual']))
    if sum((Decimal(r['remaining_committed_cost']) for r in markets),ZERO)!=remaining:
        b.fail('Conservation des engagements non respectee.',503)
    result=dict(engine='diavifin.project-completion.design.v1',source_digest=src['digest'],
        inventory_digest=inventory['digest'],reconciliation_digest=reconciled['digest'],
        revision=src['revision'],company_id=src['company_id'],project_id=src['project']['id'],
        scenario_id=src['scenario']['id'],year_id=src['year_id'],cutoff=src['cutoff'],
        horizon_end=src['horizon_end'],currency='MAD',budget_scope=src['budget_scope'],
        budget_entered=b.fmt(budget),budget_grid_complete=complete_budget,
        actual_entered=b.fmt(actual),actual_assigned=b.fmt(assigned),
        actual_unassigned=b.fmt(unassigned),unassigned_line_count=reconciled['unassigned_count'],
        remaining_market_commitments=b.fmt(remaining),other_committed_cost=b.fmt(other),
        uncommitted_future_cost=b.fmt(uncommitted),future_cost_estimate=b.fmt(etc),
        cost_at_completion=b.fmt(eac),budget_available_before_uncommitted=b.fmt(availability),
        variance_at_completion=b.fmt(variance),
        projected_overrun=b.fmt(max(-variance,ZERO)) if variance is not None else None,
        recognized_market_overruns=reconciled['recognized_overruns'],markets=markets,
        other_reason=reason(body.other_reason),uncommitted_reason=reason(body.uncommitted_reason),
        coverage_confirmed_by_operator=conditional,coverage_reason=reason(body.coverage_reason),
        accounting_coverage_certified=False,market_cost_basis_certified=False,
        actuals_conserved=True,conditional=True,production_authorized=False,
        note='Simulation sur charges de classe 6 du projet et horizon du scenario. '
        'Le cout a terminaison conditionnel est le realise net plus engagements restants '
        'plus autres engagements et depenses non engagees estimees sans chevauchement. '
        'Budget incomplet ou realise absent : ecart inconnu. Aucun ajout des factures, '
        'decomptes, paiements, stocks ou immobilisations. Aucune autorisation de depense.')
    result['digest']=sb.digest(result)
    return result
