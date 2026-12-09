"""V5 Alpha: restricted accounting setup, isolated synthetic Cloud4 only.
Draft accounts are inactive, journals unvalidated; calendar is consultation only.
No authoritative chart, activation, posting, closure, HTTP route or pilot writes.
"""
import argparse
from datetime import date
import json
from pathlib import Path
import re
from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool
from . import cloud_journal
from .cloud_config import ROOT, load_project_env
from .normalized_references import integer, name_ok, MAX_BYTES

ACCOUNT, JOURNAL, YEAR, PERIOD = ('accounting.account', 'accounting.journal', 'core.fiscal_year', 'core.period')
FORMS = {ACCOUNT, JOURNAL, YEAR, PERIOD}
WRITE_FORMS = {ACCOUNT, JOURNAL}
NATURES = {'asset', 'liability', 'equity', 'expense', 'income', 'other'}
SIDES = {'debit', 'credit', 'mixed'}
JOURNAL_TYPES = {'purchase', 'sale', 'bank', 'cash', 'general', 'opening'}
PERIOD_TYPES = {'month', 'quarter', 'year', 'custom'}
ACCOUNT_FIELDS = {'code', 'name', 'nature', 'expected_side', 'parent_id'}
JOURNAL_FIELDS = {'code', 'name', 'journal_type'}
ROW_FIELDS = {ACCOUNT: ACCOUNT_FIELDS | {'id', 'row_version', 'account_class', 'active', 'validation_status'},
              JOURNAL: JOURNAL_FIELDS | {'id', 'row_version', 'validation_status'},
              YEAR: {'id', 'label', 'start_date', 'end_date', 'closed'},
              PERIOD: {'id', 'label', 'start_date', 'end_date', 'closed', 'period_type', 'fiscal_year_id'}}
DIAGNOSTICS = {'period_count', 'closed_periods', 'out_of_bounds', 'same_type_overlap_pairs', 'overlapping_years'}


def member(value, values):
    return isinstance(value, str) and value in values


def code_ok(form, value):
    return isinstance(value, str) and re.fullmatch(r'[0-9]{1,16}' if form == ACCOUNT else r'[A-Z0-9][A-Z0-9_-]{0,15}', value, re.ASCII) is not None


def check_data(form, d):
    if not isinstance(d, dict) or set(d) != (ACCOUNT_FIELDS if form == ACCOUNT else JOURNAL_FIELDS):
        raise ValueError('Unexpected accounting reference fields')
    if not code_ok(form, d['code']) or not name_ok(d['name']):
        raise ValueError('Invalid accounting code or name')
    if form == ACCOUNT:
        if not member(d['nature'], NATURES) or not member(d['expected_side'], SIDES) or (d['parent_id'] is not None and not integer(d['parent_id'])):
            raise ValueError('Invalid account classification or parent')
    elif not member(d['journal_type'], JOURNAL_TYPES) or (d['code'] == 'AN' and d['journal_type'] != 'opening'):
        raise ValueError('Invalid journal type')
    return d


def parse(action, raw):
    if not isinstance(raw, str) or len(raw.encode('utf-8')) > MAX_BYTES:
        raise ValueError('Invalid input size')
    obj = json.loads(raw, object_pairs_hook=cloud_journal.unique_object, parse_constant=cloud_journal.bad_constant)
    extras = {'list': {'after_id', 'limit', 'key', 'fiscal_year_id'}, 'create': {'data'}, 'rename': {'id', 'expected_version', 'name'}, 'calendar': {'fiscal_year_id'}}
    if action not in extras or not isinstance(obj, dict) or set(obj) != {'company_id', 'form_code'} | extras[action]:
        raise ValueError('Invalid accounting setup contract')
    form = obj['form_code']
    if not integer(obj['company_id']) or not member(form, FORMS):
        raise ValueError('Invalid scope')
    if action == 'list':
        if not integer(obj['after_id'], 0) or not integer(obj['limit'], 1, 100):
            raise ValueError('Invalid page')
        if obj['key'] is not None and not name_ok(obj['key']):
            raise ValueError('Invalid search key')
        fy = obj['fiscal_year_id']
        if (form == PERIOD and not integer(fy)) or (form != PERIOD and fy is not None):
            raise ValueError('Periods require an explicit fiscal year')
    elif action == 'calendar':
        if form != YEAR or not integer(obj['fiscal_year_id']):
            raise ValueError('Calendar requires a fiscal year')
    else:
        if form not in WRITE_FORMS:
            raise ValueError('Calendar changes are forbidden')
        if action == 'create':
            check_data(form, obj['data'])
        elif not integer(obj['id']) or not integer(obj['expected_version'], 1, 2147483646) or not name_ok(obj['name']):
            raise ValueError('Invalid amendment')
    return obj


def iso_date(v):
    if not isinstance(v, str) or re.fullmatch(r'\d{4}-\d{2}-\d{2}', v, re.ASCII) is None:
        raise ValueError('Invalid date response')
    return date.fromisoformat(v)


def check_row(row, form):
    if not isinstance(row, dict) or set(row) != ROW_FIELDS[form] or not integer(row['id']):
        raise ValueError('Invalid SQL response shape')
    if form in WRITE_FORMS:
        if not integer(row['row_version'], 1, 2147483647) or not member(row['validation_status'], {'draft', 'validated'}) or not isinstance(row['code'], str) or not isinstance(row['name'], str):
            raise ValueError('Invalid accounting reference response')
        if form == ACCOUNT:
            if not isinstance(row['account_class'], str) or not member(row['nature'], NATURES) or (row['expected_side'] is not None and not member(row['expected_side'], SIDES)) or (row['parent_id'] is not None and not integer(row['parent_id'])) or type(row['active']) is not bool or row['active'] != (row['validation_status'] == 'validated'):
                raise ValueError('Invalid account response')
        elif not isinstance(row['journal_type'], str):
            raise ValueError('Invalid journal response')
    else:
        if not isinstance(row['label'], str) or iso_date(row['end_date']) < iso_date(row['start_date']) or type(row['closed']) is not bool:
            raise ValueError('Invalid accounting calendar response')
        if form == PERIOD and (not integer(row['fiscal_year_id']) or not member(row['period_type'], PERIOD_TYPES)):
            raise ValueError('Invalid period response')
    return row


