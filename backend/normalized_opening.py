"""Synthetic Cloud4 opening carry-forward workflow. Not a production API."""
import argparse
import json
from pathlib import Path
import re
from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool
from . import cloud_journal as base
from . import normalized_ledger_report as ledger
from .cloud_config import ROOT, load_project_env

ROLE = 'diavifin_v5_opening_operator'
TARGET = {'company_id', 'source_year_id', 'target_year_id', 'journal_id'}
REQUEST = {'company_id', 'request_id'}
FIELDS = {'preview': TARGET, 'request': TARGET | {'request_id','reason'}, 'inspect': REQUEST, 'decide': REQUEST | {'decision','reason'}}
QUERIES = {
    'preview': 'SELECT cloud4.opening_preview(:company_id,:source_year_id,:target_year_id,:journal_id)',
    'request': 'SELECT cloud4.request_opening(:company_id,:request_id,:source_year_id,:target_year_id,:journal_id,:reason)',
    'inspect': 'SELECT cloud4.inspect_opening(:company_id,:request_id)',
    'decide': 'SELECT cloud4.decide_opening(:company_id,:request_id,:decision,:reason)',
}
PLAN_FIELDS=TARGET|{'recipe_only','currency','closure_request_id','period_id','opening_date','total_debit','total_credit','lines'}
LINE_FIELDS={'account_id','account_code','source_line_id','party_id','auxiliary_code','due_date','debit','credit'}
RECEIPT_FIELDS=REQUEST|{'recipe_only','author_id','reason','submitted_at','plan','state','reviewer_id','decision_reason','decided_at','entry_id'}
ident=ledger.ident

def ref(v):
    return isinstance(v,str) and re.fullmatch(r'v5open_[A-Za-z0-9_-]{1,73}',v) is not None

def txt(v,n):
    return isinstance(v,str) and bool(v.strip()) and len(v)<=n and '\0' not in v

def parse(raw):
    if not isinstance(raw,str) or len(raw.encode('utf-8'))>4096:raise ValueError('Invalid input size')
    a=json.loads(raw,object_pairs_hook=base.unique_object,parse_constant=base.bad_constant)
    if not isinstance(a,dict) or not isinstance(a.get('action'),str) or a['action'] not in FIELDS or set(a)!=FIELDS[a['action']]|{'action'}:raise ValueError('Unexpected fields')
    if not all(ident(a[k]) for k in TARGET&set(a)):raise ValueError('Invalid scope')
    if 'source_year_id' in a and a['source_year_id']==a['target_year_id']:raise ValueError('Same fiscal year')
    if 'request_id' in a and not ref(a['request_id']):raise ValueError('Invalid request ID')
    if 'reason' in a and not txt(a['reason'],500):raise ValueError('Invalid reason')
    if 'decision' in a and a['decision'] not in ('approve','reject'):raise ValueError('Invalid decision')
    return a

def check_plan(args,r):
    if not isinstance(r,dict) or set(r)!=PLAN_FIELDS or r['recipe_only'] is not True or r['currency']!='MAD':raise ValueError('Invalid plan')
    if not all(ident(r[k]) for k in TARGET|{'period_id'}) or any(r[k]!=args[k] for k in TARGET&args.keys()) or r['source_year_id']==r['target_year_id']:raise ValueError('Scope mismatch')
    if not isinstance(r['closure_request_id'],str) or not re.fullmatch(r'v5close_[A-Za-z0-9_-]{1,72}',r['closure_request_id']):raise ValueError('Invalid closure source')
    ledger.iso(r['opening_date'])
    if not isinstance(r['lines'],list) or not 2<=len(r['lines'])<=500:raise ValueError('Invalid number of lines')
    previous=None; sources=set(); accounts={}; codes={}; total_d=total_c=0; account_kind={}
    for x in r['lines']:
        if not isinstance(x,dict) or set(x)!=LINE_FIELDS or not ident(x['account_id']) or not isinstance(x['account_code'],str) or not re.fullmatch(r'[1-5][0-9]{3,15}',x['account_code']):raise ValueError('Invalid line scope')
        aid=x['account_id']; source=x['source_line_id']; code=x['account_code']; kind=source is not None
        if (aid in accounts and accounts[aid]!=code) or (code in codes and codes[code]!=aid) or (aid in account_kind and account_kind[aid]!=kind):raise ValueError('Inconsistent account mapping')
        accounts[aid]=code; codes[code]=aid; account_kind[aid]=kind
        if kind:
            if not ident(source) or source in sources or not ident(x['party_id']) or not txt(x['auxiliary_code'],500):raise ValueError('Invalid source lineage')
            sources.add(source)
            if x['due_date'] is not None:ledger.iso(x['due_date'])
        elif any(x[k] is not None for k in ('party_id','auxiliary_code','due_date')):raise ValueError('Invalid general account metadata')
        key=(aid,source if kind else 0)
        if previous is not None and key<=previous:raise ValueError('Unsorted or duplicate line')
        previous=key
        d,c=ledger.cents(x['debit']),ledger.cents(x['credit'])
        if max(d,c)>=10**18 or (d>0)==(c>0):raise ValueError('Invalid posting amounts')
        total_d+=d; total_c+=c
    if len(accounts)<2 or total_d<=0 or total_d!=total_c or total_d!=ledger.cents(r['total_debit']) or total_c!=ledger.cents(r['total_credit']):raise ValueError('Unbalanced opening')
    return r

