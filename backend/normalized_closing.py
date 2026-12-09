"""Synthetic Cloud4 closing workflow. Not a production API."""
import argparse
import json
from pathlib import Path
import re
from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool
from . import cloud_journal as base
from . import normalized_ledger_report as ledger
from . import normalized_matching as matching
from . import normalized_bank_reconciliation as bank
from .cloud_config import ROOT, load_project_env

ROLE='diavifin_v5_close_operator'
TARGET={'company_id','fiscal_year_id','period_id'}
REQUEST={'company_id','request_id'}
FIELDS={'preview':TARGET,'request':TARGET|{'request_id','reason','evidence_ref'},'inspect':REQUEST,'decide':REQUEST|{'decision','reason'}}
QUERIES={'preview':'SELECT cloud4.closing_preview(:company_id,:fiscal_year_id,:period_id)',
         'request':'SELECT cloud4.request_closing(:company_id,:request_id,:fiscal_year_id,:period_id,:reason,:evidence_ref)',
         'inspect':'SELECT cloud4.inspect_closing(:company_id,:request_id)',
         'decide':'SELECT cloud4.decide_closing(:company_id,:request_id,:decision,:reason)'}


def ident(v):return ledger.ident(v)
def ref(v):return isinstance(v,str) and re.fullmatch(r'v5close_[A-Za-z0-9_-]{1,72}',v) is not None
def txt(v,n):return isinstance(v,str) and 1<=len(v.strip()) and len(v)<=n and '\0' not in v


def parse(raw):
    if not isinstance(raw,str) or len(raw.encode('utf-8'))>4096:raise ValueError('Invalid input size')
    a=json.loads(raw,object_pairs_hook=base.unique_object,parse_constant=base.bad_constant)
    if not isinstance(a,dict) or not isinstance(a.get('action'),str) or a['action'] not in FIELDS or set(a)!=FIELDS[a['action']]|{'action'}:raise ValueError('Unexpected fields')
    if not ident(a['company_id']) or ('fiscal_year_id' in a and not ident(a['fiscal_year_id'])) or ('period_id' in a and a['period_id'] is not None and not ident(a['period_id'])):raise ValueError('Invalid scope')
    if 'request_id' in a and not ref(a['request_id']):raise ValueError('Invalid request ID')
    if 'reason' in a and not txt(a['reason'],500) or 'evidence_ref' in a and not txt(a['evidence_ref'],240):raise ValueError('Invalid evidence')
    if 'decision' in a and a['decision'] not in ('approve','reject'):raise ValueError('Invalid decision')
    return a


def check_snapshot(args,r):
    keys=TARGET|{'recipe_only','kind','start_date','end_date','currency','ledger','aging','banks','prior_months','manual_review_required'}
    if not isinstance(r,dict) or set(r)!=keys or r['recipe_only'] is not True or r['manual_review_required'] is not True or r['currency']!='MAD':raise ValueError('Unexpected snapshot')
    if any(r[k]!=args[k] for k in TARGET) or not ident(r['company_id']) or not ident(r['fiscal_year_id']) or (r['period_id'] is not None and not ident(r['period_id'])):raise ValueError('Target mismatch')
    if r['kind']!=('year' if r['period_id'] is None else 'month') or ledger.iso(r['start_date'])>ledger.iso(r['end_date']):raise ValueError('Invalid cutoff')
    l=r['ledger'];scope={'company_id':r['company_id'],'fiscal_year_id':r['fiscal_year_id']}
    if not isinstance(l,dict) or ledger.iso(l.get('fiscal_year_start'))>ledger.iso(r['start_date']) or l.get('start_date')!=l.get('fiscal_year_start') or (r['kind']=='year' and r['start_date']!=l['start_date']):raise ValueError('Wrong year to date ledger')
    ledger.check_result({**scope,'start_date':l['start_date'],'end_date':r['end_date']},l)
    matching.check_aging({**scope,'as_of':r['end_date']},r['aging'])
    if r['aging']['fiscal_year_start']!=l['start_date']:raise ValueError('Aging calendar mismatch')
    by={x['account_id']:x for x in l['balance']}
    for x in r['aging']['book_balance']:
        if x['account_id'] not in by or any(x[k]!=by[x['account_id']][k] for k in ('closing_debit','closing_credit')):raise ValueError('Aging/ledger balance mismatch')
    if not isinstance(r['banks'],list) or len(r['banks'])>30:raise ValueError('Invalid bank scope')
    bankids=set();accounts=set()
    for b in r['banks']:
        if not isinstance(b,dict) or not ident(b.get('bank_account_id')) or b['bank_account_id'] in bankids or b.get('account_id') in accounts:raise ValueError('Duplicate bank or account')
        bank.check_report({**scope,'bank_account_id':b['bank_account_id'],'as_of':r['end_date']},b)
        account=by.get(b['account_id'])
        if not account or b['fiscal_year_start']!=l['start_date'] or ledger.cents(b['book_closing'],True)!=ledger.cents(account['closing_debit'])-ledger.cents(account['closing_credit']):raise ValueError('Bank/ledger mismatch')
        bankids.add(b['bank_account_id']);accounts.add(b['account_id'])
    if not isinstance(r['prior_months'],list) or len(r['prior_months'])>24:raise ValueError('Invalid closure history')
    periods=set();requests=set()
    for p in r['prior_months']:
        if not isinstance(p,dict) or set(p)!={'period_id','request_id','reviewer_id'} or not ident(p['period_id']) or not ident(p['reviewer_id']) or not ref(p['request_id']) or p['period_id'] in periods or p['request_id'] in requests or p['period_id']==r['period_id']:raise ValueError('Invalid prior approval')
        periods.add(p['period_id']);requests.add(p['request_id'])
    if r['kind']=='year' and not periods:raise ValueError('Missing monthly approvals')
    return r


