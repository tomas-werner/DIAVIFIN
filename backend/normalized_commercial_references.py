"""V5 Alpha commercial references. Isolated synthetic Cloud4 recipe only.
No HTTP route, pilot writes, financial fields, or production grants.
"""
import argparse
import json
from pathlib import Path
from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool
from . import cloud_journal
from .cloud_config import ROOT, load_project_env
from .normalized_references import integer, code_ok, name_ok, MAX_BYTES

WAREHOUSE = 'operations.warehouse'
PARTY = 'operations.party'
ITEM = 'operations.item'
FIELDS = {
    WAREHOUSE: frozenset(('code', 'name', 'establishment_id')),
    PARTY: frozenset(('code', 'legal_name', 'is_customer', 'is_supplier')),
    ITEM: frozenset(('code', 'name', 'item_type', 'unit')),
}
ITEM_TYPES = frozenset(('goods', 'service', 'property', 'material', 'other'))


def name_field(form):
    return 'legal_name' if form == PARTY else 'name'


def check_data(form, d):
    if not isinstance(d, dict) or set(d) != FIELDS[form]:
        raise ValueError('Invalid reference fields')
    if not code_ok(d['code']) or not name_ok(d[name_field(form)]):
        raise ValueError('Invalid reference text')
    if form == WAREHOUSE and d['establishment_id'] is not None and not integer(d['establishment_id']):
        raise ValueError('Invalid establishment')
    if form == PARTY and (type(d['is_customer']) is not bool or type(d['is_supplier']) is not bool or not (d['is_customer'] or d['is_supplier'])):
        raise ValueError('At least one explicit party role is required')
    if form == ITEM and (not isinstance(d['item_type'], str) or d['item_type'] not in ITEM_TYPES or not name_ok(d['unit']) or len(d['unit']) > 40):
        raise ValueError('Invalid item type or unit')
    return d


def parse(action, raw):
    if not isinstance(raw, str) or len(raw.encode('utf-8')) > MAX_BYTES:
        raise ValueError('Invalid input size')
    obj = json.loads(raw, object_pairs_hook=cloud_journal.unique_object, parse_constant=cloud_journal.bad_constant)
    extras = {'list': {'after_id', 'limit', 'code'}, 'create': {'data'}, 'rename': {'id', 'expected_version', 'name'}}
    if action not in extras or not isinstance(obj, dict) or set(obj) != {'company_id', 'form_code'} | extras[action]:
        raise ValueError('Invalid contract')
    form = obj['form_code']
    if not integer(obj['company_id']) or not isinstance(form, str) or form not in FIELDS:
        raise ValueError('Invalid scope')
    if action == 'list':
        if not integer(obj['after_id'], 0) or not integer(obj['limit'], 1, 100) or (obj['code'] is not None and not code_ok(obj['code'])):
            raise ValueError('Invalid page')
    elif action == 'create':
        check_data(form, obj['data'])
    elif not integer(obj['id']) or not integer(obj['expected_version'], 1, 2147483646) or not name_ok(obj['name']):
        raise ValueError('Invalid amendment')
    return obj


def check_row(row, form):
    if not isinstance(row, dict) or set(row) != FIELDS[form] | {'id', 'row_version'} or not integer(row['id']) or not integer(row['row_version'], 1, 2147483647):
        raise ValueError('Invalid SQL response')
    # Reject unexpected legacy values instead of silently reformatting them.
    check_data(form, {k: row[k] for k in FIELDS[form]})
    return row


def execute(action, params, env=None):
    args = parse(action, json.dumps(params, ensure_ascii=False))
    form = args['form_code']
    target = cloud_journal.target_url(env)
    engine = create_engine(target, poolclass=NullPool, hide_parameters=True, connect_args={'connect_timeout': 5})
    try:
        with engine.begin() as conn:
            conn.execute(text("SET LOCAL statement_timeout='30s'"))
            conn.execute(text("SET LOCAL lock_timeout='10s'"))
            info = conn.execute(text("SELECT current_database(),current_setting('server_version_num')::int,session_user,current_user,pg_has_role(session_user,'diavifin_v5_comref_operator','MEMBER'),rolsuper,rolcreaterole,rolcreatedb,rolbypassrls,rolreplication FROM pg_roles WHERE rolname=session_user")).one()
            if info[0] != target.database or info[1] < 150000 or info[2] != target.username or info[2] != info[3] or not info[4] or any(info[5:]):
                raise ValueError('Restricted individual recipe login required')
            if conn.execute(text("SELECT to_regclass('public.pilot_records') IS NOT NULL")).scalar_one():
                raise ValueError('Pilot database forbidden')
            if action == 'list':
                result = conn.execute(text('SELECT cloud4.comref_list(:company_id,:form_code,:after_id,:limit,:code)'), args).scalar_one()
                if not isinstance(result, dict) or set(result) != {'form_code', 'rows', 'next_after_id'} or result['form_code'] != form or not isinstance(result['rows'], list) or len(result['rows']) > args['limit']:
                    raise ValueError('Invalid SQL page')
                rows = [check_row(r, form) for r in result['rows']]
                ids = [r['id'] for r in rows]
                if ids != sorted(set(ids)) or any(i <= args['after_id'] for i in ids) or (args['code'] is not None and any(r['code'] != args['code'] for r in rows)):
                    raise ValueError('Invalid SQL ordering')
                cursor = result['next_after_id']
                if cursor is not None and (not integer(cursor) or not ids or len(ids) != args['limit'] or cursor != ids[-1]):
                    raise ValueError('Invalid SQL cursor')
            elif action == 'create':
                result = conn.execute(text('SELECT cloud4.comref_create(:company_id,:form_code,CAST(:data AS jsonb))'), {**args, 'data': json.dumps(args['data'], ensure_ascii=False)}).scalar_one()
                check_row(result, form)
                if result['row_version'] != 1 or any(result[k] != v for k, v in args['data'].items()):
                    raise ValueError('Unexpected created values')
            else:
                result = conn.execute(text('SELECT cloud4.comref_rename(:company_id,:form_code,:id,:expected_version,:name)'), args).scalar_one()
                check_row(result, form)
                if result['id'] != args['id'] or result[name_field(form)] != args['name'] or result['row_version'] not in (args['expected_version'], args['expected_version'] + 1):
                    raise ValueError('Unexpected amendment result')
        return result
    finally:
        engine.dispose()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--recipe-only', action='store_true', required=True)
    p.add_argument('action', choices=['list', 'create', 'rename'])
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
        print(json.dumps({'status': 'blocked_or_failed', 'production_authorized': False, 'instruction': 'Inspect by code and revision before retry; duplicate codes are conflicts'}))
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
