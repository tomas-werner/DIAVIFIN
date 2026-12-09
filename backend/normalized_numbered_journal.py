"""Synthetic Cloud4 automatic journal numbering; no production or HTTP route."""
import argparse
from datetime import date
from decimal import Decimal
import json
from pathlib import Path
import re
from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool
from . import cloud_journal as base
from .cloud_config import ROOT, load_project_env

ROLE = 'diavifin_v5_number_operator'
KEYS = {'company_id','request_id','journal_id','period_id','accounting_date','label','lines'}


def parse(raw):
    if not isinstance(raw,str) or len(raw.encode('utf-8'))>512_000:
        raise ValueError('Invalid input size')
    obj=json.loads(raw,parse_float=Decimal,object_pairs_hook=base.unique_object,parse_constant=base.bad_constant)
    if not isinstance(obj,dict) or set(obj)!=KEYS:
        raise ValueError('Automatic numbering does not accept a supplied number')
    args=base.validate_submission({**obj,'entry_number':'AUTO'})
    del args['entry_number']
    if not re.fullmatch(r'v5auto_[A-Za-z0-9_-]{1,73}',args['request_id']):raise ValueError('Use a v5auto_ request identifier')
    if not date(1900,1,1)<=args['accounting_date']<=date(2199,12,31):raise ValueError('Invalid accounting date')
    return args


def check_result(args,result):
    if not isinstance(result,dict) or set(result)!={'entry_id','request_id','entry_number','version','state','replayed','payload','recipe_only'}:
        raise ValueError('Invalid receipt structure')
    number=result['entry_number']
    if not isinstance(number,str) or not re.fullmatch(r'V5A-[0-9]{12}',number) or number.endswith('-000000000000'):
        raise ValueError('Invalid allocated number')
    if type(result['entry_id']) is not int or not 1<=result['entry_id']<10**18 or type(result['version']) is not int or not 1<=result['version']<2**31:
        raise ValueError('Invalid entry identity or version')
    if result['request_id']!=args['request_id'] or result['recipe_only'] is not True or type(result['replayed']) is not bool or result['state'] not in ('submitted','approved','rejected'):
        raise ValueError('Invalid receipt state')
    if not result['replayed'] and (result['state']!='submitted' or result['version']!=1):raise ValueError('Unexpected new entry state')
    p=result['payload']
    if not isinstance(p,dict) or set(p)!={'journal_id','period_id','accounting_date','entry_number','label','lines'}:
        raise ValueError('Invalid readback payload')
    if any(type(p[k]) is not int or p[k]!=args[k] for k in ('journal_id','period_id')) or p['accounting_date']!=args['accounting_date'].isoformat() or p['entry_number']!=number or p['label']!=args['label']:
        raise ValueError('Mismatching entry readback')
    if json.loads(base.parse_lines(p['lines']),parse_float=Decimal)!=json.loads(args['lines'],parse_float=Decimal):raise ValueError('Mismatching line readback')
    return result


def execute(raw,env=None):
    args=parse(raw)
    target=base.target_url(env)
    engine=create_engine(target,poolclass=NullPool,hide_parameters=True,connect_args={'connect_timeout':5},json_deserializer=lambda v:json.loads(v,parse_float=Decimal))
    try:
        with engine.begin() as conn:
            conn.execute(text("SET LOCAL statement_timeout='30s'"));conn.execute(text("SET LOCAL lock_timeout='10s'"))
            info=conn.execute(text("SELECT current_database(),current_setting('server_version_num')::int,session_user,current_user,pg_has_role(session_user,'diavifin_v5_number_operator','MEMBER'),rolsuper,rolcreaterole,rolcreatedb,rolbypassrls,rolreplication FROM pg_roles WHERE rolname=session_user")).one()
            if info[0]!=target.database or info[1]<150000 or info[2]!=target.username or info[2]!=info[3] or not info[4] or any(info[5:]):raise ValueError('Restricted individual operator required')
            if conn.execute(text("SELECT to_regclass('public.pilot_records') IS NOT NULL")).scalar_one():raise ValueError('Pilot database forbidden')
            result=conn.execute(text('SELECT cloud4.submit_numbered(:company_id,:request_id,:journal_id,:period_id,:accounting_date,:label,CAST(:lines AS jsonb))'),args).scalar_one()
            return check_result(args,result)
    finally:engine.dispose()


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--recipe-only',action='store_true',required=True);p.add_argument('--input',type=Path,required=True);a=p.parse_args()
    try:
        if not a.input.is_file() or a.input.stat().st_size>512_000:raise ValueError('Invalid recipe file')
        load_project_env(ROOT/'.env');result=execute(a.input.read_text(encoding='utf-8'))
        print(json.dumps({'recipe_only':True,'production_authorized':False,'result':result},ensure_ascii=False,default=str));return 0
    except Exception:
        print(json.dumps({'status':'blocked_or_failed','production_authorized':False,'instruction':'Inspect the exact request before retry; no automatic retry or production use'}));return 2


if __name__=='__main__':raise SystemExit(main())
