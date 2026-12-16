"""V5 Alpha: normalized reference drafts via individual logins, synthetic Cloud4 only."""
import argparse
import json
from pathlib import Path
import re
import unicodedata
from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool
from . import cloud_journal
from .cloud_config import ROOT, load_project_env

FORMS = {'core.establishment', 'core.cost_center', 'core.project'}
MAX_ID = 999999999999999999
MAX_BYTES = 8192
CODE = re.compile(r'[A-Z0-9][A-Z0-9_-]{0,63}', re.ASCII)


def integer(v, lo=1, hi=MAX_ID):
    return type(v) is int and lo <= v <= hi


def code_ok(v):
    return isinstance(v, str) and CODE.fullmatch(v) is not None


def name_ok(v):
    return (isinstance(v, str) and 1 <= len(v) <= 160 and v == v.strip(' ')
            and not any(unicodedata.category(c) in ('Cc', 'Cs') for c in v))


def parse(action, raw):
    if not isinstance(raw, str) or len(raw.encode('utf-8')) > MAX_BYTES:
        raise ValueError('Invalid input size')
    obj = json.loads(raw, object_pairs_hook=cloud_journal.unique_object, parse_constant=cloud_journal.bad_constant)
    if action == 'create-project':
        if (not isinstance(obj, dict) or set(obj) != {'company_id', 'establishment', 'cost_center', 'project'}
                or not integer(obj['company_id'])):
            raise ValueError('Invalid project scope')
        for field in ('establishment', 'cost_center', 'project'):
            data = obj[field]
            if (not isinstance(data, dict) or set(data) != {'code', 'name'}
                    or not code_ok(data['code']) or not name_ok(data['name'])):
                raise ValueError('Invalid project component')
        return obj
    extras = {'list': {'after_id', 'limit', 'code'}, 'create': {'data'}, 'rename': {'id', 'expected_version', 'name'}}
    if action not in extras or not isinstance(obj, dict) or set(obj) != {'company_id', 'form_code'} | extras[action]:
        raise ValueError('Invalid contract')
    if not integer(obj['company_id']) or not isinstance(obj['form_code'],str) or obj['form_code'] not in FORMS:
        raise ValueError('Invalid scope')
    if action == 'list':
        if not integer(obj['after_id'],0) or not integer(obj['limit'],1,100) or (obj['code'] is not None and not code_ok(obj['code'])):
            raise ValueError('Invalid page')
    elif action == 'create':
        d = obj['data']; project = obj['form_code'] == 'core.project'
        if not isinstance(d,dict) or set(d) != ({'code','name','establishment_id','cost_center_id'} if project else {'code','name'}):
            raise ValueError('Invalid fields')
        if not code_ok(d['code']) or not name_ok(d['name']):raise ValueError('Invalid text')
        if project and any(d[k] is not None and not integer(d[k]) for k in ('establishment_id','cost_center_id')):
            raise ValueError('Invalid relation')
    elif not integer(obj['id']) or not integer(obj['expected_version'],1,2147483646) or not name_ok(obj['name']):
        raise ValueError('Invalid amendment')
    return obj


def check_row(row, form):
    # The output may contain legacy descriptive strings on own drafts; check types
    # and bounds of identifiers without normalizing those existing strings.
    if (not isinstance(row,dict) or set(row)!={'id','code','name','establishment_id','cost_center_id','row_version'}
        or not integer(row['id']) or not integer(row['row_version'],1,2147483647)
        or not isinstance(row['code'],str) or not isinstance(row['name'],str)
        or any(row[k] is not None and (form!='core.project' or not integer(row[k])) for k in ('establishment_id','cost_center_id'))):
        raise ValueError('Invalid SQL response')
    return row


def _create(conn, company_id, form, data):
    params = dict(company_id=company_id, form_code=form, data=json.dumps(data, ensure_ascii=False))
    result = conn.execute(text('SELECT cloud4.ref_create(:company_id,:form_code,CAST(:data AS jsonb))'),
                          params).scalar_one()
    check_row(result, form)
    if result['row_version'] != 1 or any(result[k] != v for k, v in data.items()):
        raise ValueError('Unexpected created values')
    return result


