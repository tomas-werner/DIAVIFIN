"""V5 Alpha: additive CSV chart preview / atomic draft import, Cloud4 recipe only.
No authoritative CGNC chart supplied. No activation, deletion, posting, or closure.
Uses existing restricted individual accounting setup functions, not direct table grants.
"""
import argparse
import csv
from datetime import date
import hashlib
import io
import json
from pathlib import Path
import re
import unicodedata
from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool
from . import normalized_accounting_setup as setup, cloud_journal
from .cloud_config import ROOT, load_project_env
from .normalized_references import integer, name_ok

HEADER = ['code', 'name', 'nature', 'expected_side', 'parent_code']
MAX_INPUT = 512000
MAX_BATCH = 300
MAX_INVENTORY = 3000
CONTRACT = 'diavifin.v5.normalized-chart-drafts.v1'


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False).encode('utf-8')).hexdigest()


def parse_csv(raw):
    if not isinstance(raw, bytes) or not 1 <= len(raw) <= MAX_INPUT:
        raise ValueError('CSV empty or too large')
    try:
        reader = csv.reader(io.StringIO(raw.decode('utf-8-sig'), newline=''), delimiter=';', strict=True)
        if next(reader, None) != HEADER:
            raise ValueError('Exact CSV header required')
        rows = {}
        for fields in reader:
            if not fields or all(not x.strip() for x in fields):
                continue
            if len(fields) != 5:
                raise ValueError('Five fields required')
            code, name, nature, side, parent = fields
            if not setup.code_ok(setup.ACCOUNT, code) or code in rows or not name_ok(name) or nature not in setup.NATURES or side not in setup.SIDES:
                raise ValueError('Invalid or duplicate account')
            if parent and (not setup.code_ok(setup.ACCOUNT, parent) or len(parent) >= len(code) or not code.startswith(parent)):
                raise ValueError('Parent must be strict code prefix')
            rows[code] = dict(code=code, name=name, nature=nature, expected_side=side, parent_code=parent, account_class=code[0])
            if len(rows) > MAX_BATCH:
                raise ValueError('Batch limit exceeded')
        if not rows:
            raise ValueError('Empty chart')
        return [rows[k] for k in sorted(rows, key=lambda x: (len(x), x))]
    except (csv.Error, UnicodeError) as exc:
        raise ValueError('Invalid UTF-8 CSV') from exc


def preview_plan(raw, existing, company_id, binding, source_reference):
    if not integer(company_id) or not isinstance(source_reference, str) or not 1 <= len(source_reference) <= 500 or source_reference != source_reference.strip() or any(unicodedata.category(c) in ('Cc', 'Cs') for c in source_reference):
        raise ValueError('Company and documentary source required')
    if not isinstance(existing, list) or len(existing) > MAX_INVENTORY:
        raise ValueError('Inventory limit exceeded')
    by_code, by_id = {}, {}
    for r in existing:
        setup.check_row(r, setup.ACCOUNT)
        if not setup.code_ok(setup.ACCOUNT, r['code']) or r['account_class'] != r['code'][0] or r['code'] in by_code or r['id'] in by_id:
            raise ValueError('Existing chart invalid or ambiguous')
        by_code[r['code']] = r
        by_id[r['id']] = r
    rows = parse_csv(raw)
    proposed = {r['code']: r for r in rows}
    if len(set(by_code) | set(proposed)) > MAX_INVENTORY:
        raise ValueError('Cumulative chart limit exceeded')
    output, decisions = [], {}
    for x in rows:
        code, parent = x['code'], x['parent_code']
        prior = by_code.get(code)
        issues = []
        if parent and parent not in by_code and parent not in proposed:
            issues.append('PARENT_NOT_VISIBLE_OR_PROPOSED')
        if parent and decisions.get(parent) == 'conflict':
            issues.append('PARENT_CONFLICT')
        if not prior and len(code) < 4 and not any(y['parent_code'] == code for y in rows):
            issues.append('SHORT_ACCOUNT_WITHOUT_EXPLICIT_CHILD')
        if prior:
            actual_parent = by_id.get(prior['parent_id']) if prior['parent_id'] is not None else None
            if prior['parent_id'] is not None and actual_parent is None:
                issues.append('EXISTING_PARENT_NOT_VISIBLE')
            if (actual_parent['code'] if actual_parent else '') != parent or any(prior[k] != x[k] for k in ('name', 'nature', 'expected_side', 'account_class')):
                issues.append('EXISTING_ACCOUNT_DIFFERS')
        status = 'conflict' if issues else 'match' if prior else 'create'
        decisions[code] = status
        output.append({**x, 'status': status, 'issues': issues, 'existing_id': prior['id'] if prior else None})
    counts = {k: sum(r['status'] == k for r in output) for k in ('create', 'match', 'conflict')}
    plan = {'contract': CONTRACT, 'company_id': company_id, 'scope_fingerprint': digest(binding), 'source_reference': source_reference,
            'source_sha256': hashlib.sha256(raw).hexdigest(), 'visible_inventory_sha256': digest(sorted(existing, key=lambda r: r['id'])),
            'rows': output, 'counts': counts, 'eligible': not counts['conflict'] and bool(counts['create']),
            'draft_only': True, 'production_authorized': False,
            'warning': 'Preview covers only visible accounts. Hidden/deleted code conflicts can still abort the entire import. Documentary preflight, not CGNC certification.'}
    plan['preview_sha256'] = digest(plan)
    return plan


