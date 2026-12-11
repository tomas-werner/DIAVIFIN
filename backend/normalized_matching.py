"""Synthetic Cloud4 matching / unmatching and aging, no production or HTTP route."""
import argparse
from collections import defaultdict
from contextlib import contextmanager
import json
from pathlib import Path
import re
from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool
from . import cloud_journal as base
from .cloud_config import ROOT, load_project_env
from .normalized_ledger_report import ident, iso, cents

ROLE = 'diavifin_v5_matching_operator'
KEYS = {
    'match': {'company_id','request_id','debit_line_id','credit_line_id','amount','effective_on','reason'},
    'unmatch': {'company_id','request_id','original_request_id','effective_on','reason'},
    'inspect': {'company_id','request_id'},
    'decide': {'company_id','request_id','decision','reason'},
    'aging': {'company_id','fiscal_year_id','as_of'},
}
SQL = {
    'match': 'SELECT cloud4.request_match(:company_id,:request_id,:debit_line_id,:credit_line_id,:amount,CAST(:effective_on AS date),:reason)',
    'unmatch': 'SELECT cloud4.request_unmatch(:company_id,:request_id,:original_request_id,CAST(:effective_on AS date),:reason)',
    'inspect': 'SELECT cloud4.inspect_match(:company_id,:request_id)',
    'decide': 'SELECT cloud4.decide_match(:company_id,:request_id,:decision,:reason)',
    'aging': 'SELECT cloud4.aging_report(:company_id,:fiscal_year_id,CAST(:as_of AS date))',
}
RECEIPT = {'recipe_only','company_id','request_id','kind','fiscal_year_id','account_id','party_id','debit_line_id','credit_line_id','amount','effective_on','original_request_id','reason','author_id','submitted_at','state','reviewer_id','decision_reason','decided_at'}
ROW = {'line_id','entry_id','account_id','account_code','party_type','party_id','auxiliary_code','accounting_date','due_date','debit','credit','allocated','residual','eligibility','bucket'}
GROUP = ('account_id','party_id','auxiliary_code','party_type','bucket')
BLOCKED = {'legacy_matching','foreign_currency','missing_or_unvalidated_party','inactive_or_unvalidated_account','reversal_linked'}


def request_id(v):
    return isinstance(v,str) and re.fullmatch(r'v5match_[A-Za-z0-9_-]{1,70}',v) is not None


def reason(v):
    return isinstance(v,str) and 1<=len(v)<=190 and bool(v.strip()) and '\0' not in v


def amount(v):
    if not isinstance(v,str) or not re.fullmatch(r'(?:0|[1-9][0-9]{0,15})\.[0-9]{2}',v) or cents(v)<=0:
        raise ValueError('Positive exact MAD amount required')
    return cents(v)


def parse(raw):
    if not isinstance(raw,str) or len(raw.encode('utf-8'))>4096:
        raise ValueError('Invalid input size')
    a=json.loads(raw,object_pairs_hook=base.unique_object,parse_constant=base.bad_constant)
    if not isinstance(a,dict) or not isinstance(a.get('action'),str) or a['action'] not in KEYS or set(a)!=KEYS[a['action']]|{'action'}:
        raise ValueError('Invalid operation fields')
    for k in ('company_id','debit_line_id','credit_line_id','fiscal_year_id'):
        if k in a and not ident(a[k]):raise ValueError('Invalid identity')
    for k in ('request_id','original_request_id'):
        if k in a and not request_id(a[k]):raise ValueError('Invalid request ID')
    for k in ('effective_on','as_of'):
        if k in a:iso(a[k])
    if 'reason' in a and not reason(a['reason']):raise ValueError('Invalid reason')
    if a['action']=='match':
        amount(a['amount'])
        if a['debit_line_id']==a['credit_line_id']:raise ValueError('Matching requires distinct lines')
    if a['action']=='unmatch' and a['request_id']==a['original_request_id']:raise ValueError('Distinct request required')
    if a['action']=='decide' and a['decision'] not in ('approve','reject'):raise ValueError('Invalid decision')
    return a


