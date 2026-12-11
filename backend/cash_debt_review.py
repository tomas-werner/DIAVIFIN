"""Read-only documentary net debt schedules at a specified cutoff.

Deduct only eligible, cleared, approved payments with approved component
allocations. Never infer the effective version of a schedule, the current
loan principal balance, or interest accrual. No automatic cash flows.
"""
from collections import Counter, defaultdict
from decimal import Decimal
from . import business_cycle as bc, accounting_ledger as l, statement_builder as sb

FIN='treasury.financing'
SCHEDULE='treasury.debt_schedule'
PAYMENT='treasury.debt_payment'
PARTS=('principal','interest','fees')
ZERO=Decimal(0)
LIMIT=2000


def components(v,suffix):
    vals={k:bc.d(v.get(k+'_'+suffix)) for k in PARTS}
    return vals if all(x is not None and x>=ZERO for x in vals.values()) else None


def review(records,cid,cutoff):
    def live(form):
        return [r for code,r in records.values() if code==form and l.active(r) and r.get('company')==cid]
    financing={r['id']:r for r in live(FIN)}
    schedules={r['id']:r for r in live(SCHEDULE)}
    allocations=live(PAYMENT)
    if max(len(financing),len(schedules),len(allocations))>LIMIT:
        l.fail('Trop de financements, echeances ou affectations pour ce diagnostic.',413)
    # Use the same documentary payment eligibility rules as the commercial cycle,
    # including party, account, currency, dates and bank transaction capacity.
    report,_,_=bc.analyze(records)
    payments={r['id']:r for r in report['payments']}
    raw_payments={r['id']:r for r in live('treasury.payment')}
    commercial={l.val(r,'payment_id') for r in live('operations.payment_allocation')
                if isinstance(l.val(r,'payment_id'),str)}
    issues=defaultdict(set);versions=defaultdict(set);dates=defaultdict(list)
    amounts={};meta={};global_issues=Counter()
    for sid,r in schedules.items():
        v=r['values'];fid=l.sid(v.get('financing_id'));parent=financing.get(fid)
        version=bc.integer(v.get('schedule_version'));due=bc.iso(v.get('due_date'))
        vals=components(v,'due');amounts[sid]=vals
        meta[sid]=(fid,version,due)
        if r['status']!='approved':issues[sid].add('schedule_not_approved')
        if not parent or parent['status']!='approved' or l.val(parent,'currency_code')!='MAD':
            issues[sid].add('financing_not_eligible')
        if not version or due is None or vals is None:issues[sid].add('invalid_schedule_values')
        if parent and due is not None:
            start=bc.iso(l.val(parent,'start_date'));end=bc.iso(l.val(parent,'maturity_date'))
            if (start and due<start) or (end and due>end):issues[sid].add('schedule_date_outside_financing')
        if version and r['status']=='approved':
            versions[fid].add(version)
            if due:dates[(fid,version,due)].append(sid)
    for ids in dates.values():
        if len(ids)>1:
            for sid in ids:issues[sid].add('duplicate_schedule_date')
    for sid,(fid,_,__) in meta.items():
        if len(versions[fid])>1:issues[sid].add('multiple_approved_schedule_versions')

    by_schedule=defaultdict(list);by_payment=defaultdict(list);pairs=defaultdict(list)
    for r in sorted(allocations,key=lambda x:x['id']):
        v=r['values'];sid=l.sid(v.get('schedule_id'));pid=l.sid(v.get('payment_id'))
        vals=components(v,'paid');pay=payments.get(pid);raw=raw_payments.get(pid)
        if sid not in schedules:
            global_issues['orphan_debt_allocation']+=1
        item=dict(id=r['id'],schedule_id=sid,payment_id=pid,amounts=vals,status=r['status'],
                  cleared_on=pay['cleared_on'] if pay else None,issues=set(),effective=False)
        if not vals or sum(vals.values(),ZERO)<=ZERO:
            item['issues'].add('invalid_debt_allocation_amount')
        if sid not in schedules or not pay or not raw or pay['direction']!='outgoing' or pay['currency']!='MAD' or raw.get('year')!=r.get('year'):
            item['issues'].add('incompatible_debt_payment')
        if pid in commercial:item['issues'].add('payment_has_commercial_allocation')
        if pay and pay['state'] not in ('pending','cleared','cancelled','rejected'):
            item['issues'].add('invalid_payment_state')
        if pay and pay['state']=='cleared' and not pay['eligible']:
            item['issues'].add('cleared_payment_not_eligible')
        if pay and pay['state']=='cleared' and pay['eligible'] and item['cleared_on'] and bc.iso(item['cleared_on'])<=cutoff and r['status']!='approved':
            item['issues'].add('cleared_allocation_not_approved')
        item['effective']=bool(pay and pay['eligible'] and item['cleared_on'] and bc.iso(item['cleared_on'])<=cutoff and r['status']=='approved')
        by_schedule[sid].append(item);by_payment[pid].append(item);pairs[(sid,pid)].append(item)
    for group in pairs.values():
        if len(group)>1:
            for item in group:item['issues'].add('duplicate_debt_payment_link')
    # All active component allocations reserve capacity, even if future or
    # not approved, so inconsistent documentary links cannot be selected.
    for pid,group in by_payment.items():
        pay=payments.get(pid);cap=bc.d(pay['amount']) if pay else None
        total=sum((sum(x['amounts'].values(),ZERO) for x in group if x['amounts'] is not None),ZERO)
        if cap is None or total>cap or any(x['issues'] for x in group):
            for x in group:x['issues'].add('payment_capacity_or_link_unresolved')
    for sid,group in by_schedule.items():
        gross=amounts.get(sid)
        if gross is None or any(sum((x['amounts'][k] for x in group if x['amounts'] is not None),ZERO)>gross[k] for k in PARTS):
            for x in group:x['issues'].add('schedule_component_overallocated')
        for x in group:issues[sid].update(x['issues'])
    # Propagate unresolved shared payments across all linked schedules.
    changed=True
    while changed:
        changed=False
        for group in by_payment.values():
            if any(issues[x['schedule_id']] for x in group):
                for x in group:
                    sid=x['schedule_id']
                    if 'shared_payment_unresolved' not in issues[sid]:
                        issues[sid].add('shared_payment_unresolved');changed=True
    rows=[];payment_rows=[]
    for sid,r in sorted(schedules.items(),key=lambda x:x[0]):
        fid,version,due=meta[sid];gross=amounts[sid];parent=financing.get(fid);group=by_schedule[sid]
        eligible=not issues[sid]
        paid={k:sum((x['amounts'][k] for x in group if x['effective'] and not x['issues']),ZERO) for k in PARTS} if eligible else None
        remaining={k:gross[k]-paid[k] for k in PARTS} if paid is not None and gross is not None else None
        out=dict(schedule_id=sid,financing_id=fid or None,reference=l.val(parent,'reference') if parent else None,
            lender=l.val(parent,'lender') if parent else None,schedule_version=version,due_date=due.isoformat() if due else None,
            status=r['status'],overdue=due<cutoff if due is not None else None,net_documentary_usable=eligible,
            allocation_count=len(group),not_deducted_count=sum(not x['effective'] for x in group),
            issues=sorted(issues[sid]))
        for suffix,vals in (('due',gross),('paid',paid),('remaining',remaining)):
            out.update({k+'_'+suffix:sb.fmt(vals[k]) if vals is not None else None for k in PARTS})
            out['total_'+suffix]=sb.fmt(sum(vals.values(),ZERO)) if vals is not None else None
        rows.append(out)
        for x in group:
            vals=x['amounts']
            payment_rows.append(dict(allocation_id=x['id'],schedule_id=sid,payment_id=x['payment_id'],
                status=x['status'],cleared_on=x['cleared_on'],deducted=eligible and x['effective'],
                **{k+'_paid':sb.fmt(vals[k]) if vals is not None else None for k in PARTS},
                issues=sorted(x['issues']|issues[sid])))
    return dict(cutoff=cutoff.isoformat(),currency='MAD',schedules=rows,payments=payment_rows,
        issues=dict(global_issues),net_schedule_count=sum(r['net_documentary_usable'] for r in rows),
        debt_balance_certified=False,cash_flows_generated=False,production_authorized=False,
        note='Reste documentaire des echeances par composante, apres seuls reglements effectifs et affectations approuves. Les versions multiples ne sont pas additionnees. Ce reste ne constitue pas un capital restant du certifie ni un rapprochement bancaire.')
