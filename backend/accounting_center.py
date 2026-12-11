"""RC04.1: authenticated, read-only accounting cockpit for the pilot ledger.
All accounting calculations and write transitions remain in existing services.
"""
import json
from collections import Counter
from decimal import Decimal
from fastapi import APIRouter, Depends, Query, Response
from . import collaboration as c, accounting_ledger as ledger

router = APIRouter(prefix='/api/collab', tags=['accounting-center'])
WINDOWS = (
    ('entry','Saisie et contreparties','accounting-ledger','entry'),
    ('journal','Journal et workflow','accounting-ledger','journal'),
    ('ledger','Grand livre','accounting-ledger','ledger'),
    ('balance','Balance générale','accounting-ledger','balance'),
    ('auxiliary','Grand livre et balance auxiliaires','auxiliary-ledger',None),
    ('analytic','Comptabilité analytique','accounting-ledger','analytic'),
    ('reference','Référentiels comptables','accounting-reference',None),
    ('proposal','Propositions comptables','accounting-proposals',None),
    ('review','Contrôles de cohérence','accounting-review',None),
    ('close_review','Revue de clôture','closing-review',None),
    ('close_ops','Opérations de clôture','closing-operations',None),
    ('annual','Clôture annuelle','annual-close',None),
    ('statements','États financiers','statement-builder',None),
)

@router.get('/workspaces/{wid}/accounting-center')
def center(wid: str, response: Response, year_id: str = Query('', max_length=128), user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        space, role = c.indexed_read(conn, wid, user)
        rec = c.record_map(json.loads(space['state']))
        cid = space['company_id']
        # report validates the managed ledger and computes balances from approved entries only.
        report = ledger.report(rec, cid, y=year_id, limit=0, view='journal', include_balance=True)
        selected = report['year_id']
        entries, _ = ledger.group(rec)
        counts = Counter()
        by_period = {}
        for e in entries.values():
            if e.get('company') != cid or e.get('year') != selected:
                continue
            counts[e['status']] += 1
            by_period.setdefault(e['values']['period_id'], Counter())[e['status']] += 1
        statuses = ('draft','submitted','reviewed','approved')
        periods = []
        for p in sorted(report['periods'], key=lambda p: (p['start_date'] or '', p['end_date'] or '', p['id'])):
            pc = by_period.get(p['id'], {})
            periods.append({k:p[k] for k in ('id','label','start_date','end_date','closed')} | {
                'counts':{s:pc.get(s,0) for s in statuses}})
        balance = report['balance_items']
        cols = ('opening_debit','opening_credit','movement_debit','movement_credit','closing_debit','closing_credit')
        sums = {k:sum((Decimal(r[k]) for r in balance), Decimal(0)) for k in cols}
        gaps = {k:format(sums[k+'_debit']-sums[k+'_credit'], 'f') for k in ('opening','movement','closing')}
        # An empty controlled ledger is not evidence of completeness or certification.
        has_posted = report['posted_count'] > 0
        response.headers['Cache-Control'] = 'no-store'
        return {'scope':'authenticated_pilot_controlled_ledger','label':space['label'],'role':role,
            'revision':space['revision'],'year_id':selected,
            'years':[{k:y[k] for k in ('id','label','start_date','end_date')} for y in report['years']],
            'periods':periods,'counts':{s:counts[s] for s in statuses},
            'legacy_excluded_count':report['legacy_count'],'opening_entry_count':report['opening_count'],
            'posted_totals':{'debit':report['total_debit'],'credit':report['total_credit']},
            'balance':{'account_count':len(balance),'totals':{k:format(v,'f') for k,v in sums.items()},
                'gaps':gaps,'status':('balanced_partial' if all(Decimal(v)==0 for v in gaps.values()) else 'unbalanced') if has_posted else 'no_approved_entries'},
            'windows':[{'key':k,'label':label,'path':path,'view':view} for k,label,path,view in WINDOWS],
            'ledger_completeness_confirmed':False,'normalized_v5_connected':False,
            'physical_postgresql_verified':False,'production_authorized':False}