MAX_BATCH=10
MAX_BATCH_BYTES=16384
BATCH_ACTIONS=frozenset(('match','unmatch','decide'))


def parse_batch(raw):
    """One company, homogeneous actions, ordered requests; never infer a match."""
    if not isinstance(raw,str) or len(raw.encode('utf-8'))>MAX_BATCH_BYTES:
        raise ValueError('Invalid batch size')
    wrapper=json.loads(raw,object_pairs_hook=base.unique_object,parse_constant=base.bad_constant)
    if not isinstance(wrapper,dict) or set(wrapper)!={'operations'}:
        raise ValueError('Invalid batch fields')
    items=wrapper['operations']
    if not isinstance(items,list) or not 2<=len(items)<=MAX_BATCH:
        raise ValueError('Batch requires 2 to 10 operations')
    actions=[parse(json.dumps(a,ensure_ascii=False,allow_nan=False)) for a in items]
    if actions[0]['action'] not in BATCH_ACTIONS or len({a['action'] for a in actions})!=1:
        raise ValueError('Mixed or unsupported batch action')
    if len({a['company_id'] for a in actions})!=1:
        raise ValueError('Batch must be company scoped')
    if len({a['request_id'] for a in actions})!=len(actions):
        raise ValueError('Duplicate batch request')
    if actions[0]['action']=='unmatch' and len({a['original_request_id'] for a in actions})!=len(actions):
        raise ValueError('Duplicate original match')
    if actions[0]['action']=='decide' and len({a['decision'] for a in actions})!=1:
        raise ValueError('Mixed batch decisions')
    dates=[a['effective_on'] for a in actions if 'effective_on' in a]
    if dates!=sorted(dates):
        raise ValueError('Batch effective dates must be ordered')
    return actions


def check_receipt(a,r):
    action=a['action']
    replay=action in ('match','unmatch')
    if not isinstance(r,dict) or set(r)!=RECEIPT|({'replayed'} if replay else set()) or r['recipe_only'] is not True:
        raise ValueError('Invalid matching receipt')
    if not all(ident(r[k]) for k in ('company_id','fiscal_year_id','account_id','party_id','debit_line_id','credit_line_id','author_id')) or r['debit_line_id']==r['credit_line_id']:
        raise ValueError('Invalid receipt identity')
    if r['company_id']!=a['company_id'] or r['request_id']!=a['request_id'] or not request_id(r['request_id']) or not reason(r['reason']):raise ValueError('Receipt scope mismatch')
    amount(r['amount']);iso(r['effective_on'])
    if r['kind']=='match':
        if r['original_request_id'] is not None:raise ValueError('Unexpected original request')
    elif r['kind']=='unmatch':
        if not request_id(r['original_request_id']) or r['original_request_id']==r['request_id']:raise ValueError('Invalid original request')
    else:raise ValueError('Invalid receipt kind')
    if not isinstance(r['submitted_at'],str) or not r['submitted_at']:raise ValueError('Missing submission timestamp')
    if r['state']=='submitted':
        if any(r[k] is not None for k in ('reviewer_id','decision_reason','decided_at')):raise ValueError('Unexpected decision')
    elif r['state'] in ('approved','rejected'):
        if not ident(r['reviewer_id']) or r['reviewer_id']==r['author_id'] or not reason(r['decision_reason']) or not isinstance(r['decided_at'],str) or not r['decided_at']:raise ValueError('Invalid separate review')
    else:raise ValueError('Invalid state')
    if replay:
        if type(r['replayed']) is not bool or (not r['replayed'] and r['state']!='submitted') or r['kind']!=action:raise ValueError('Unexpected request state')
        fields=KEYS[action]-{'company_id','request_id'}
        if any(r[k]!=a[k] for k in fields):raise ValueError('Request material mismatch')
    elif action=='decide':
        if r['state']!=('approved' if a['decision']=='approve' else 'rejected') or r['decision_reason']!=a['reason']:raise ValueError('Decision mismatch')
    return r