def coverage(year, periods, period_type):
    setup.check_row(year, setup.YEAR)
    if period_type not in setup.PERIOD_TYPES or not isinstance(periods, list) or len(periods) > MAX_INVENTORY:
        raise ValueError('Invalid calendar scope')
    start = date.fromisoformat(year['start_date']).toordinal()
    end = date.fromisoformat(year['end_date']).toordinal()
    events, ids, outside = {start: 0, end + 1: 0}, set(), []
    selected = 0
    for p in periods:
        setup.check_row(p, setup.PERIOD)
        if p['fiscal_year_id'] != year['id'] or p['id'] in ids:
            raise ValueError('Calendar scope mismatch')
        ids.add(p['id'])
        if p['period_type'] != period_type:
            continue
        selected += 1
        a, b = date.fromisoformat(p['start_date']).toordinal(), date.fromisoformat(p['end_date']).toordinal()
        if a < start or b > end:
            outside.append(p['id'])
        a, b = max(a, start), min(b, end)
        if a <= b:
            events[a] = events.get(a, 0) + 1
            events[b+1] = events.get(b+1, 0) - 1
    gaps, overlaps = [], []
    running = 0
    points = sorted(events)
    for a, b in zip(points, points[1:]):
        running += events[a]
        dest = gaps if running == 0 else overlaps if running > 1 else None
        if dest is not None:
            if dest and dest[-1][1] == a-1:
                dest[-1] = (dest[-1][0], b-1)
            else:
                dest.append((a, b-1))
    def ranges(seq):
        return [{'start_date': date.fromordinal(a).isoformat(), 'end_date': date.fromordinal(b).isoformat(), 'days': b-a+1} for a,b in seq]
    missing_days = sum(b-a+1 for a,b in gaps)
    return {'period_type': period_type, 'period_count': selected, 'year_days': end-start+1, 'covered_days': end-start+1-missing_days,
            'uncovered_days': missing_days, 'overlap_days': sum(b-a+1 for a,b in overlaps), 'gaps': ranges(gaps), 'overlaps': ranges(overlaps),
            'out_of_bounds_ids': sorted(outside), 'exact_coverage': not gaps and not overlaps and not outside,
            'warning': 'Coverage includes closed periods. Exact date coverage does not authorize posting or closure.'}


def pages(conn, company, form, fiscal_year_id=None):
    rows, cursor = [], 0
    while True:
        args = dict(company_id=company, form_code=form, after_id=cursor, limit=100, key=None, fiscal_year_id=fiscal_year_id)
        result = conn.execute(text('SELECT cloud4.acctsetup_list(:company_id,:form_code,:after_id,:limit,:key,:fiscal_year_id)'), args).scalar_one()
        setup.check_result('list', args, result)
        rows.extend(result['rows'])
        if len(rows) > MAX_INVENTORY:
            raise ValueError('Inventory limit exceeded')
        cursor = result['next_after_id']
        if cursor is None:
            return rows


