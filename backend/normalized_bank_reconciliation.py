"""Synthetic Cloud4 bank reconciliation. No production or HTTP route."""
import argparse
from collections import defaultdict
import json
from pathlib import Path
import re
from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool
from . import cloud_journal as base
from .cloud_config import ROOT, load_project_env
from .normalized_ledger_report import ident, iso, cents
from .normalized_matching import amount, reason

ROLE = 'diavifin_v5_bank_operator'
KEYS = {
    'match': {'company_id','request_id','bank_account_id','bank_transaction_id','journal_line_id','amount','effective_on','reason'},
    'unmatch': {'company_id','request_id','original_request_id','effective_on','reason'},
    'inspect': {'company_id','request_id'},
    'decide': {'company_id','request_id','decision','reason'},
    'report': {'company_id','bank_account_id','fiscal_year_id','as_of'},
}
SQL = {
    'match': 'SELECT cloud4.request_bank_match(:company_id,:request_id,:bank_account_id,:bank_transaction_id,:journal_line_id,:amount,CAST(:effective_on AS date),:reason)',
    'unmatch': 'SELECT cloud4.request_bank_unmatch(:company_id,:request_id,:original_request_id,CAST(:effective_on AS date),:reason)',
    'inspect': 'SELECT cloud4.inspect_bank_match(:company_id,:request_id)',
    'decide': 'SELECT cloud4.decide_bank_match(:company_id,:request_id,:decision,:reason)',
    'report': 'SELECT cloud4.bank_reconciliation_report(:company_id,:bank_account_id,:fiscal_year_id,CAST(:as_of AS date))',
}
RECEIPT={'recipe_only','company_id','request_id','kind','fiscal_year_id','bank_account_id','bank_transaction_id','journal_line_id','amount','effective_on','original_request_id','reason','author_id','submitted_at','state','reviewer_id','decision_reason','decided_at','reconciliation_id'}
ROW={'id','date','label','signed_amount','allocated','residual'}
BANK_ROW=ROW|{'statement_id','value_date','bank_reference','cheque_number'}
BOOK_ROW=ROW|{'entry_id','entry_number','eligibility'}
ALLOCATION={'request_id','reconciliation_id','bank_transaction_id','journal_line_id','amount'}
MONEY={'bank_opening','bank_closing','book_closing','difference','bank_unmatched_net','book_unmatched_net'}
CARRY_MONEY={'book_opening','carry_bank_net','carry_book_net'}
CARRY_FIELDS=CARRY_MONEY|{'source_year_id','opening_entry_id'}
REPORT=KEYS['report']|MONEY|{'recipe_only','currency','fiscal_year_start','account_id','statement_count','bank_lines','book_lines','allocations'}


def request_id(v):
    return isinstance(v,str) and re.fullmatch(r'v5bank_[A-Za-z0-9_-]{1,70}',v) is not None


def parse(raw):
    if not isinstance(raw,str) or len(raw.encode('utf-8'))>4096:raise ValueError('Invalid input size')
    a=json.loads(raw,object_pairs_hook=base.unique_object,parse_constant=base.bad_constant)
    if not isinstance(a,dict) or not isinstance(a.get('action'),str) or a['action'] not in KEYS or set(a)!=KEYS[a['action']]|{'action'}:raise ValueError('Invalid operation fields')
    for k in ('company_id','bank_account_id','bank_transaction_id','journal_line_id','fiscal_year_id'):
        if k in a and not ident(a[k]):raise ValueError('Invalid identity')
    for k in ('request_id','original_request_id'):
        if k in a and not request_id(a[k]):raise ValueError('Invalid request ID')
    for k in ('effective_on','as_of'):
        if k in a:iso(a[k])
    if 'reason' in a and not reason(a['reason']):raise ValueError('Invalid reason')
    if a['action']=='match':amount(a['amount'])
    if a['action']=='unmatch' and a['request_id']==a['original_request_id']:raise ValueError('Distinct request required')
    if a['action']=='decide' and a['decision'] not in ('approve','reject'):raise ValueError('Invalid decision')
    return a