def bucket_for(row,as_of,residual):
    if row['eligibility']!='eligible':return 'blocked'
    if residual==0:return 'settled'
    if (row['party_type']=='customer' and cents(row['credit'])>0) or (row['party_type']=='supplier' and cents(row['debit'])>0):return 'opposite_side'
    if row['due_date'] is None:return 'unknown_due'
    days=(iso(as_of)-iso(row['due_date'])).days
    return 'not_due' if days<=0 else '1_30' if days<=30 else '31_60' if days<=60 else '61_90' if days<=90 else 'over_90'


def check_aging(a,r):
    fields={'recipe_only','company_id','fiscal_year_id','as_of','fiscal_year_start','currency','coverage_complete','lines','summary','book_balance'}
    if not isinstance(r,dict) or set(r)!=fields or r['recipe_only'] is not True or r['currency']!='MAD' or type(r['coverage_complete']) is not bool:
        raise ValueError('Invalid aging report')
    if not ident(r['company_id']) or not ident(r['fiscal_year_id']) or any(r[k]!=a[k] for k in KEYS['aging']) or iso(r['fiscal_year_start'])>iso(r['as_of']):raise ValueError('Aging scope mismatch')
    if any(not isinstance(r[k],list) or len(r[k])>10000 for k in ('lines','summary','book_balance')):raise ValueError('Invalid report dimensions')
    seen=set();groups=defaultdict(lambda:[0,0]);nets=defaultdict(int);alloc=defaultdict(lambda:[0,0]);complete=True;account_types={}
    for l in r['lines']:
        if not isinstance(l,dict) or set(l)!=ROW or not all(ident(l[k]) for k in ('line_id','entry_id','account_id')) or l['line_id'] in seen or not isinstance(l['account_code'],str) or l['party_type'] not in ('customer','supplier'):
            raise ValueError('Invalid aging line')
        seen.add(l['line_id'])
        if account_types.setdefault(l['account_id'],(l['account_code'],l['party_type']))!=(l['account_code'],l['party_type']):raise ValueError('Inconsistent account classification')
        if (l['party_id'] is not None and not ident(l['party_id'])) or (l['auxiliary_code'] is not None and not isinstance(l['auxiliary_code'],str)):
            raise ValueError('Invalid auxiliary identity')
        if not iso(r['fiscal_year_start'])<=iso(l['accounting_date'])<=iso(r['as_of']):raise ValueError('Line outside report period')
        if l['due_date'] is not None:iso(l['due_date'])
        d,c,m,v=(cents(l[k]) for k in ('debit','credit','allocated','residual'))
        if (d>0)==(c>0) or abs(d-c)!=m+v:raise ValueError('Invalid residual equation')
        if l['eligibility']=='eligible':
            if not ident(l['party_id']) or not l['auxiliary_code'] or not l['auxiliary_code'].strip():raise ValueError('Missing eligible auxiliary')
        elif l['eligibility'] not in BLOCKED or m:raise ValueError('Invalid blocked line')
        if l['bucket']!=bucket_for(l,r['as_of'],v):raise ValueError('Incorrect aging bucket')
        complete=complete and l['eligibility']=='eligible' and l['bucket']!='unknown_due'
        key=tuple(l[k] for k in GROUP);side=0 if d else 1
        groups[key][side]+=v;nets[l['account_id']]+=v if d else -v
        alloc[(l['account_id'],l['party_id'],l['auxiliary_code'])][side]+=m
    if r['coverage_complete']!=complete or any(d!=c for d,c in alloc.values()):raise ValueError('Coverage or allocation symmetry mismatch')
    actual={}
    for g in r['summary']:
        if not isinstance(g,dict) or set(g)!=set(GROUP)|{'residual_debit','residual_credit'} or not ident(g['account_id']) or (g['party_id'] is not None and not ident(g['party_id'])):raise ValueError('Invalid aging summary')
        if g['auxiliary_code'] is not None and not isinstance(g['auxiliary_code'],str):raise ValueError('Invalid summary auxiliary')
        if g['party_type'] not in ('customer','supplier') or not isinstance(g['bucket'],str):raise ValueError('Invalid summary classification')
        k=tuple(g[x] for x in GROUP)
        if k in actual:raise ValueError('Duplicate aging group')
        actual[k]=[cents(g['residual_debit']),cents(g['residual_credit'])]
    if dict(groups)!=actual:raise ValueError('Summary does not reconcile to detail')
    book={}
    for b in r['book_balance']:
        if not isinstance(b,dict) or set(b)!={'account_id','closing_debit','closing_credit'} or not ident(b['account_id']) or b['account_id'] in book:raise ValueError('Invalid book balance')
        d,c=cents(b['closing_debit']),cents(b['closing_credit'])
        if d and c:raise ValueError('Invalid book sides')
        book[b['account_id']]=d-c
    if not set(nets)<=set(book) or any(v!=nets.get(k,0) for k,v in book.items()):raise ValueError('Aging/general ledger reconciliation failed')
    return r


