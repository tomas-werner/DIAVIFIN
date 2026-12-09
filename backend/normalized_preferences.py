"""V5 Alpha: individual-login normalized preference client, synthetic Cloud4 only.
No HTTP endpoint, pilot writes, automatic identity remapping or production mode.
"""
import argparse
import json
import os
from pathlib import Path
from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool
from . import cloud_journal, grid_preferences
from .cloud_config import ROOT, load_project_env

FORM = 'core.project'
FIELDS = {'code', 'name'}
MAX_BYTES = 65536


def validate_views(views):
    if not isinstance(views,list) or len(views)>12:
        raise ValueError('Invalid views')
    names=set(); result=[]
    for view in views:
        v=grid_preferences.validate_bundle({'version':1,'form_code':FORM,'view':view})['view']
        if (v['name'] in names or not set(v['columns'])<=FIELDS or
                not set(v['layout']['widths'])<=FIELDS or v['sort'] not in FIELDS|{''}):
            raise ValueError('View outside explicit recipe scope')
        names.add(v['name']);result.append(v)
    if len(json.dumps(result,ensure_ascii=False).encode())>MAX_BYTES:
        raise ValueError('Views too large')
    return result


def parse_save(raw):
    if not isinstance(raw,str) or len(raw.encode())>MAX_BYTES:
        raise ValueError('Invalid input size')
    obj=json.loads(raw,object_pairs_hook=cloud_journal.unique_object,parse_constant=cloud_journal.bad_constant)
    if not isinstance(obj,dict) or set(obj)!={'company_id','form_code','expected_revision','views'}:
        raise ValueError('Invalid contract')
    if (type(obj['company_id']) is not int or not 1<=obj['company_id']<10**18 or obj['form_code']!=FORM or
        type(obj['expected_revision']) is not int or not 0<=obj['expected_revision']<=2147483645):
        raise ValueError('Invalid recipe scope or revision')
    obj['views']=validate_views(obj['views'])
    return obj


def execute(action, params, env=None):
    if action not in ('read','save'):
        raise ValueError('Unknown action')
    if action=='save':
        params=parse_save(json.dumps(params,ensure_ascii=False))
    elif (set(params)!={'company_id','form_code'} or type(params['company_id']) is not int or
          not 1<=params['company_id']<10**18 or params['form_code']!=FORM):
        raise ValueError('Invalid recipe scope')
    target=cloud_journal.target_url(env)
    engine=create_engine(target,poolclass=NullPool,hide_parameters=True,connect_args={'connect_timeout':5})
    try:
        with engine.begin() as conn:
            conn.execute(text("SET LOCAL statement_timeout='30s'"))
            conn.execute(text("SET LOCAL lock_timeout='10s'"))
            info=conn.execute(text("SELECT current_database(),current_setting('server_version_num')::int,session_user,current_user,pg_has_role(session_user,'diavifin_v5_pref_operator','MEMBER'),rolsuper,rolcreaterole,rolcreatedb,rolbypassrls FROM pg_roles WHERE rolname=session_user")).one()
            if info[0]!=target.database or info[1]<150000 or info[2]!=target.username or info[2]!=info[3] or not info[4] or any(info[5:]):
                raise ValueError('Individual restricted recipe login required')
            if conn.execute(text("SELECT to_regclass('public.pilot_records') IS NOT NULL")).scalar_one():
                raise ValueError('Pilot database forbidden')
            if action=='read':
                result=conn.execute(text('SELECT cloud4.pref_read(:company_id,:form_code)'),params).scalar_one()
            else:
                args={**params,'views':json.dumps(params['views'],ensure_ascii=False)}
                result=conn.execute(text('SELECT cloud4.pref_save(:company_id,:form_code,:expected_revision,CAST(:views AS jsonb))'),args).scalar_one()
            if (not isinstance(result,dict) or set(result)!={'contract','revision','views'} or result['contract']!='diavifin.grid-layouts.v1' or
                type(result['revision']) is not int or not 0<=result['revision']<=2147483646 or validate_views(result['views'])!=result['views']):
                raise ValueError('Invalid SQL response')
        return result
    finally:engine.dispose()


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--recipe-only',action='store_true',required=True)
    s=p.add_subparsers(dest='action',required=True);r=s.add_parser('read');r.add_argument('--company',type=int,required=True)
    w=s.add_parser('save');w.add_argument('--input',type=Path,required=True);a=p.parse_args()
    try:
        load_project_env(ROOT/'.env')
        if a.action=='save':
            if not a.input.is_file() or a.input.stat().st_size>MAX_BYTES:raise ValueError('Invalid recipe file')
            params=parse_save(a.input.read_text(encoding='utf-8'))
        else:params={'company_id':a.company,'form_code':FORM}
        result=execute(a.action,params)
        print(json.dumps({'recipe_only':True,'production_authorized':False,'result':result},ensure_ascii=False));return 0
    except Exception:
        print(json.dumps({'status':'blocked_or_failed','production_authorized':False,'instruction':'Re-read before retry after network error'}));return 2

if __name__=='__main__':raise SystemExit(main())
