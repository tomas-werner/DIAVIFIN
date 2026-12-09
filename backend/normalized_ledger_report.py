"""Synthetic Cloud4 normalized ledger and balance; no production/HTTP route."""
import argparse
from datetime import date
import json
from pathlib import Path
import re
from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool
from . import cloud_journal as base
from .cloud_config import ROOT, load_project_env

ROLE='diavifin_v5_ledger_reader'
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


def execute(raw,env=None,opening_columns=False):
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
            return check_result(args,result)
    finally:engine.dispose()


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--recipe-only',action='store_true',required=True);p.add_argument('--input',type=Path,required=True);p.add_argument('--opening-columns',action='store_true',help='Use approved opening reclassification from continuity recipe');a=p.parse_args()
    try:
        if not a.input.is_file() or a.input.stat().st_size>4096:raise ValueError('Invalid recipe file')
        load_project_env(ROOT/'.env');r=execute(a.input.read_text(encoding='utf-8'),opening_columns=a.opening_columns)
        print(json.dumps(r,ensure_ascii=False));return 0
    except Exception:
        print(json.dumps({'status':'blocked_or_failed','production_authorized':False}));return 2


if __name__=='__main__':raise SystemExit(main())
