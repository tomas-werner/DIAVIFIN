"""Synthetic Cloud4 normalized ledger and balance; no production/HTTP route."""
import argparse
from datetime import date
import json
from pathlib import Path
import re
from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool
from backend import cloud_journal as base
from backend.cloud_config import ROOT, load_project_env

from ..application.ledger_contract import FIELDS, AMOUNTS, B_FIELDS, L_FIELDS, ident, iso, parse, cents, check_result, monthly_balance

ROLE='diavifin_v5_ledger_reader'


def execute(raw,env=None,opening_columns=False, *, monthly=False):
    args=parse(raw);target=base.target_url(env)
    engine=create_engine(target,poolclass=NullPool,hide_parameters=True,connect_args={'connect_timeout':5})
    try:
        with engine.begin() as conn:
            conn.execute(text("SET LOCAL statement_timeout='30s'"));conn.execute(text("SET LOCAL lock_timeout='10s'"))
            info=conn.execute(text("SELECT current_database(),current_setting('server_version_num')::int,session_user,current_user,pg_has_role(session_user,'diavifin_v5_ledger_reader','MEMBER'),rolsuper,rolcreaterole,rolcreatedb,rolbypassrls,rolreplication FROM pg_roles WHERE rolname=session_user")).one()
            if info[0]!=target.database or info[1]<150000 or info[2]!=target.username or info[2]!=info[3] or not info[4] or any(info[5:]):raise ValueError('Restricted individual reader required')
            if conn.execute(text("SELECT to_regclass('public.pilot_records') IS NOT NULL")).scalar_one():raise ValueError('Pilot database forbidden')
            query='SELECT cloud4.ledger_report_opening(:company_id,:fiscal_year_id,CAST(:start_date AS date),CAST(:end_date AS date))' if opening_columns else 'SELECT cloud4.ledger_report(:company_id,:fiscal_year_id,CAST(:start_date AS date),CAST(:end_date AS date))'
            result=conn.execute(text(query),args).scalar_one()
            if monthly:
                return dict(monthly_balance(args, result), opening_columns=opening_columns)
            return check_result(args,result)
    finally:engine.dispose()


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--recipe-only',action='store_true',required=True);p.add_argument('--input',type=Path,required=True);p.add_argument('--opening-columns',action='store_true',help='Use approved opening reclassification from continuity recipe')
    p.add_argument('--monthly-balance', action='store_true',
                   help='Split a single verified report into monthly balances (1–12 calendar months)')
    a=p.parse_args()
    try:
        if not a.input.is_file() or a.input.stat().st_size>4096:raise ValueError('Invalid recipe file')
        load_project_env(ROOT/'.env');r=execute(a.input.read_text(encoding='utf-8'),opening_columns=a.opening_columns, monthly=a.monthly_balance)
        print(json.dumps(r,ensure_ascii=False));return 0
    except Exception:
        print(json.dumps({'status':'blocked_or_failed','production_authorized':False}));return 2


if __name__=='__main__':raise SystemExit(main())