def check_receipt(a,r):
    action=a['action'];replay=action in ('match','unmatch')
    if not isinstance(r,dict) or set(r)!=RECEIPT|({'replayed'} if replay else set()) or r['recipe_only'] is not True:raise ValueError('Invalid bank receipt')
    if not all(ident(r[k]) for k in ('company_id','fiscal_year_id','bank_account_id','bank_transaction_id','journal_line_id','author_id')):raise ValueError('Invalid receipt identity')
    if r['company_id']!=a['company_id'] or r['request_id']!=a['request_id'] or not request_id(r['request_id']) or not reason(r['reason']):raise ValueError('Receipt scope mismatch')
    amount(r['amount']);iso(r['effective_on'])
    if r['kind']=='match':
        if r['original_request_id'] is not None:raise ValueError('Unexpected original request')
    elif r['kind']=='unmatch':
        if not request_id(r['original_request_id']) or r['original_request_id']==r['request_id']:raise ValueError('Invalid original request')
    else:raise ValueError('Invalid receipt kind')
    if not isinstance(r['submitted_at'],str) or not r['submitted_at']:raise ValueError('Missing submission timestamp')
    if r['state']=='submitted':
        if any(r[k] is not None for k in ('reviewer_id','decision_reason','decided_at','reconciliation_id')):raise ValueError('Unexpected decision')
    elif r['state'] in ('approved','rejected'):
        if not ident(r['reviewer_id']) or r['reviewer_id']==r['author_id'] or not reason(r['decision_reason']) or not isinstance(r['decided_at'],str) or not r['decided_at']:raise ValueError('Invalid separate review')
        if r['state']=='approved' and not ident(r['reconciliation_id']) or r['state']=='rejected' and r['reconciliation_id'] is not None:raise ValueError('Invalid allocation identity')
    else:raise ValueError('Invalid state')
    if replay:
        if type(r['replayed']) is not bool or (not r['replayed'] and r['state']!='submitted') or r['kind']!=action:raise ValueError('Unexpected request state')
        if any(r[k]!=a[k] for k in KEYS[action]-{'company_id','request_id'}):raise ValueError('Request material mismatch')
    elif action=='decide':
        if r['state']!=('approved' if a['decision']=='approve' else 'rejected') or r['decision_reason']!=a['reason']:raise ValueError('Decision mismatch')
    return r