def cash_exposure(a,report):
    """Dated gross trade exposures from a checked normalized aging report.

    A known due date is a contractual/accounting maturity, not a forecast
    payment date. Keep overdue, due today and future maturities distinct.
    Never net advances, unknown dates or blocked items with dated exposures.
    """
    if a.get('action')!='aging':raise ValueError('Aging request required')
    check_aging(a,report)
    cutoff=iso(a['as_of'])
    categories=('overdue','due_today','future_due','unknown_due','opposite_side','blocked','settled')
    totals={(p,k):[0,0,0] for p in ('customer','supplier') for k in categories}
    schedule=defaultdict(lambda:[0,0])
    lines=[]
    def money(v):
        return str(v//100)+'.'+str(v%100).zfill(2)
    for row in report['lines']:
        debit,credit,residual=(cents(row[k]) for k in ('debit','credit','residual'))
        party=row['party_type'];bucket=row['bucket']
        direction='incoming' if party=='customer' else 'outgoing'
        if bucket in ('blocked','settled','opposite_side','unknown_due'):
            kind=bucket
        else:
            due=iso(row['due_date'])
            kind='overdue' if due<cutoff else 'due_today' if due==cutoff else 'future_due'
            v=schedule[direction,row['due_date'],kind]
            v[0]+=residual;v[1]+=1
        v=totals[party,kind];v[0 if debit else 1]+=residual;v[2]+=1
        lines.append(dict(line_id=row['line_id'],account_id=row['account_id'],
            party_id=row['party_id'],party_type=party,due_date=row['due_date'],
            residual_debit=money(residual if debit else 0),
            residual_credit=money(residual if credit else 0),category=kind,
            dated_exposure=kind in ('overdue','due_today','future_due'),
            eligibility=row['eligibility']))
    summary=[dict(party_type=p,category=k,residual_debit=money(v[0]),
        residual_credit=money(v[1]),line_count=v[2]) for (p,k),v in totals.items()]
    dates=[dict(direction=d,due_date=day,category=k,residual_amount=money(v[0]),
        line_count=v[1]) for (d,day,k),v in sorted(schedule.items())]
    dated=('overdue','due_today','future_due')
    for p,d,side in (('customer','incoming',0),('supplier','outgoing',1)):
        if (sum(v[0] for (direction,_,_),v in schedule.items() if direction==d)!=
            sum(totals[p,k][side] for k in dated)
            or any(totals[p,k][1-side] for k in dated)
            or sum(v[1] for (direction,_,_),v in schedule.items() if direction==d)!=
                sum(totals[p,k][2] for k in dated)):
            raise ValueError('Dated exposure conservation failed')
    if sum(v[2] for v in totals.values())!=len(report['lines']) or any(
            sum(v[i] for v in totals.values())!=sum(cents(r['residual']) for r in report['lines']
                if cents(r['debit' if i==0 else 'credit'])>0) for i in (0,1)):
        raise ValueError('Gross exposure conservation failed')
    return dict(scope='normalized_trade_maturities_recipe',company_id=a['company_id'],
        fiscal_year_id=a['fiscal_year_id'],as_of=a['as_of'],currency='MAD',
        source_aging_coverage_complete=report['coverage_complete'],lines=lines,
        summary=summary,dated_maturities=dates,source_residuals_conserved=True,
        source_book_balance_reconciled=True,commercial_coverage_certified=False,
        payment_dates_predicted=False,cash_flows_generated=False,
        advances_netted=False,recipe_only=True,production_authorized=False)


@contextmanager
def restricted_connection(env=None):
    target=base.target_url(env)
    engine=create_engine(target,poolclass=NullPool,hide_parameters=True,connect_args={'connect_timeout':5})
    try:
        with engine.begin() as conn:
            conn.execute(text("SET LOCAL statement_timeout='30s'"));conn.execute(text("SET LOCAL lock_timeout='10s'"))
            info=conn.execute(text("SELECT current_database(),current_setting('server_version_num')::int,session_user,current_user,pg_has_role(session_user,'diavifin_v5_matching_operator','MEMBER'),rolsuper,rolcreaterole,rolcreatedb,rolbypassrls,rolreplication FROM pg_roles WHERE rolname=session_user")).one()
            if info[0]!=target.database or info[1]<150000 or info[2]!=target.username or info[2]!=info[3] or not info[4] or any(info[5:]):raise ValueError('Restricted individual operator required')
            if conn.execute(text("SELECT to_regclass('public.pilot_records') IS NOT NULL")).scalar_one():raise ValueError('Pilot database forbidden')
            yield conn
    finally:engine.dispose()


def execute_one(conn,a):
    r=conn.execute(text(SQL[a['action']]),{k:v for k,v in a.items() if k!='action'}).scalar_one()
    return check_aging(a,r) if a['action']=='aging' else check_receipt(a,r)


def execute(raw,env=None,*,include_cash_exposure=False):
    a=parse(raw)
    if include_cash_exposure and a['action']!='aging':raise ValueError('Cash exposure requires aging')
    with restricted_connection(env) as conn:
        r=execute_one(conn,a)
        return dict(aging=r,cash_exposure=cash_exposure(a,r)) if include_cash_exposure else r


def verify_decision_transition(before,after,decisions):
    """Independent cent-by-cent proof for one company/year/cutoff.

    Inputs must already satisfy the aging and receipt contracts. Only approved
    matching events change allocations. An approved unmatch reverses the entire
    original event, not the accounting entry and not an arbitrary partial amount.
    """
    context=('company_id','fiscal_year_id','as_of','fiscal_year_start','currency')
    if any(before[k]!=after[k] for k in context):
        raise ValueError('Aging transition scope mismatch')
    args=dict(action='aging',company_id=before['company_id'],
        fiscal_year_id=before['fiscal_year_id'],as_of=before['as_of'])
    check_aging(args,before);check_aging(args,after)
    old={r['line_id']:r for r in before['lines']}
    new={r['line_id']:r for r in after['lines']}
    if set(old)!=set(new) or before['book_balance']!=after['book_balance']:
        raise ValueError('Accounting perimeter or book balance changed')
    delta=defaultdict(int);seen=set();approved=0
    for r in decisions:
        if (r['request_id'] in seen or r['company_id']!=args['company_id']
                or r['fiscal_year_id']!=args['fiscal_year_id'] or r['effective_on']!=args['as_of']
                or r['kind'] not in ('match','unmatch') or r['state'] not in ('approved','rejected')):
            raise ValueError('Decision transition context mismatch')
        seen.add(r['request_id'])
        if r['state']=='rejected':continue
        approved+=1;amount_cents=amount(r['amount'])
        for lid,side in ((r['debit_line_id'],'debit'),(r['credit_line_id'],'credit')):
            row=old.get(lid)
            if (row is None or row['eligibility']!='eligible' or cents(row[side])<=0
                    or row['account_id']!=r['account_id'] or row['party_id']!=r['party_id']):
                raise ValueError('Approved decision line mismatch')
            delta[lid]+=amount_cents if r['kind']=='match' else -amount_cents
    stable=ROW-{'allocated','residual','bucket'}
    for lid,row in old.items():
        target=new[lid];change=delta[lid]
        if (any(row[k]!=target[k] for k in stable)
                or cents(target['allocated'])!=cents(row['allocated'])+change
                or cents(target['residual'])!=cents(row['residual'])-change):
            raise ValueError('Unexpected allocation or journal change')
    return dict(as_of=args['as_of'],fiscal_year_id=args['fiscal_year_id'],
        decisions_checked=len(decisions),approved_decisions=approved,
        lines_checked=len(old),lines_changed=sum(v!=0 for v in delta.values()),
        residual_transition_verified=True,book_balance_unchanged=True,
        coverage_complete_before=before['coverage_complete'],
        coverage_complete_after=after['coverage_complete'],production_authorized=False)


def _checked_decisions(conn,actions):
    if any(a['action']!='decide' for a in actions):
        raise ValueError('Aging verification requires a decision batch')
    def read(a):
        return execute_one(conn,dict(action='inspect',company_id=a['company_id'],request_id=a['request_id']))
    pending=[read(a) for a in actions]
    scopes={(r['fiscal_year_id'],r['effective_on']) for r in pending}
    if len(scopes)!=1 or any(r['state']!='submitted' for r in pending):
        raise ValueError('Pending decisions in a single fiscal year and effective date required')
    year,day=next(iter(scopes))
    scope=dict(action='aging',company_id=actions[0]['company_id'],fiscal_year_id=year,as_of=day)
    # aging_report acquires the existing company transaction lock. Re-read
    # the pending requests after obtaining it, before changing any decision.
    before=execute_one(conn,scope)
    if [read(a) for a in actions]!=pending:raise ValueError('Pending requests changed before decision')
    receipts=[execute_one(conn,a) for a in actions]
    stable=RECEIPT-{'state','reviewer_id','decision_reason','decided_at'}
    if any(any(a[k]!=b[k] for k in stable) for a,b in zip(pending,receipts)):
        raise ValueError('Decision modified original request')
    after=execute_one(conn,scope)
    return receipts,verify_decision_transition(before,after,receipts)


def execute_batch(raw,env=None,*,verify_aging=False):
    actions=parse_batch(raw)
    # All requests/decisions share the same physical transaction and company
    # lock. Any SQL or readback error rolls back every new operation in the lot.
    # Existing idempotent requests remain unchanged; decisions are not retried.
    with restricted_connection(env) as conn:
        if verify_aging:receipts,proof=_checked_decisions(conn,actions)
        else:receipts=[execute_one(conn,a) for a in actions];proof=None
    result=dict(recipe_only=True,production_authorized=False,company_id=actions[0]['company_id'],
        action=actions[0]['action'],operation_count=len(actions),receipts=receipts)
    if proof is not None:result['aging_transition']=proof
    return result


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--recipe-only',action='store_true',required=True);p.add_argument('--input',type=Path,required=True);p.add_argument('--batch',action='store_true',help='Atomic homogeneous synthetic matching operations');p.add_argument('--verify-aging',action='store_true',help='Check allocation transitions on a homogeneous decision batch with one effective date');p.add_argument('--cash-exposure',action='store_true',help='Add dated maturities to an aging report without creating cash flows');a=p.parse_args()
    if a.cash_exposure and a.batch:p.error('--cash-exposure requires a single aging request')
    if a.verify_aging and not a.batch:p.error('--verify-aging requires --batch')
    try:
        if not a.input.is_file() or a.input.stat().st_size>(MAX_BATCH_BYTES if a.batch else 4096):raise ValueError('Invalid recipe input')
        load_project_env(ROOT/'.env');raw=a.input.read_text(encoding='utf-8')
        r=execute_batch(raw,verify_aging=a.verify_aging) if a.batch else execute(raw,include_cash_exposure=a.cash_exposure)
        print(json.dumps({'recipe_only':True,'production_authorized':False,'result':r},ensure_ascii=False));return 0
    except Exception:
        print(json.dumps({'status':'blocked_or_failed','production_authorized':False,'instruction':'Inspect matching request before retry; no automatic retry'}));return 2


if __name__=='__main__':raise SystemExit(main())
