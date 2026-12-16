"""Pure accounting request and receipt validation for the isolated recipe."""
from datetime import date
import json
import re
from ..domain import journal_rules as base

FIELDS={'company_id','fiscal_year_id','start_date','end_date'}
AMOUNTS=('opening_debit','opening_credit','movement_debit','movement_credit','closing_debit','closing_credit')
B_FIELDS={'account_id','account_code','account_name',*AMOUNTS}
L_FIELDS={'line_id','entry_id','line_number','account_id','account_code','account_name','accounting_date','entry_number','journal_code','entry_label','line_label','debit','credit','running_balance'}


def ident(v):return type(v) is int and 1<=v<10**18


def iso(v):
    if not isinstance(v,str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}',v):raise ValueError('ISO date required')
    d=date.fromisoformat(v)
    if not date(1900,1,1)<=d<=date(2199,12,31):raise ValueError('Date outside alpha range')
    return d


def parse(raw):
    if not isinstance(raw,str) or len(raw.encode('utf-8'))>4096:raise ValueError('Invalid input size')
    obj=json.loads(raw,object_pairs_hook=base.unique_object,parse_constant=base.bad_constant)
    if not isinstance(obj,dict) or set(obj)!=FIELDS or not all(ident(obj[k]) for k in ('company_id','fiscal_year_id')):raise ValueError('Invalid report request')
    if iso(obj['start_date'])>iso(obj['end_date']):raise ValueError('Invalid date interval')
    return obj


def cents(v,signed=False):
    if not isinstance(v,str) or not re.fullmatch((r'-?' if signed else '')+r'(?:0|[1-9]\d{0,21})\.\d{2}',v):raise ValueError('Exact monetary string required')
    return int(v.replace('.',''))


def check_result(args,r):
    if not isinstance(r,dict) or set(r)!=FIELDS|{'recipe_only','currency','fiscal_year_start','balance','ledger'} or r['recipe_only'] is not True or r['currency']!='MAD':raise ValueError('Unexpected report')
    if any(r[k]!=args[k] for k in FIELDS) or not all(ident(r[k]) for k in ('company_id','fiscal_year_id')) or iso(r['fiscal_year_start'])>iso(r['start_date']):raise ValueError('Report scope mismatch')
    if any(not isinstance(r[k],list) or len(r[k])>10000 for k in ('balance','ledger')):raise ValueError('Invalid report dimensions')
    by={}; totals=[0]*6; previous=None
    for a in r['balance']:
        if not isinstance(a,dict) or set(a)!=B_FIELDS or not ident(a['account_id']) or a['account_id'] in by or any(not isinstance(a[k],str) for k in ('account_code','account_name')):raise ValueError('Invalid balance row')
        key=(a['account_code'].encode('utf-8'),a['account_id'])
        if previous is not None and key<=previous:raise ValueError('Unsorted balance')
        previous=key
        od,oc,md,mc,cd,cc=vals=[cents(a[k]) for k in AMOUNTS]
        if (od and oc) or (cd and cc) or od-oc+md-mc!=cd-cc:raise ValueError('Balance equation mismatch')
        totals=[x+y for x,y in zip(totals,vals)]
        by[a['account_id']]=[a,od-oc,0,0,md,mc,cd-cc]
    seen=set(); entries={}; previous=None
    for l in r['ledger']:
        if not isinstance(l,dict) or set(l)!=L_FIELDS or not all(ident(l[k]) for k in ('account_id','line_id','entry_id','line_number')) or l['line_id'] in seen or l['account_id'] not in by:raise ValueError('Invalid ledger identity')
        if any(not isinstance(l[k],str) for k in ('account_code','account_name','entry_number','journal_code','entry_label','line_label')):raise ValueError('Invalid ledger text')
        if not iso(args['start_date'])<=iso(l['accounting_date'])<=iso(args['end_date']):raise ValueError('Line outside interval')
        seen.add(l['line_id']); a=by[l['account_id']]
        if any(l[k]!=a[0][k] for k in ('account_code','account_name')):raise ValueError('Account readback mismatch')
        key=(l['account_code'].encode('utf-8'),l['account_id'],l['accounting_date'],l['entry_id'],l['line_number'])
        if previous is not None and key<=previous:raise ValueError('Unsorted ledger')
        previous=key
        d,c=cents(l['debit']),cents(l['credit'])
        if (d>0)==(c>0):raise ValueError('Invalid line amount')
        a[1]+=d-c;a[2]+=d;a[3]+=c
        if cents(l['running_balance'],True)!=a[1]:raise ValueError('Running balance mismatch')
        sig=tuple(l[k] for k in ('accounting_date','entry_number','journal_code','entry_label'))
        e=entries.setdefault(l['entry_id'],[0,0,set(),set(),sig])
        if l['line_number'] in e[2] or e[4]!=sig:raise ValueError('Entry readback mismatch')
        e[0]+=d;e[1]+=c;e[2].add(l['line_number']);e[3].add(l['account_id'])
    if any(a[1]!=a[6] or a[2]!=a[4] or a[3]!=a[5] for a in by.values()) or any(e[0]!=e[1] or len(e[3])<2 for e in entries.values()):raise ValueError('Ledger/balance reconciliation failed')
    if any(totals[i]!=totals[i+1] for i in (0,2,4)):raise ValueError('Global balance mismatch')
    return r