def check_receipt(args,r):
    if not isinstance(r,dict) or set(r)!=RECEIPT_FIELDS or r['recipe_only'] is not True or not ident(r['company_id']) or not ident(r['author_id']) or not ref(r['request_id']) or not txt(r['reason'],500) or not isinstance(r['submitted_at'],str):raise ValueError('Invalid opening receipt')
    if any(r[k]!=args[k] for k in REQUEST):raise ValueError('Receipt mismatch')
    check_plan({**args,'company_id':r['company_id']},r['plan'])
    if args['action']=='request' and r['reason']!=args['reason']:raise ValueError('Request reason mismatch')
    if r['state']=='submitted':
        if any(r[k] is not None for k in ('reviewer_id','decision_reason','decided_at','entry_id')):raise ValueError('Unexpected decision')
    elif r['state'] in ('approved','rejected'):
        if not ident(r['reviewer_id']) or r['reviewer_id']==r['author_id'] or not txt(r['decision_reason'],500) or not isinstance(r['decided_at'],str):raise ValueError('Invalid review evidence')
        if (r['state']=='approved' and not ident(r['entry_id'])) or (r['state']=='rejected' and r['entry_id'] is not None):raise ValueError('Invalid posting evidence')
    else:raise ValueError('Unexpected state')
    if args['action']=='decide' and (r['state']!=({'approve':'approved','reject':'rejected'}[args['decision']]) or r['decision_reason']!=args['reason']):raise ValueError('Decision mismatch')
    return r

def execute(raw,env=None):
    a=parse(raw); target=base.target_url(env)
    engine=create_engine(target,poolclass=NullPool,hide_parameters=True,connect_args={'connect_timeout':5})
    try:
        with engine.begin() as conn:
            conn.execute(text("SET LOCAL statement_timeout='60s'"));conn.execute(text("SET LOCAL lock_timeout='10s'"))
            info=conn.execute(text("SELECT current_database(),current_setting('server_version_num')::int,session_user,current_user,pg_has_role(session_user,'diavifin_v5_opening_operator','MEMBER'),rolsuper,rolcreaterole,rolcreatedb,rolbypassrls,rolreplication FROM pg_roles WHERE rolname=session_user")).one()
            if info[0]!=target.database or info[1]<150000 or info[2]!=target.username or info[2]!=info[3] or not info[4] or any(info[5:]):raise ValueError('Restricted individual operator required')
            if conn.execute(text("SELECT to_regclass('public.pilot_records') IS NOT NULL")).scalar_one():raise ValueError('Pilot database forbidden')
            r=conn.execute(text(QUERIES[a['action']]),a).scalar_one()
            return check_plan(a,r) if a['action']=='preview' else check_receipt(a,r)
    finally:engine.dispose()

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--recipe-only',action='store_true',required=True);p.add_argument('--input',type=Path,required=True);a=p.parse_args()
    try:
        if not a.input.is_file() or a.input.stat().st_size>4096:raise ValueError('Invalid recipe file')
        load_project_env(ROOT/'.env');r=execute(a.input.read_text(encoding='utf-8'));print(json.dumps(r,ensure_ascii=False));return 0
    except Exception:
        print(json.dumps({'status':'blocked_or_failed','production_authorized':False}));return 2

if __name__=='__main__':raise SystemExit(main())
