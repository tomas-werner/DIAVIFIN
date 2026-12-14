"""V5.1: documentary purchasing, inventory and financing cockpit.
No stock valuation, certified debt, cash posting or normalized runtime.
"""
import json
from fastapi import APIRouter, Depends, Response
from . import collaboration as c, grid_query as g, register_cockpit as cockpit

router=APIRouter(prefix='/api/collab', tags=['operations-center'])
GROUPS = (
    ('Achats et livraisons', ('operations.item', 'operations.order_header', 'operations.order_line', 'operations.delivery',)),
    ('Stocks et logistique', ('operations.warehouse', 'operations.stock_movement', 'operations.stock_count',)),
    ('Banques et caisses', ('treasury.bank_account', 'treasury.bank_statement', 'treasury.cash_account',)),
    ('Financements et échéanciers', ('treasury.financing', 'treasury.debt_schedule', 'treasury.debt_payment', 'treasury.guarantee', 'treasury.covenant',)),
)
# Required references only; no inferred optional relationships or fuzzy matching.
REFERENCES = {
    'operations.order_header': {'party_id':'operations.party'},
    'operations.order_line': {'order_id':'operations.order_header', 'item_id':'operations.item'},
    'operations.delivery': {'order_line_id':'operations.order_line'},
    'operations.stock_movement': {'item_id':'operations.item', 'warehouse_id':'operations.warehouse', 'period_id':'core.period'},
    'operations.stock_count': {'item_id':'operations.item', 'warehouse_id':'operations.warehouse', 'period_id':'core.period'},
    'treasury.bank_statement': {'bank_account_id':'treasury.bank_account'},
    'treasury.debt_schedule': {'financing_id':'treasury.financing'},
    'treasury.debt_payment': {'schedule_id':'treasury.debt_schedule', 'payment_id':'treasury.payment'},
    'treasury.covenant': {'financing_id':'treasury.financing'},
}


def relation_checks(state, company_id):
    rows = state['rows']
    # Preserve ambiguity instead of allowing a later duplicate to overwrite a target.
    targets = {}
    for code, members in rows.items():
        for row in members:
            rid = row.get('id')
            if isinstance(rid,str) and rid:
                targets[rid] = None if rid in targets else (code,row)
    results = {}
    for code, links in REFERENCES.items():
        result = dict(checked_links=0,missing_links=0,unresolved_links=0,rows_with_issues=0)
        for row in rows.get(code, ()):
            if not company_id or row.get('company') != company_id or row.get('deleted'):
                continue
            issue = False
            for field, expected in links.items():
                result['checked_links'] += 1
                value = row.get('values',{}).get(field)
                if value is None or value == '':
                    result['missing_links'] += 1
                    issue = True
                    continue
                target = targets.get(value) if isinstance(value,str) else None
                if (not target or target[0] != expected or target[1].get('company') != company_id
                        or target[1].get('deleted')):
                    result['unresolved_links'] += 1
                    issue = True
            if issue:
                result['rows_with_issues'] += 1
        results[code] = result
    return results


def inventory(state, company_id, catalogue):
    groups = cockpit.inventory(state, company_id, catalogue, GROUPS)
    checks = relation_checks(state, company_id)
    for group in groups:
        for register in group['registers']:
            if register['form'] in checks:
                register['relations'] = checks[register['form']]
    return groups


@router.get('/workspaces/{wid}/operations-center')
def center(wid: str, response: Response, user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        space, role = c.indexed_read(conn, wid, user)
        state=json.loads(space['state']);company_id=space['company_id']
        response.headers['Cache-Control']='no-store'
        return {'scope':'authenticated_pilot_operations_register','label':space['label'],'role':role,
                'revision':space['revision'],'years':cockpit.years(state,company_id),
                'groups':inventory(state,company_id,g.catalog()),'all_years':True,
                'normalized_v5_connected':False,'production_authorized':False,
                'inventory_valuation_certified':False,'debt_balance_certified':False,
                'bank_reconciliation_certified':False}
