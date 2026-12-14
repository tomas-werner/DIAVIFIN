"""Synthetic Cloud4 automatic journal numbering; no production or HTTP route."""
import argparse
from datetime import date
from decimal import Decimal
import json
from pathlib import Path
import re
from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool
from backend import cloud_journal as base
from backend.cloud_config import ROOT, load_project_env

from ..application.numbering_contract import KEYS, parse, check_result

ROLE = 'diavifin_v5_number_operator'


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
