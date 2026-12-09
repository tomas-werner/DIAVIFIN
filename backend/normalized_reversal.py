"""Synthetic Cloud4 reversal of a simple approved entry; no production/HTTP route."""
import argparse
from datetime import date
from decimal import Decimal
import json
from pathlib import Path
import re
from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool
from . import cloud_journal as base
from . import normalized_numbered_journal as numbered
from .normalized_ledger_report import ident, iso
from .cloud_config import ROOT, load_project_env

ROLE = 'diavifin_v5_reversal_operator'
KEYS = {'company_id', 'original_entry_id', 'request_id', 'period_id', 'accounting_date', 'reason'}
EXTRA = {'company_id', 'original_entry_id', 'reason', 'original_journal_id', 'original_date', 'original_lines'}


def parse(raw):
    if not isinstance(raw, str) or len(raw.encode('utf-8')) > 4096:
        raise ValueError('Invalid request size')
    obj = json.loads(raw, object_pairs_hook=base.unique_object, parse_constant=base.bad_constant)
    if not isinstance(obj, dict) or set(obj) != KEYS:
        raise ValueError('A reversal is derived server-side; amounts and accounts cannot be provided')
    if not all(ident(obj[k]) for k in ('company_id', 'original_entry_id', 'period_id')):
        raise ValueError('Invalid identity')
    if not isinstance(obj['request_id'], str) or not re.fullmatch(r'v5auto_rev_[A-Za-z0-9_-]{1,69}', obj['request_id']):
        raise ValueError('Invalid reversal request identifier')
    reason = obj['reason']
    if not isinstance(reason, str) or not reason.strip() or len(reason) > 190 or '\0' in reason:
        raise ValueError('Invalid reversal reason')
    obj['accounting_date'] = iso(obj['accounting_date'])
    return obj


def check_result(args, result):
    if not isinstance(result, dict) or not EXTRA <= set(result):
        raise ValueError('Invalid reversal receipt')
    if any(not ident(result[k]) for k in ('company_id','original_entry_id','original_journal_id')):
        raise ValueError('Invalid original scope')
    if any(result[k] != args[k] for k in ('company_id','original_entry_id','reason')):
        raise ValueError('Original identity or reason mismatch')
    if iso(result['original_date']) > args['accounting_date']:
        raise ValueError('Reversal predates original')
    original = json.loads(base.parse_lines(result['original_lines']), parse_float=Decimal)
    inverse = [{**l, 'debit':l['credit'], 'credit':l['debit']} for l in original]
    expected = dict(company_id=args['company_id'], request_id=args['request_id'], journal_id=result['original_journal_id'],
        period_id=args['period_id'], accounting_date=args['accounting_date'],
        label=f"Contrepassation #{args['original_entry_id']} : {args['reason']}", lines=base.parse_lines(inverse))
    rest = {k:v for k,v in result.items() if k not in EXTRA}
    numbered.check_result(expected, rest)
    if rest['entry_id'] == args['original_entry_id']:
        raise ValueError('Reversal must be a distinct entry')
    return result


def execute(raw, env=None):
    args = parse(raw)
    target = base.target_url(env)
    engine = create_engine(target, poolclass=NullPool, hide_parameters=True, connect_args={'connect_timeout':5},
                           json_deserializer=lambda v:json.loads(v,parse_float=Decimal))
    try:
        with engine.begin() as conn:
            conn.execute(text("SET LOCAL statement_timeout='30s'"))
            conn.execute(text("SET LOCAL lock_timeout='10s'"))
            info = conn.execute(text("SELECT current_database(),current_setting('server_version_num')::int,session_user,current_user,pg_has_role(session_user,'diavifin_v5_reversal_operator','MEMBER'),rolsuper,rolcreaterole,rolcreatedb,rolbypassrls,rolreplication FROM pg_roles WHERE rolname=session_user")).one()
            if info[0]!=target.database or info[1]<150000 or info[2]!=target.username or info[2]!=info[3] or not info[4] or any(info[5:]):
                raise ValueError('Restricted individual operator required')
            if conn.execute(text("SELECT to_regclass('public.pilot_records') IS NOT NULL")).scalar_one():
                raise ValueError('Pilot database forbidden')
            result = conn.execute(text('SELECT cloud4.submit_reversal(:company_id,:original_entry_id,:request_id,:period_id,:accounting_date,:reason)'),args).scalar_one()
            return check_result(args,result)
    finally:
        engine.dispose()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--recipe-only', action='store_true', required=True)
    p.add_argument('--input', type=Path, required=True)
    a = p.parse_args()
    try:
        if not a.input.is_file() or a.input.stat().st_size>4096:
            raise ValueError('Invalid recipe file')
        load_project_env(ROOT/'.env')
        result=execute(a.input.read_text(encoding='utf-8'))
        print(json.dumps({'recipe_only':True,'production_authorized':False,'result':result},ensure_ascii=False,default=str))
        return 0
    except Exception:
        print(json.dumps({'status':'blocked_or_failed','production_authorized':False,'instruction':'Inspect the exact original and request before retry; no automatic retry'}))
        return 2


if __name__=='__main__':
    raise SystemExit(main())
