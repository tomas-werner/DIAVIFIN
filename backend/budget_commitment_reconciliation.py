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