def check_result(action, args, result):
    form = args['form_code']
    if action == 'list':
        if not isinstance(result, dict) or set(result) != {'form_code', 'rows', 'next_after_id'} or result['form_code'] != form or not isinstance(result['rows'], list) or len(result['rows']) > args['limit']:
            raise ValueError('Invalid SQL page')
        rows = [check_row(r, form) for r in result['rows']]
        ids = [r['id'] for r in rows]
        key = 'code' if form in WRITE_FORMS else 'label'
        if ids != sorted(set(ids)) or any(i <= args['after_id'] for i in ids) or (args['key'] is not None and any(r[key] != args['key'] for r in rows)) or (form == PERIOD and any(r['fiscal_year_id'] != args['fiscal_year_id'] for r in rows)):
            raise ValueError('Invalid SQL page order or scope')
        cursor = result['next_after_id']
        if cursor is not None and (not integer(cursor) or not ids or len(ids) != args['limit'] or cursor != ids[-1]):
            raise ValueError('Invalid SQL cursor')
    elif action == 'calendar':
        if not isinstance(result, dict) or set(result) != {'year', 'diagnostics'} or not isinstance(result['diagnostics'], dict) or set(result['diagnostics']) != DIAGNOSTICS:
            raise ValueError('Invalid calendar response')
        if check_row(result['year'], YEAR)['id'] != args['fiscal_year_id'] or any(not integer(v, 0) for v in result['diagnostics'].values()):
            raise ValueError('Invalid calendar scope or counts')
        d = result['diagnostics']
        if max(d['closed_periods'], d['out_of_bounds']) > d['period_count'] or d['same_type_overlap_pairs'] > d['period_count'] * (d['period_count'] - 1) // 2:
            raise ValueError('Inconsistent diagnostic counts')
    else:
        check_row(result, form)
        if result['validation_status'] != 'draft':
            raise ValueError('Unexpected published reference')
        if action == 'create':
            if result['row_version'] != 1 or any(result[k] != v for k, v in args['data'].items()) or (form == ACCOUNT and result['account_class'] != args['data']['code'][0]):
                raise ValueError('Unexpected created values')
        elif result['id'] != args['id'] or result['name'] != args['name'] or result['row_version'] not in (args['expected_version'], args['expected_version'] + 1):
            raise ValueError('Unexpected amended values')
    return result


def execute(action, params, env=None):
    args = parse(action, json.dumps(params, ensure_ascii=False))
    target = cloud_journal.target_url(env)
    engine = create_engine(target, poolclass=NullPool, hide_parameters=True, connect_args={'connect_timeout': 5})
    try:
        with engine.begin() as conn:
            conn.execute(text("SET LOCAL statement_timeout='30s'"))
            conn.execute(text("SET LOCAL lock_timeout='10s'"))
            info = conn.execute(text("SELECT current_database(),current_setting('server_version_num')::int,session_user,current_user,pg_has_role(session_user,'diavifin_v5_acctsetup_operator','MEMBER'),rolsuper,rolcreaterole,rolcreatedb,rolbypassrls,rolreplication FROM pg_roles WHERE rolname=session_user")).one()
            if info[0] != target.database or info[1] < 150000 or info[2] != target.username or info[2] != info[3] or not info[4] or any(info[5:]):
                raise ValueError('Restricted individual recipe login required')
            if conn.execute(text("SELECT to_regclass('public.pilot_records') IS NOT NULL")).scalar_one():
                raise ValueError('Pilot database forbidden')
            queries = {'list': 'SELECT cloud4.acctsetup_list(:company_id,:form_code,:after_id,:limit,:key,:fiscal_year_id)',
                       'calendar': 'SELECT cloud4.acctsetup_calendar(:company_id,:fiscal_year_id)',
                       'create': 'SELECT cloud4.acctsetup_create(:company_id,:form_code,CAST(:data AS jsonb))',
                       'rename': 'SELECT cloud4.acctsetup_rename(:company_id,:form_code,:id,:expected_version,:name)'}
            sql_args = {**args, 'data': json.dumps(args['data'], ensure_ascii=False)} if action == 'create' else args
            result = conn.execute(text(queries[action]), sql_args).scalar_one()
            # Validate before commit; a malformed write response causes rollback.
            return check_result(action, args, result)
    finally:
        engine.dispose()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--recipe-only', action='store_true', required=True)
    p.add_argument('action', choices=['list', 'calendar', 'create', 'rename'])
    p.add_argument('--input', type=Path, required=True)
    a = p.parse_args()
    try:
        load_project_env(ROOT / '.env')
        if not a.input.is_file() or a.input.stat().st_size > MAX_BYTES:
            raise ValueError('Invalid recipe file')
        params = parse(a.action, a.input.read_text(encoding='utf-8'))
        print(json.dumps({'recipe_only': True, 'production_authorized': False, 'result': execute(a.action, params)}, ensure_ascii=False))
        return 0
    except Exception:
        print(json.dumps({'status': 'blocked_or_failed', 'production_authorized': False, 'instruction': 'Inspect by code and revision before retry; no automatic activation or closure'}))
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
