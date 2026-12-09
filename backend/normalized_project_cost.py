"""RC03: read-only project cost cockpit over existing normalized sources.
Current validated records, not a reconstruction of historical approval states.
Do not add contract, certification, invoice, payment and ledger amounts together.
Only memory SQLite through the existing guarded budget comparison.
"""
from decimal import Decimal
from collections import Counter
from . import normalized_budget_actual as b, normalized_commercial_proposals as p, normalized_commercial_allocations as a, normalized_auxiliary_reconciliation as r

CONTRACT='operations.contract'
PROGRESS='sector.project_progress'


def _sum(values):
    values=list(values)
    return b._fmt(sum((Decimal(v) for v in values),p.ZERO)) if values else None


def report(c,company,login,scenario,period,project,plan_type='budget'):
    # The comparator verifies the actor, period, accounts, balance, and grain.
    comparison=b.compare(c,company,login,scenario,period,plan_type)
    co=p.ident(company);pid=p.ident(project);pe=p.ident(period)
    pr=a._valid(b._one(c,'core.project',co,pid))
    start,end=map(p.day,(comparison['start_date'],comparison['end_date']))
    args=dict(co=co,pid=pid,pe=pe,end=end.isoformat(),start=start.isoformat())
    evidence=[pr,comparison['sha256']];issues=[];excluded=Counter()
    costs=[x for x in comparison['rows'] if x['project_id']==pid and x['account_code'].startswith('6')]
    unassigned=[x for x in comparison['rows'] if x['project_id'] is None and x['account_code'].startswith('6')]
    matched=[x for x in costs if x['state']=='comparable']
    budget=_sum(x['budget'] for x in costs if x['budget'] is not None)
    actual=_sum(x['actual'] for x in costs if x['actual'] is not None)
    def amounts(row,keys):return {k:b._fmt(p.money(row[k])) if row[k] is not None else None for k in keys}
    contracts={};refs=set();parties={}
    for row in r._rows(c,'SELECT * FROM operations.contract WHERE company_id=:co AND project_id=:pid ORDER BY id',args):
        if row['deleted_at'] is not None or row['validation_status']!='validated':excluded['contract_not_validated']+=1;continue
        a._valid(row);cid=p.ident(row['id']);ref=p.string(row['reference'],240);when=p.day(row['start_date'])
        if row['end_date'] is not None and p.day(row['end_date'])<when:p.fail('Dates marche incoherentes')
        if when>end:excluded['contract_after_period']+=1;continue
        if row['contract_type'] not in ('purchase','sale','other'):p.fail('Type contrat inconnu')
        if row['contract_type']!='purchase':excluded['contract_not_purchase']+=1;continue
        if row['currency_code']!='MAD':p.fail('Marche hors MAD')
        if ref in refs or cid in contracts:p.fail('Marche duplique')
        refs.add(ref);party=p.ident(row['party_id'])
        if party not in parties:parties[party]=a._scope(c,co,party,'purchase')
        evidence.append(['contract',row]);contracts[cid]={'contract_id':cid,'reference':ref,'party_id':party,'start_date':when.isoformat(),'end_date':row['end_date'],'amount_recorded':b._fmt(p.money(row['amount'])) if row['amount'] is not None else None,'amount_basis':'unspecified_ht_ttc','invoice_rows':[],'progress_rows':[]}
        if row['amount'] is None:issues.append({'kind':'missing_contract_amount','id':cid})
    # Include rows referring to a selected contract even if the project field is
    # inconsistent. Never silently assign a cross-project invoice or progress.
    invoices=r._rows(c,'''SELECT i.* FROM operations.invoice i WHERE i.company_id=:co AND (i.contract_id IN (SELECT id FROM operations.contract WHERE company_id=:co AND project_id=:pid AND contract_type='purchase') OR (i.direction='purchase' AND (i.project_id=:pid OR i.id IN (SELECT invoice_id FROM operations.invoice_line WHERE company_id=:co AND project_id=:pid AND deleted_at IS NULL)))) ORDER BY i.id''',args)
    standalone=[]
    for row in invoices:
        if row['deleted_at'] is not None or row['validation_status']!='validated':excluded['invoice_not_validated']+=1;continue
        when=p.day(row['invoice_date'])
        if when>end:excluded['invoice_after_period']+=1;continue
        cid=row['contract_id'];iid=p.ident(row['id']);party=p.ident(row['party_id'])
        if row['direction']!='purchase':p.fail('Facture de vente rattachee au marche achat')
        if cid is not None and cid not in contracts:p.fail('Facture liee a un marche non eligible')
        if row['project_id'] not in (None,pid):p.fail('Projet facture divergent du marche')
        if cid is not None and (party!=contracts[cid]['party_id'] or when<p.day(contracts[cid]['start_date'])):p.fail('Tiers ou date facture divergent du marche')
        a._mad(row);a._valid(row)
        ip=b._one(c,'core.period',co,row['period_id'])
        if ip['period_type']!='month' or not p.day(ip['start_date'])<=when<=p.day(ip['end_date']) or ((row['period_id']==pe)!=(start<=when<=end)):p.fail('Date/periode facture divergente')
        iy=b._one(c,'core.fiscal_year',co,ip['fiscal_year_id'])
        if not p.day(iy['start_date'])<=p.day(ip['start_date'])<=p.day(ip['end_date'])<=p.day(iy['end_date']):p.fail('Exercice facture divergent')
        if party not in parties:parties[party]=a._scope(c,co,party,'purchase')
        inv,credits,pays,allocs,_,_=parties[party]
        if row['invoice_kind'] not in ('invoice','credit_note'):p.fail('Nature facture non prise en charge')
        is_credit=row['invoice_kind']=='credit_note';scope=(credits if is_credit else inv).get(iid)
        if scope is None:p.fail('Facture non eligible au rapprochement')
        if is_credit:
            orig=b._one(c,'operations.invoice',co,row['original_invoice_id'])
            if orig['contract_id']!=cid or orig['project_id']!=row['project_id']:p.fail('Avoir et origine de perimetres differents')
        lines=a._rows(c,'operations.invoice_line','company_id=:co AND invoice_id=:id AND deleted_at IS NULL',dict(co=co,id=iid))
        # Whole-invoice payment allocation cannot be split across projects.
        for l in lines:
            if l['project_id'] not in (None,pid) or (l['project_id'] is None and row['project_id']!=pid):p.fail('Ventilation multi-projets ou absente: affectation manuelle requise')
        ht=sum((p.money(l['net_amount']) for l in lines),p.ZERO);tax=sum((p.money(l['tax_amount']) for l in lines),p.ZERO);gross=scope['total']
        if ht+tax!=gross:p.fail('Totaux facture divergents')
        payment=credit=reserved=p.ZERO;allocation_ids=[];related=[]
        if not is_credit:
            for (kind,aid),al in sorted(allocs.items()):
                if al['invoice_id']!=iid or p.day(al['allocated_on'])>end:continue
                amount=p.money(al['invoice_amount'] if kind=='payment' else al['amount'])
                if kind=='payment':source=pays[al['payment_id']]
                else:
                    source=credits[al['credit_note_id']]
                    origin=source['row']
                    # Scope of the associated credit must match the invoice.
                    src=b._one(c,'operations.invoice',co,origin['id'])
                    if src['contract_id']!=cid or src['project_id']!=row['project_id']:p.fail('Avoir affecte hors perimetre')
                related.append([kind,al,source['evidence']]);allocation_ids.append([kind,aid,al['validation_status']])
                if al['validation_status']!='validated':reserved+=amount
                elif kind=='payment':payment+=amount
                else:credit+=amount
        sign=-1 if is_credit else 1
        item=dict(invoice_id=iid,kind=row['invoice_kind'],invoice_date=when.isoformat(),in_selected_month=start<=when<=end,net_ht=b._fmt(sign*ht),tax=b._fmt(sign*tax),gross_ttc=b._fmt(sign*gross),payment_allocated_ttc=b._fmt(payment) if not is_credit else None,credit_allocated_ttc=b._fmt(credit) if not is_credit else None,reserved_ttc=b._fmt(reserved) if not is_credit else None,open_ttc=b._fmt(gross-payment-credit) if not is_credit else None,allocation_ids=allocation_ids,line_ids=[l['id'] for l in lines])
        evidence.append(['invoice',row,ip,iy,scope['evidence'],related]);(contracts[cid]['invoice_rows'] if cid is not None else standalone).append(item)
    progress=[]
    for row in r._rows(c,'''SELECT s.* FROM sector.project_progress s WHERE s.company_id=:co AND (s.project_id=:pid OR s.contract_id IN (SELECT id FROM operations.contract WHERE company_id=:co AND project_id=:pid)) AND (s.period_id=:pe OR s.measured_on BETWEEN :start AND :end) ORDER BY s.measured_on,s.id''',args):
        if row['deleted_at'] is not None or row['validation_status']!='validated':excluded['progress_not_validated']+=1;continue
        a._valid(row);sid=p.ident(row['id']);cid=row['contract_id'];when=p.day(row['measured_on'])
        if row['project_id']!=pid or row['period_id']!=pe or not start<=when<=end:p.fail('Projet, periode ou date decompte divergent')
        if cid is not None and (cid not in contracts or when<p.day(contracts[cid]['start_date'])):p.fail('Decompte sans marche eligible')
        physical=None if row['physical_progress'] is None else p.dec(row['physical_progress'])
        if physical is not None and physical>1:p.fail('Avancement physique superieur a 100%')
        vals=amounts(row,('certified_amount','retention_amount','subcontract_cost','remaining_cost_estimate'))
        # Amount semantics are not modeled: do NOT sum, subtract retention, or
        # infer invoice/contract matching from a progress snapshot.
        item=dict(progress_id=sid,contract_id=cid,label=p.string(row['label'],240),measured_on=when.isoformat(),physical_fraction=str(physical) if physical is not None else None,**vals,source_document_id=row['source_document_id'],amount_basis='unknown_periodic_or_cumulative')
        evidence.append(['progress',row]);progress.append(item)
        if cid is not None:contracts[cid]['progress_rows'].append(item)
        else:issues.append({'kind':'progress_without_contract','id':sid})
    all_inv=standalone+[i for ct in contracts.values() for i in ct['invoice_rows']]
    for ct in contracts.values():
        ct['net_invoiced_ht_to_period_end']=_sum(i['net_ht'] for i in ct['invoice_rows'])
        ct['payment_allocated_ttc_to_period_end']=_sum(i['payment_allocated_ttc'] for i in ct['invoice_rows'] if i['payment_allocated_ttc'] is not None)
    if standalone:issues.append({'kind':'invoices_without_contract','ids':[x['invoice_id'] for x in standalone]})
    if unassigned:issues.append({'kind':'company_costs_without_project','count':len(unassigned)})
    result=dict(schema='diavifin.v5.rc03.project-cost.v1',company_id=co,project_id=pid,scenario_id=scenario,period_id=pe,period_start=start.isoformat(),period_end=end.isoformat(),currency='MAD',plan_type=plan_type,
        cost_ledger=dict(scope='CGNC class 6 only, net debit minus credit, selected month',budget_recorded=budget,actual_recorded=actual,matched_delta=_sum(x['delta'] for x in matched),matched_count=len(matched),budget_only_count=sum(x['state']=='budget_only' for x in costs),actual_only_count=sum(x['state']=='actual_only' for x in costs),rows=costs,company_unassigned_actual=_sum(x['actual'] for x in unassigned if x['actual'] is not None)),
        contracts=list(contracts.values()),progress_records=progress,invoices_without_contract=standalone,net_invoiced_ht_month=_sum(x['net_ht'] for x in all_inv if x['in_selected_month']),net_invoiced_ht_to_period_end=_sum(x['net_ht'] for x in all_inv),payment_allocated_ttc_to_period_end=_sum(x['payment_allocated_ttc'] for x in all_inv if x['payment_allocated_ttc'] is not None),open_invoice_ttc_to_period_end=_sum(x['open_ttc'] for x in all_inv if x['open_ttc'] is not None),issues=issues,excluded=dict(excluded),
        snapshot_scope='current validated rows filtered by source dates, not historical status at cutoff',contract_amount_basis_confirmed=False,certified_amount_aggregation_authorized=False,full_cost_price_calculated=False,actual_completeness_confirmed=False,production_authorized=False,postgresql_runtime_verified=False,source_sha256=p.digest(evidence))
    result['sha256']=p.digest(result);return result