def _money(value):
    """Format non-negative integer centimes without floating point conversion."""
    return f'{value // 100}.{value % 100:02d}'


def monthly_balance(args, report):
    """Split one reconciled ledger snapshot into up to twelve calendar months.

    Preserve partial first/last intervals and all accounts, including dormant ones.
    Derive movements exclusively from ledger lines, never from repeated openings.
    """
    from calendar import monthrange
    from datetime import timedelta

    check_result(args, report)
    start, end = iso(args['start_date']), iso(args['end_date'])
    if (end.year - start.year) * 12 + end.month - start.month not in range(12):
        raise ValueError('Expected one to twelve calendar months')
    movements = {}
    for line in report['ledger']:
        key = (line['accounting_date'][:7], line['account_id'])
        pair = movements.setdefault(key, [0, 0])
        pair[0] += cents(line['debit'])
        pair[1] += cents(line['credit'])

    carry = {b['account_id']: cents(b['opening_debit']) - cents(b['opening_credit'])
             for b in report['balance']}
    months = []
    while start <= end:
        stop = min(end, start.replace(day=monthrange(start.year, start.month)[1]))
        month = start.isoformat()[:7]
        rows = []
        totals = [0] * len(AMOUNTS)
        for account in report['balance']:
            aid = account['account_id']
            opening = carry[aid]
            debit, credit = movements.pop((month, aid), (0, 0))
            closing = opening + debit - credit
            carry[aid] = closing
            values = (max(opening, 0), max(-opening, 0), debit, credit,
                      max(closing, 0), max(-closing, 0))
            totals = [a + b for a, b in zip(totals, values)]
            rows.append(dict(account_id=str(aid), account_code=account['account_code'],
                             account_name=account['account_name'],
                             **dict(zip(AMOUNTS, map(_money, values)))))
        if any(totals[i] != totals[i+1] for i in (0, 2, 4)):
            raise ValueError('Monthly debit/credit mismatch')
        months.append(dict(start_date=start.isoformat(), end_date=stop.isoformat(),
                           balance=rows, totals=dict(zip(AMOUNTS, map(_money, totals)))))
        start = stop + timedelta(days=1)
    if movements or any(carry[b['account_id']] != cents(b['closing_debit']) - cents(b['closing_credit'])
                        for b in report['balance']):
        raise ValueError('Monthly closing balance mismatch')
    return dict(company_id=str(report['company_id']), fiscal_year_id=str(report['fiscal_year_id']),
                fiscal_year_start=report['fiscal_year_start'], currency=report['currency'],
                recipe_only=True, production_authorized=False, months=months)
