"""RC04.2: read-only authenticated cockpit; reuse the pilot commercial engines."""
import json
from collections import Counter, defaultdict
from decimal import Decimal
from fastapi import APIRouter, Depends, HTTPException, Query, Response
from . import collaboration as c, business_cycle as cycle, matching

router = APIRouter(prefix='/api/collab', tags=['commercial-center'])
WINDOWS = (
    ('customers', 'Factures, clients et fournisseurs', 'business-cycle', 'sale'),
    ('suppliers', 'Dettes fournisseurs et échéances', 'business-cycle', 'purchase'),
    ('credits', 'Avoirs et soldes disponibles', 'business-cycle', 'credit'),
    ('payments', 'Règlements et montants non affectés', 'business-cycle', 'payments'),
    ('allocations', 'Affectations et lettrage', 'business-cycle', 'allocations'),
    ('issues', 'Anomalies commerciales', 'business-cycle', 'issues'),
    ('matching', 'Propositions de rapprochement bancaire et chèques', 'matching', None),
    ('imports', 'Centre des importations', 'import-center', None),
    ('property', 'Immobilier et avances', 'real-estate', None),
    ('accounting', 'Poste de travail comptable', 'accounting-center', None),
)


def grouped(rows, keys, fields):
    """Only eligible records contribute. Empty groups have unknown totals, not zero."""
    groups = defaultdict(list)
    for row in rows:
        groups[tuple(row.get(k) or 'unknown' for k in keys)].append(row)
    result = []
    for key, members in sorted(groups.items()):
        eligible = [r for r in members if r['eligible']]
        amounts = {f: cycle.fmt(sum((Decimal(r[f]) for r in eligible), Decimal(0))) if eligible and all(r[f] is not None for r in eligible) else None for f in fields}
        result.append(dict(zip(keys, key)) | {'included':len(eligible), 'excluded':len(members)-len(eligible)} | amounts)
    return result


def summarize(report):
    return {
        'invoices': report['summary'],
        'payments': grouped(report['payments'], ('direction','currency'), ('amount','allocated','unallocated','reserved')),
        'credits': grouped((x for x in report['invoices'] if x['kind']=='credit_note'), ('direction','currency'), ('gross','settled','open','reserved')),
        'payment_states': dict(Counter(x['state'] or 'unknown' for x in report['payments'])),
        # counts are documentary; non-approved or invalid pieces remain excluded from totals.
        'invoice_count': sum(x['kind']=='invoice' for x in report['invoices']),
        'credit_count': sum(x['kind']=='credit_note' for x in report['invoices']),
        'payment_count': len(report['payments']),
        'issue_count': len(report['issues']),
        'issue_codes': dict(Counter(x['code'] for x in report['issues'])),
        'eligible_payments_with_bank_link':sum(x['eligible'] and bool(x['bank_link']) for x in report['payments']),
    }


@router.get('/workspaces/{wid}/commercial-center')
def center(wid: str, response: Response, as_of: str = Query(min_length=10,max_length=10), user=Depends(c.require_user)):
    dt = cycle.iso(as_of)
    if not dt:
        raise HTTPException(422,'Date de coupure invalide.')
    with c.engine().begin() as conn:
        space, role = c.indexed_read(conn,wid,user)
        rec = c.record_map(json.loads(space['state']))
        report,_,_ = cycle.analyze(rec,dt)
        result = summarize(report)
        # Matching is a proposal service, not proof of bank reconciliation.
        try:
            m = matching.analyze(rec,space['company_id'],dt,include_partial=False)
            match = {'status':'available','counts':m['counts'],'ambiguous':m['ambiguous']}
        except HTTPException as exc:
            if exc.status_code != 413:
                raise
            match = {'status':'volume_limit','counts':None,'ambiguous':None}
        response.headers['Cache-Control']='no-store'
        return {'scope':'authenticated_pilot_commercial_snapshot','label':space['label'],'role':role,
                'revision':space['revision'],'as_of':str(dt), **result,'matching':match,
                'windows':[{'key':k,'label':label,'path':path,'tab':tab} for k,label,path,tab in WINDOWS],
                'normalized_v5_connected':False,'bank_reconciliation_certified':False,
                'physical_postgresql_verified':False,'production_authorized':False}
