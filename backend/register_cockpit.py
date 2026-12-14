"""Shared documentary cockpit: counts and year navigation, no business valuation."""
from collections import Counter
from . import collaboration as c

STATUSES = ('draft','submitted','reviewed','approved','other')


def inventory(state, company_id, catalogue, groups):
    forms = {f['code']:f for f in catalogue['forms']}
    codes = {code for _,members in groups for code in members}
    counts = {code:Counter() for code in codes}
    for code in codes:
        for row in state['rows'].get(code, ()):
            if not company_id or row.get('company') != company_id or row.get('deleted'):
                continue
            status = row.get('status')
            counts[code][status if status in STATUSES[:-1] else 'other'] += 1
    return [{'label':label,'registers':[
        {'form':code,'label':forms[code]['label'],
         'requires_year':bool(forms[code].get('company')) and code not in c.PERMANENT_FORMS,
         'count':sum(counts[code].values()),
         'statuses':{status:counts[code][status] for status in STATUSES}}
        for code in members]} for label,members in groups]


def years(state, company_id):
    return [{'id':r['id'],'label':str(r['values'].get('label') or r['id'])}
            for r in state['rows'].get('core.fiscal_year', ())
            if company_id and r.get('company') == company_id and not r.get('deleted')]