def check_receipt(args,r):
    keys=TARGET|REQUEST|{'recipe_only','reason','evidence_ref','author_id','submitted_at','snapshot','state','reviewer_id','decision_reason','decided_at'}
    if not isinstance(r,dict) or set(r)!=keys or r['recipe_only'] is not True or not ident(r['author_id']) or not ref(r['request_id']) or not txt(r['reason'],500) or not txt(r['evidence_ref'],240) or not isinstance(r['submitted_at'],str):raise ValueError('Invalid receipt')
    for k in REQUEST|(TARGET|{'evidence_ref','reason'} if args['action']=='request' else set()):
        if r[k]!=args[k]:raise ValueError('Receipt mismatch')
    check_snapshot(r,r['snapshot'])
    if r['state']=='submitted':
        if any(r[k] is not None for k in ('reviewer_id','decision_reason','decided_at')):raise ValueError('Unexpected decision')
    elif r['state'] in ('approved','rejected'):
        if not ident(r['reviewer_id']) or r['author_id']==r['reviewer_id'] or not txt(r['decision_reason'],500) or not isinstance(r['decided_at'],str):raise ValueError('Invalid decision evidence')
    else:raise ValueError('Unknown state')
    if args['action']=='decide' and (r['state']!=({'approve':'approved','reject':'rejected'}[args['decision']]) or r['decision_reason']!=args['reason']):raise ValueError('Decision mismatch')
    return r


def execute(raw,env=None):
    a=parse(raw);target=base.target_url(env)
    engine=create_engine(target,poolclass=NullPool,hide_parameters=True,connect_args={'connect_timeout':5})
    try:
        with engine.begin() as conn:
            conn.execute(text("SET LOCAL statement_timeout='60s'"));conn.execute(text("SET LOCAL lock_timeout='10s'"))
            info=conn.execute(text("SELECT current_database(),current_setting('server_version_num')::int,session_user,current_user,pg_has_role(session_user,'diavifin_v5_close_operator','MEMBER'),rolsuper,rolcreaterole,rolcreatedb,rolbypassrls,rolreplication FROM pg_roles WHERE rolname=session_user")).one()
            if info[0]!=target.database or info[1]<150000 or info[2]!=target.username or info[2]!=info[3] or not info[4] or any(info[5:]):raise ValueError('Restricted individual operator required')
            if conn.execute(text("SELECT to_regclass('public.pilot_records') IS NOT NULL")).scalar_one():raise ValueError('Pilot database forbidden')
            r=conn.execute(text(QUERIES[a['action']]),a).scalar_one()
            return check_snapshot(a,r) if a['action']=='preview' else check_receipt(a,r)
    finally:engine.dispose()


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--recipe-only',action='store_true',required=True);p.add_argument('--input',type=Path,required=True);a=p.parse_args()
    try:
        if not a.input.is_file() or a.input.stat().st_size>4096:raise ValueError('Invalid recipe file')
        load_project_env(ROOT/'.env');r=execute(a.input.read_text(encoding='utf-8'));print(json.dumps(r,ensure_ascii=False));return 0
    except Exception:
        print(json.dumps({'status':'blocked_or_failed','production_authorized':False}));return 2


if __name__=='__main__':raise SystemExit(main())