def _create_project(conn, args):
    """Use only IDs returned by the restricted functions in this transaction."""
    company = args['company_id']
    site = _create(conn, company, 'core.establishment', args['establishment'])
    center = _create(conn, company, 'core.cost_center', args['cost_center'])
    data = dict(args['project'], establishment_id=site['id'], cost_center_id=center['id'])
    project = _create(conn, company, 'core.project', data)
    return dict(establishment=site, cost_center=center, project=project)


def execute(action, params, env=None):
    args = parse(action,json.dumps(params,ensure_ascii=False))
    target = cloud_journal.target_url(env)
    engine = create_engine(target,poolclass=NullPool,hide_parameters=True,connect_args={'connect_timeout':5})
    try:
        with engine.begin() as conn:
            conn.execute(text("SET LOCAL statement_timeout='30s'"))
            conn.execute(text("SET LOCAL lock_timeout='10s'"))
            info=conn.execute(text("SELECT current_database(),current_setting('server_version_num')::int,session_user,current_user,pg_has_role(session_user,'diavifin_v5_ref_operator','MEMBER'),rolsuper,rolcreaterole,rolcreatedb,rolbypassrls FROM pg_roles WHERE rolname=session_user")).one()
            if info[0]!=target.database or info[1]<150000 or info[2]!=target.username or info[2]!=info[3] or not info[4] or any(info[5:]):
                raise ValueError('Individual restricted recipe login required')
            if conn.execute(text("SELECT to_regclass('public.pilot_records') IS NOT NULL")).scalar_one():
                raise ValueError('Pilot database forbidden')
            if action=='list':
                result=conn.execute(text('SELECT cloud4.ref_list(:company_id,:form_code,:after_id,:limit,:code)'),args).scalar_one()
                if (not isinstance(result,dict) or set(result)!={'form_code','rows','next_after_id'} or result['form_code']!=args['form_code']
                    or not isinstance(result['rows'],list) or len(result['rows'])>args['limit']):raise ValueError('Invalid SQL page')
                rows=[check_row(r,args['form_code']) for r in result['rows']];ids=[r['id'] for r in rows]
                if ids!=sorted(set(ids)) or any(i<=args['after_id'] for i in ids) or (args['code'] is not None and any(r['code']!=args['code'] for r in rows)):
                    raise ValueError('Invalid SQL ordering')
                cursor=result['next_after_id']
                if cursor is not None and (not ids or len(ids)!=args['limit'] or cursor!=ids[-1]):raise ValueError('Invalid SQL cursor')
            elif action=='create':
                result = _create(conn, args['company_id'], args['form_code'], args['data'])
            elif action=='create-project':
                result = _create_project(conn, args)
            else:
                result=conn.execute(text('SELECT cloud4.ref_rename(:company_id,:form_code,:id,:expected_version,:name)'),args).scalar_one()
                check_row(result,args['form_code'])
                if result['id']!=args['id'] or result['name']!=args['name'] or result['row_version'] not in (args['expected_version'],args['expected_version']+1):
                    raise ValueError('Unexpected amendment result')
        return result
    finally:
        engine.dispose()


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--recipe-only',action='store_true',required=True)
    p.add_argument('action',choices=['list','create','rename','create-project']);p.add_argument('--input',type=Path,required=True);a=p.parse_args()
    try:
        load_project_env(ROOT/'.env')
        if not a.input.is_file() or a.input.stat().st_size>MAX_BYTES:raise ValueError('Invalid recipe file')
        params=parse(a.action,a.input.read_text(encoding='utf-8'))
        print(json.dumps({'recipe_only':True,'production_authorized':False,'result':execute(a.action,params)},ensure_ascii=False));return 0
    except Exception:
        print(json.dumps({'status':'blocked_or_failed','production_authorized':False,'instruction':'Read by code and revision before retry; duplicate codes are conflicts'}));return 2

if __name__=='__main__':raise SystemExit(main())