def check_report(a,r):
    if not isinstance(r,dict) or set(r) not in (REPORT,REPORT|CARRY_FIELDS) or r['recipe_only'] is not True or r['currency']!='MAD':raise ValueError('Invalid bank report')
    if not all(ident(r[k]) for k in ('company_id','bank_account_id','fiscal_year_id','account_id')) or any(r[k]!=a[k] for k in KEYS['report']):raise ValueError('Report scope mismatch')
    carry=set(r)==REPORT|CARRY_FIELDS
    if carry and (not ident(r['source_year_id']) or not ident(r['opening_entry_id']) or r['source_year_id']==r['fiscal_year_id']):raise ValueError('Invalid opening evidence identity')
    start,end=iso(r['fiscal_year_start']),iso(r['as_of'])
    if start>end or type(r['statement_count']) is not int or not 1<=r['statement_count']<=366:raise ValueError('Invalid statement coverage')
    if any(not isinstance(r[k],list) or len(r[k])>10000 for k in ('bank_lines','book_lines','allocations')):raise ValueError('Invalid report dimensions')
    by_side=[];movement=[];unmatched=[];carried=[];statement_ids=set()
    for key,fields in (('bank_lines',BANK_ROW),('book_lines',BOOK_ROW)):
        rows={};total=0;net=0;carry_total=0
        for l in r[key]:
            if not isinstance(l,dict) or set(l)!=fields or not ident(l['id']) or l['id'] in rows or not isinstance(l['label'],str) or iso(l['date'])>end or (not carry and iso(l['date'])<start):raise ValueError('Invalid or duplicate report line')
            old=iso(l['date'])<start
            if key=='bank_lines':
                if not ident(l['statement_id']) or any(l[k] is not None and not isinstance(l[k],str) for k in ('bank_reference','cheque_number')):raise ValueError('Invalid bank reference')
                if l['value_date'] is not None:iso(l['value_date'])
                if not old:statement_ids.add(l['statement_id'])
            else:
                if not ident(l['entry_id']) or not isinstance(l['entry_number'],str) or l['eligibility'] not in ('eligible','blocked') or (carry and l['entry_id']==r['opening_entry_id']) or (old and l['eligibility']!='eligible'):raise ValueError('Invalid book source')
            signed=cents(l['signed_amount'],True);allocated=cents(l['allocated']);residual=cents(l['residual'])
            if not signed or abs(signed)!=allocated+residual or (key=='book_lines' and l['eligibility']=='blocked' and allocated):raise ValueError('Invalid residual equation')
            rows[l['id']]=(signed,allocated);net+=(1 if signed>0 else -1)*residual
            if old:carry_total+=signed
            else:total+=signed
        by_side.append(rows);movement.append(total);unmatched.append(net);carried.append(carry_total)
    if len(statement_ids)>r['statement_count']:raise ValueError('Statement count inconsistent')
    seen=set();recon=set();bank_sum=defaultdict(int);book_sum=defaultdict(int)
    for x in r['allocations']:
        if not isinstance(x,dict) or set(x)!=ALLOCATION or not request_id(x['request_id']) or x['request_id'] in seen or not ident(x['reconciliation_id']) or x['reconciliation_id'] in recon or not ident(x['bank_transaction_id']) or not ident(x['journal_line_id']):raise ValueError('Invalid allocation identity')
        seen.add(x['request_id']);recon.add(x['reconciliation_id'])
        b,j=x['bank_transaction_id'],x['journal_line_id'];v=amount(x['amount'])
        if b not in by_side[0] or j not in by_side[1] or (by_side[0][b][0]>0)!=(by_side[1][j][0]>0):raise ValueError('Incompatible allocation sides')
        bank_sum[b]+=v;book_sum[j]+=v
    if any(v!=bank_sum[i] for i,(_,v) in by_side[0].items()) or any(v!=book_sum[i] for i,(_,v) in by_side[1].items()):raise ValueError('Allocation detail does not reconcile')
    money={k:cents(r[k],True) for k in MONEY}
    book_open=0; base_diff=money['bank_opening']
    if carry:
        book_open=cents(r['book_opening'],True);base_diff=0
        if carried!=[cents(r['carry_bank_net'],True),cents(r['carry_book_net'],True)] or money['bank_opening']-book_open!=carried[0]-carried[1]:raise ValueError('Prior year carry evidence does not reconcile')
    if money['bank_opening']+movement[0]!=money['bank_closing'] or book_open+movement[1]!=money['book_closing'] or money['bank_closing']-money['book_closing']!=money['difference'] or unmatched!=[money['bank_unmatched_net'],money['book_unmatched_net']] or base_diff+unmatched[0]-unmatched[1]!=money['difference']:raise ValueError('Bank, ledger or residual totals do not reconcile')
    return r


def execute(raw,env=None):
    a=parse(raw);target=base.target_url(env)
    engine=create_engine(target,poolclass=NullPool,hide_parameters=True,connect_args={'connect_timeout':5})
    try:
        with engine.begin() as conn:
            conn.execute(text("SET LOCAL statement_timeout='30s'"));conn.execute(text("SET LOCAL lock_timeout='10s'"))
            info=conn.execute(text("SELECT current_database(),current_setting('server_version_num')::int,session_user,current_user,pg_has_role(session_user,'diavifin_v5_bank_operator','MEMBER'),rolsuper,rolcreaterole,rolcreatedb,rolbypassrls,rolreplication FROM pg_roles WHERE rolname=session_user")).one()
            if info[0]!=target.database or info[1]<150000 or info[2]!=target.username or info[2]!=info[3] or not info[4] or any(info[5:]):raise ValueError('Restricted individual operator required')
            if conn.execute(text("SELECT to_regclass('public.pilot_records') IS NOT NULL")).scalar_one():raise ValueError('Pilot database forbidden')
            r=conn.execute(text(SQL[a['action']]),{k:v for k,v in a.items() if k!='action'}).scalar_one()
            return check_report(a,r) if a['action']=='report' else check_receipt(a,r)
    finally:engine.dispose()


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--recipe-only',action='store_true',required=True);p.add_argument('--input',type=Path,required=True);a=p.parse_args()
    try:
        if not a.input.is_file() or a.input.stat().st_size>4096:raise ValueError('Invalid recipe input')
        load_project_env(ROOT/'.env');r=execute(a.input.read_text(encoding='utf-8'))
        print(json.dumps({'recipe_only':True,'production_authorized':False,'result':r},ensure_ascii=False));return 0
    except Exception:
        print(json.dumps({'status':'blocked_or_failed','production_authorized':False,'instruction':'Inspect bank request before retry; no automatic retry'}));return 2


if __name__=='__main__':raise SystemExit(main())
