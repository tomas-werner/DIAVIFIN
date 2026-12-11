"""Read-only documentary market evidence for the budget design report.

Reuse the commercial-cycle validator, never infer a ledger posting, contract
HT, a cumulative progress basis, or the cost remaining to recognize.
"""
from collections import Counter, defaultdict
from datetime import date
from decimal import Decimal
from . import business_cycle as bc

CONTRACT='operations.contract'
PROGRESS='sector.project_progress'
MAX_LINKS=2000

def _sum(values):
    return bc.fmt(sum(values,Decimal(0))) if values else None

def _amount(v):
    x=bc.d(v)
    return bc.fmt(x) if x is not None and x>=0 else None

def evidence(records,cid,project_id,contracts,cutoff):
    """Only currently active, explicitly linked same-company records.
    Invoices must have a consistent project, supplier, basis and currency.
    Amounts are sums of eligible visible pieces, never an exhaustive balance.
    """
    ids={ct['id'] for ct in contracts}
    if not ids:return {}
    scoped={rid:(form,r) for rid,(form,r) in records.items()
            if r.get('company')==cid and not r.get('deleted')}
    cycle,_,_=bc.analyze(scoped,cutoff)
    invoice_data={x['id']:x for x in cycle['invoices']}
    active_contracts={rid:r for rid,(f,r) in scoped.items() if f==CONTRACT and rid in ids}
    groups=defaultdict(list);progress=defaultdict(list);allocations=defaultdict(list)
    lines=defaultdict(list)
    for rid,(form,r) in scoped.items():
        v=r['values']
        if form==bc.LINE:lines[v.get('invoice_id')].append(r)
        if form==bc.INV and v.get('contract_id') in ids:groups[v['contract_id']].append(r)
        if form==PROGRESS and v.get('contract_id') in ids:progress[v['contract_id']].append(r)
    for a in cycle['allocations']:allocations[a['invoice_id']].append(a)
    if sum(map(len,groups.values()))+sum(map(len,progress.values()))>MAX_LINKS:
        bc.fail('Trop de pièces liées : réduire le périmètre.',413)
    out={}
    for ct in contracts:
        contract_id=ct['id'];cv=active_contracts[contract_id]['values']
        notes=Counter();invoices=[];certs=[];included=set()
        supplier=scoped.get(cv.get('party_id'))
        supplier_valid=bool(supplier and supplier[0]==bc.PARTY and bc.truth(supplier[1]['values'].get('is_supplier')))
        start=bc.iso(cv.get('start_date'))
        for r in sorted(groups[contract_id],key=lambda r:r['id']):
            v=r['values'];rid=r['id'];dt=bc.iso(v.get('invoice_date'))
            if dt and dt>cutoff:notes['invoice_after_cutoff']+=1;continue
            item=invoice_data.get(rid)
            flags=[]
            if not item or not item['eligible']:flags.append('commercial_validation')
            if not supplier_valid or v.get('party_id')!=cv.get('party_id') or v.get('direction')!='purchase':
                flags.append('supplier_or_direction')
            # Require explicitly assigned project on header or every line;
            # never infer a project from a contract where the actual lines disagree.
            hp=v.get('project_id')
            children=lines[rid]
            if hp not in (None,'',project_id) or not children or any(
                x['values'].get('project_id') not in (None,'',project_id) or
                (not x['values'].get('project_id') and hp!=project_id) for x in children):
                flags.append('project_assignment')
            if cv.get('currency_code')!='MAD' or v.get('currency_code')!='MAD' or bc.d(v.get('fx_rate_to_base'))!=1:
                flags.append('currency_basis')
            if not start or not dt or dt<start:flags.append('date_scope')
            kind=v.get('invoice_kind') or 'invoice'
            if kind=='credit_note':
                orig=scoped.get(v.get('original_invoice_id'))
                if not orig or orig[0]!=bc.INV or orig[1]['values'].get('contract_id')!=contract_id:
                    flags.append('credit_origin')
            eligible=not flags
            if eligible:included.add(rid)
            notes.update(flags)
            invoices.append(dict(id=rid,number=v.get('invoice_number'),date=v.get('invoice_date'),
                                 kind=kind,status=r.get('status'),eligible=eligible,issues=flags,
                                 net_ht=item['net'] if item and eligible else None,
                                 tax=item['tax'] if item and eligible else None,
                                 gross_ttc=item['gross'] if item and eligible else None,
                                 payment_allocated_ttc=None,credit_allocated_ttc=None,open_ttc=None))
        # A credit must also have an eligible origin in this exact contract.
        for item in invoices:
            if item['eligible'] and item['kind']=='credit_note' and scoped[item['id']][1]['values'].get('original_invoice_id') not in included:
                item['eligible']=False;included.discard(item['id'])
                item['issues'].append('credit_origin_ineligible');notes['credit_origin_ineligible']+=1
                for field in ('net_ht','tax','gross_ttc'):item[field]=None
        # Count only approved, valid, effective allocations and separate cash
        # from credit-note offsets. If credit comes from outside this contract,
        # keep settlement unknown instead of reporting a false open amount.
        for item in invoices:
            if not item['eligible'] or item['kind']!='invoice':continue
            paid=Decimal(0);credits=Decimal(0);bad=False
            for alloc in allocations[item['id']]:
                dt=bc.iso(alloc['date'])
                if alloc['status']!='approved' or (dt and dt>cutoff):continue
                if not dt or not alloc['valid'] or alloc['amount'] is None:
                    bad=True;break
                if alloc['type']=='payment':paid+=Decimal(alloc['amount'])
                elif alloc['type']=='credit' and alloc['source_id'] in included:credits+=Decimal(alloc['amount'])
                else:bad=True;break
            gross=Decimal(item['gross_ttc'])
            if bad or paid+credits>gross:
                item['issues'].append('settlement_scope');notes['settlement_scope']+=1;continue
            item.update(payment_allocated_ttc=bc.fmt(paid),credit_allocated_ttc=bc.fmt(credits),
                        open_ttc=bc.fmt(gross-paid-credits))
        for r in sorted(progress[contract_id],key=lambda r:r['id']):
            v=r['values'];dt=bc.iso(v.get('measured_on'))
            if dt and dt>cutoff:notes['progress_after_cutoff']+=1;continue
            flags=[]
            if v.get('project_id')!=project_id:flags.append('progress_project')
            if not dt or not start or dt<start:flags.append('progress_date')
            period=scoped.get(v.get('period_id'))
            pv=period[1]['values'] if period and period[0]=='core.period' else {}
            ps,pe=bc.iso(pv.get('start_date')),bc.iso(pv.get('end_date'))
            if not dt or not ps or not pe or not ps<=dt<=pe or period[1].get('year')!=r.get('year'):
                flags.append('progress_period')
            if not bc.approved(r):flags.append('progress_not_approved')
            raw=_amount(v.get('certified_amount'))
            if raw is None:flags.append('progress_amount_unknown')
            notes.update(flags)
            certs.append(dict(id=r['id'],label=v.get('label'),measured_on=v.get('measured_on'),
                              status=r.get('status'),recorded_amount=raw,amount_basis='unknown_period_or_cumulative',
                              source_document_id=v.get('source_document_id'),issues=flags))
        eligible=[i for i in invoices if i['eligible']]
        ordinary=[i for i in eligible if i['kind']=='invoice']
        credit=[i for i in eligible if i['kind']=='credit_note']
        def values(rows,key):return [Decimal(i[key]) for i in rows if i[key] is not None]
        def settled(key):
            return _sum(values(ordinary,key)) if all(i[key] is not None for i in ordinary) else None
        out[contract_id]=dict(invoice_count=len(invoices),eligible_invoice_count=len(ordinary),
            eligible_credit_count=len(credit),invoices=invoices,progress=certs,issues=dict(notes),
            invoiced_ht=_sum(values(ordinary,'net_ht')),credit_ht=_sum(values(credit,'net_ht')),
            net_invoiced_ht=_sum(values(ordinary,'net_ht')+[-x for x in values(credit,'net_ht')]),
            invoiced_ttc=_sum(values(ordinary,'gross_ttc')),credit_ttc=_sum(values(credit,'gross_ttc')),
            payment_allocated_ttc=settled('payment_allocated_ttc'),
            credit_allocated_ttc=settled('credit_allocated_ttc'),open_invoice_ttc=settled('open_ttc'),
            certified_cumulative_ht=None,remaining_contract_ht=None,
            completeness_verified=False,amounts_not_additive=True)
    return out
