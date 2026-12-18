"""Reconcile complete monthly lines at their accounting grain, never by total alone."""
from decimal import Decimal
import re

from .recipe_contract import RecipeFailure


def _check(condition):
    if not condition:
        raise RecipeFailure(409)


def reconcile(company, scenario, year, expected, rows):
    """Use actual SQL values for display. Only expose the compared accounting fields."""
    _check(0 < len(rows) == len(expected) <= 2000)
    first = rows[0]
    _check(company.get('accounting_standard') == 'CGNC' and company.get('currency_code') == 'MAD'
           and company.get('active', True) is True and company.get('code') == first['company_code'])
    _check((first['scenario_code'], first['revision'], first['scenario_type'],
            first['start_date'].isoformat(), first['end_date'].isoformat()) ==
           (scenario['code'], int(scenario['revision']), scenario['scenario_type'],
            scenario['start_date'], scenario['end_date']))
    _check(first['sql_status'] in ('draft','submitted','validated'))
    seen = set()
    lines = []
    remaining = dict(expected)
    for r in rows:
        _check(r['consistent'] is True and r['line_id'] not in seen and
               all(r[k] == first[k] for k in ('company_id','scenario_id','sql_status','row_version')))
        seen.add(r['line_id'])
        _check((r['year_start'].isoformat(), r['year_end'].isoformat()) ==
               (year['start_date'], year['end_date']))
        _check(re.fullmatch(r'[67][0-9]{9}', r['account_code']))
        amount = r['amount']
        _check(isinstance(amount, Decimal) and amount.is_finite()
               and amount == amount.quantize(Decimal('0.01')))
        key = (r['month_start'].isoformat(), r['month_end'].isoformat(), r['plan_type'],
               r['account_code'], r['project_code'], r['center_code'])
        _check(key in remaining and remaining.pop(key) == amount)
        lines.append(dict(month=key[0][:7], plan_type=key[2], account_code=key[3],
                          project_code=key[4], cost_center_code=key[5], amount=format(amount, '.2f')))
    _check(not remaining)
    return dict(currency='MAD', sql_status=first['sql_status'], sql_version=first['row_version'],
                lines=lines, source='postgresql', read_only=True, recipe_only=True,
                coverage_certified=False, approvals_transferred=False, production_authorized=False)