def execute(action, company, *, raw=None, source_reference=None, expected=None, year_id=None, period_type=None, env=None):
    if action not in ('preview', 'commit', 'calendar') or not integer(company):
        raise ValueError('Invalid recipe operation')
    if action == 'calendar':
        if not integer(year_id) or period_type not in setup.PERIOD_TYPES:
            raise ValueError('Calendar scope required')
    else:
        parse_csv(raw)
        if action == 'commit' and (not isinstance(expected, str) or re.fullmatch('[a-f0-9]{64}', expected) is None):
            raise ValueError('Approved preview digest required')
    target = cloud_journal.target_url(env)
    engine = create_engine(target, poolclass=NullPool, hide_parameters=True, isolation_level='SERIALIZABLE', connect_args={'connect_timeout':5})
    try:
        with engine.begin() as conn:
            conn.execute(text("SET LOCAL statement_timeout='30s'"))
            conn.execute(text("SET LOCAL lock_timeout='10s'"))
            info = conn.execute(text("SELECT current_database(),current_setting('server_version_num')::int,session_user,current_user,pg_has_role(session_user,'diavifin_v5_acctsetup_operator','MEMBER'),rolsuper,rolcreaterole,rolcreatedb,rolbypassrls,rolreplication FROM pg_roles WHERE rolname=session_user")).one()
            if info[0] != target.database or info[1] < 150000 or info[2] != target.username or info[2] != info[3] or not info[4] or any(info[5:]):
                raise ValueError('Restricted individual recipe login required')
            if conn.execute(text("SELECT to_regclass('public.pilot_records') IS NOT NULL")).scalar_one():
                raise ValueError('Pilot database forbidden')
            if action == 'calendar':
                args = dict(company_id=company, form_code=setup.YEAR, fiscal_year_id=year_id)
                base = conn.execute(text('SELECT cloud4.acctsetup_calendar(:company_id,:fiscal_year_id)'), args).scalar_one()
                setup.check_result('calendar', args, base)
                periods = pages(conn, company, setup.PERIOD, year_id)
                if len(periods) != base['diagnostics']['period_count']:
                    raise ValueError('Calendar snapshot count mismatch')
                return {'recipe_only': True, 'production_authorized': False, **base, 'coverage': coverage(base['year'], periods, period_type)}
            existing = pages(conn, company, setup.ACCOUNT)
            # Bind to target/login without including credentials in the plan.
            binding = [target.host, target.port, target.database, target.username]
            plan = preview_plan(raw, existing, company, binding, source_reference)
            if action == 'preview':
                return plan
            if expected != plan['preview_sha256'] or not plan['eligible']:
                raise ValueError('Stale or ineligible preview')
            ids = {r['code']:r['id'] for r in existing}
            created = []
            for row in plan['rows']:
                if row['status'] != 'create':
                    continue
                data = {k:row[k] for k in ('code','name','nature','expected_side')}
                data['parent_id'] = ids[row['parent_code']] if row['parent_code'] else None
                setup.check_data(setup.ACCOUNT, data)
                args = dict(company_id=company, form_code=setup.ACCOUNT, data=data)
                new = conn.execute(text('SELECT cloud4.acctsetup_create(:company_id,:form_code,CAST(:data AS jsonb))'), {**args,'data':json.dumps(data,ensure_ascii=False)}).scalar_one()
                setup.check_result('create', args, new)
                if new['id'] in ids.values():
                    raise ValueError('Unexpected reused identity')
                ids[row['code']] = new['id']
                created.append({'code':row['code'],'id':new['id'],'row_version':new['row_version']})
            if len(created) != plan['counts']['create']:
                raise ValueError('Unexpected import count')
            # Verify all inserts are visible with their intended fields before commit.
            verified = pages(conn, company, setup.ACCOUNT)
            after = preview_plan(raw, verified, company, binding, source_reference)
            if after['counts'] != {'create':0,'match':len(plan['rows']),'conflict':0} or any(not any(r['id']==c['id'] and r['code']==c['code'] and r['active'] is False and r['validation_status']=='draft' and r['row_version']==c['row_version'] for r in verified) for c in created):
                raise ValueError('Read-back reconciliation failed')
            return {'contract':CONTRACT,'recipe_only':True,'production_authorized':False,'company_id':company,'source_reference':source_reference,'source_sha256':plan['source_sha256'],'preview_sha256':expected,'created':created,'matched':plan['counts']['match'],'readback_verified':True,'draft_only':True}
    finally:
        engine.dispose()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--recipe-only', action='store_true', required=True)
    p.add_argument('action', choices=['check-csv','preview','commit','calendar'])
    p.add_argument('--csv', type=Path)
    p.add_argument('--company', type=int)
    p.add_argument('--source-reference')
    p.add_argument('--preview-sha256')
    p.add_argument('--fiscal-year', type=int)
    p.add_argument('--period-type', choices=sorted(setup.PERIOD_TYPES))
    a = p.parse_args()
    try:
        raw = None
        if a.action != 'calendar':
            if a.csv is None or not a.csv.is_file() or a.csv.stat().st_size>MAX_INPUT:
                raise ValueError('Invalid CSV file')
            raw = a.csv.read_bytes()
        if a.action == 'check-csv':
            rows = parse_csv(raw)
            result = {'syntax_only':True,'rows':len(rows),'source_sha256':hashlib.sha256(raw).hexdigest(),'production_authorized':False}
        else:
            load_project_env(ROOT / '.env')
            result = execute(a.action,a.company,raw=raw,source_reference=a.source_reference,expected=a.preview_sha256,year_id=a.fiscal_year,period_type=a.period_type)
        print(json.dumps(result,ensure_ascii=False,indent=2)); return 0
    except Exception:
        print(json.dumps({'status':'blocked_or_failed','production_authorized':False,'instruction':'Inspect the recipe target and source before retrying. No automatic retry or activation.'}));return 2


if __name__ == '__main__':
    raise SystemExit(main())
