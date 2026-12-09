"""RC05.4: isolated Cloud4 read adapter. No HTTP, no mutation API.
Existing SECURITY DEFINER report functions acquire FOR SHARE row locks, so a
PostgreSQL READ ONLY transaction is not compatible. Use a dedicated report-only
role, repeatable read, bounded statements, and unconditional rollback instead.
Never accepts arbitrary SQL or connects to Neon/production.
"""
import argparse
import json
import os
from pathlib import Path
from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool
from . import cloud_journal as base, normalized_ledger_report as ledger
from . import normalized_matching as matching, normalized_bank_reconciliation as bank
from .normalized_statements import digest

ROLE = 'diavifin_v5_rc054_reader'
FUNCTIONS = ('cloud4.ledger_report(bigint,bigint,date,date)',
             'cloud4.aging_report(bigint,bigint,date)',
             'cloud4.bank_reconciliation_report(bigint,bigint,bigint,date)')
LEDGER_SQL = 'SELECT cloud4.ledger_report(:company_id,:fiscal_year_id,CAST(:start_date AS date),CAST(:end_date AS date))'
AGING_SQL = matching.SQL['aging']
BANK_SQL = bank.SQL['report']
FIELDS = ledger.FIELDS | {'include_aging', 'bank_account_ids'}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def parse(raw):
    require(isinstance(raw, str) and len(raw.encode('utf-8')) <= 4096, 'Invalid input size')
    a = json.loads(raw, object_pairs_hook=base.unique_object, parse_constant=base.bad_constant)
    require(isinstance(a, dict) and set(a) == FIELDS, 'Exact request contract required')
    ledger.parse(json.dumps({k:a[k] for k in ledger.FIELDS}))
    require(type(a['include_aging']) is bool, 'Explicit aging choice required')
    ids = a['bank_account_ids']
    require(isinstance(ids,list) and len(ids)<=10 and all(ledger.ident(x) for x in ids), 'Invalid bank selection')
    require(len(ids)==len(set(ids)), 'Duplicate bank selection')
    return {**a,'bank_account_ids':sorted(ids)}


def target(env=None):
    env = os.environ if env is None else env
    url = base.target_url(env)
    require(url.host == '127.0.0.1' and not url.query and url.database == 'diavifin_test_normalized_cloud4', 'Local disposable Cloud4 target only')
    # Reject separate runtime URLs, even when the historical mode ignores them.
    require(not any(env.get(k) and not env[k].startswith('sqlite:') for k in
        ('DATABASE_URL','DIAVIFIN_DATABASE_URL','DIAVIFIN_RESTORE_DATABASE_URL','DIAVIFIN_NORMALIZED_DATABASE_URL')),
        'Separate synthetic process required')
    return url


IDENTITY_SQL = """SELECT current_database() AS db,current_setting('server_version_num')::int AS version,
 session_user AS login,current_user AS active_role,rolsuper,rolbypassrls,rolcreaterole,rolcreatedb,rolreplication,rolcanlogin,
 current_setting('transaction_isolation') AS isolation,current_setting('transaction_read_only') AS read_only
 FROM pg_catalog.pg_roles WHERE rolname=session_user"""
PARENTS_SQL = """SELECT rolname FROM pg_catalog.pg_roles
 WHERE rolname<>session_user AND pg_has_role(session_user,oid,'MEMBER') ORDER BY rolname"""
PILOT_SQL = """SELECT EXISTS(SELECT 1 FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
 WHERE n.nspname='public' AND left(c.relname,6)='pilot_')"""
OWNER_SQL = """SELECT pg_has_role(session_user,datdba,'MEMBER') FROM pg_catalog.pg_database WHERE datname=current_database()"""
# Also reject inherited ownership, schema creation, direct table/column access,
# and sequence grants. Inspect every non-system schema, including public.
DOMAIN = "n.nspname NOT IN ('pg_catalog','information_schema') AND left(n.nspname,3)<>'pg_'"
SCHEMA_SQL = f"""SELECT EXISTS(SELECT 1 FROM pg_catalog.pg_namespace n WHERE {DOMAIN}
 AND (pg_has_role(session_user,n.nspowner,'MEMBER') OR has_schema_privilege(session_user,n.oid,'CREATE')))"""
TABLE_SQL = f"""SELECT EXISTS(SELECT 1 FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
 WHERE {DOMAIN} AND (pg_has_role(session_user,c.relowner,'MEMBER') OR CASE
 WHEN c.relkind IN ('r','p','v','m','f') THEN
 has_table_privilege(session_user,c.oid,'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')
 OR has_any_column_privilege(session_user,c.oid,'SELECT,INSERT,UPDATE,REFERENCES')
 WHEN c.relkind='S' THEN has_sequence_privilege(session_user,c.oid,'USAGE,SELECT,UPDATE') ELSE false END))"""
# Exact accessible application routine allowlist; pg_catalog functions are not app APIs.
ROUTINE_SQL = f"""SELECT p.oid::bigint FROM pg_catalog.pg_proc p JOIN pg_catalog.pg_namespace n ON n.oid=p.pronamespace
 WHERE {DOMAIN} AND has_schema_privilege(session_user,n.oid,'USAGE') AND has_function_privilege(session_user,p.oid,'EXECUTE')
 AND NOT EXISTS(SELECT 1 FROM pg_catalog.pg_depend d WHERE d.classid='pg_catalog.pg_proc'::regclass AND d.objid=p.oid AND d.deptype='e') ORDER BY p.oid"""
FUNC_SQL = 'SELECT to_regprocedure(:signature)::oid::bigint'


def assert_runtime(conn, url):
    r=conn.execute(text(IDENTITY_SQL)).mappings().one()
    require(r['db']==url.database and r['version']>=150000 and r['login']==url.username==r['active_role'], 'Wrong database or login')
    require(r['rolcanlogin'] and not any(r[k] for k in ('rolsuper','rolbypassrls','rolcreaterole','rolcreatedb','rolreplication')), 'Privileged login forbidden')
    require(r['isolation']=='repeatable read' and r['read_only']=='off', 'Locked report snapshot required')
    require(conn.execute(text(PARENTS_SQL)).scalars().all()==[ROLE], 'Dedicated report-only role required')
    require(not any(conn.execute(text(q)).scalar_one() for q in (PILOT_SQL,OWNER_SQL,SCHEMA_SQL,TABLE_SQL)), 'Unexpected ownership or direct access')
    allowed={conn.execute(text(FUNC_SQL),{'signature':s}).scalar_one() for s in FUNCTIONS}
    require(None not in allowed and len(allowed)==len(FUNCTIONS) and set(conn.execute(text(ROUTINE_SQL)).scalars())==allowed, 'Unexpected routine grants or missing functions')


def _net(r):
    return ledger.cents(r['closing_debit'])-ledger.cents(r['closing_credit'])


def reconcile(a, book, age, banks):
    """Pure contract reconciliation. Does not prove completeness against unseen SQL."""
    ledger.check_result({k:a[k] for k in ledger.FIELDS},book)
    require(book['fiscal_year_start']==a['start_date'], 'Full fiscal-year-to-date scope required')
    balances={r['account_id']:r for r in book['balance']}
    lines={r['line_id']:r for r in book['ledger']}
    shared={'company_id':a['company_id'],'fiscal_year_id':a['fiscal_year_id'],'as_of':a['end_date']}
    require((age is not None)==a['include_aging'], 'Unexpected aging availability')
    if age is not None:
        matching.check_aging({'action':'aging',**shared},age)
        require(age['fiscal_year_start']==a['start_date'],'Aging year mismatch')
        accounts={x['account_id'] for x in age['book_balance']}
        require(accounts<=balances.keys(), 'Unknown auxiliary account')
        require(all(_net(x)==_net(balances[x['account_id']]) for x in age['book_balance']), 'Auxiliary balance differs from ledger')
        require({x['line_id'] for x in age['lines']}=={i for i,x in lines.items() if x['account_id'] in accounts}, 'Auxiliary line coverage differs from ledger')
        for row in age['lines']:
            src=lines[row['line_id']]
            require(all(row[k]==src[k] for k in ('entry_id','account_id','account_code','accounting_date','debit','credit')), 'Auxiliary line differs from ledger')
    require(isinstance(banks,list) and [x['bank_account_id'] for x in banks]==a['bank_account_ids'], 'Bank scope incomplete or unordered')
    seen=set()
    for report in banks:
        bank.check_report({'action':'report',**shared,'bank_account_id':report['bank_account_id']},report)
        require('opening_entry_id' not in report, 'Bank carry-forward needs dedicated cross-year adapter')
        aid=report['account_id']
        require(report['fiscal_year_start']==a['start_date'] and aid in balances and aid not in seen, 'Bank ledger account missing or duplicated')
        seen.add(aid)
        require(ledger.cents(report['book_closing'],True)==_net(balances[aid]), 'Bank book balance differs from ledger')
        require({x['id'] for x in report['book_lines']}=={i for i,x in lines.items() if x['account_id']==aid}, 'Bank book line coverage differs from ledger')
        for row in report['book_lines']:
            src=lines[row['id']]
            require((row['entry_id'],row['date'],row['entry_number'],row['label'])==(src['entry_id'],src['accounting_date'],src['entry_number'],src['line_label']) and ledger.cents(row['signed_amount'],True)==ledger.cents(src['debit'])-ledger.cents(src['credit']), 'Bank book line differs from ledger')
    out={'schema':'diavifin.v5.rc054.read-bundle.v1','request':a,'ledger':book,'aging':age,'banks':banks,
         'reconciliation':{'ledger_lines':len(lines),'balance_accounts':len(balances),'aging_lines':len(age['lines']) if age is not None else None,
                           'bank_reports':len(banks),'cross_report_consistent':True,'all_auxiliary_accounts_independently_verified':False,
                           'all_bank_accounts_independently_verified':False},'production_authorized':False,'http_enabled':False}
    out['sha256']=digest(out)
    return out


def compare_reference(a, actual, expected):
    """Exact full report parity against independently supplied same-ID reference.
    A matching digest alone is not evidence of the reference's origin."""
    require(isinstance(actual,dict) and isinstance(expected,dict),'Report required')
    def replay(x):
        y=reconcile(a,x['ledger'],x['aging'],x['banks'])
        require(y==x,'Altered report or scope')
        return y
    require(replay(actual)==replay(expected),'Reference parity failed')
    return {'exact_report_parity':True,'reference_sha256':expected['sha256'],'reference_origin_independently_verified':False}


def execute(raw, env=None):
    a=parse(raw);url=target(env)
    engine=create_engine(url,poolclass=NullPool,hide_parameters=True,connect_args={'connect_timeout':5},isolation_level='REPEATABLE READ')
    try:
        with engine.connect() as conn:
            tx=conn.begin()
            try:
                conn.execute(text('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ WRITE'))
                conn.execute(text("SET LOCAL search_path=pg_catalog"))
                conn.execute(text("SET LOCAL statement_timeout='30s'"))
                conn.execute(text("SET LOCAL lock_timeout='2s'"))
                assert_runtime(conn,url)
                book=conn.execute(text(LEDGER_SQL),{k:a[k] for k in ledger.FIELDS}).scalar_one()
                shared={'company_id':a['company_id'],'fiscal_year_id':a['fiscal_year_id'],'as_of':a['end_date']}
                age=conn.execute(text(AGING_SQL),shared).scalar_one() if a['include_aging'] else None
                banks=[conn.execute(text(BANK_SQL),{**shared,'bank_account_id':i}).scalar_one() for i in a['bank_account_ids']]
                result=reconcile(a,book,age,banks)
            finally:
                tx.rollback()
            return result
    finally:
        engine.dispose()


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--recipe-only',required=True,action='store_true')
    p.add_argument('--input',required=True,type=Path)
    p.add_argument('--report',required=True,type=Path)
    a=p.parse_args()
    try:
        require(a.input.is_file() and a.input.stat().st_size<=4096 and not a.report.exists(),'Invalid file')
        result=execute(a.input.read_text(encoding='utf-8'))
        # Report includes private journal labels; only synthetic data permitted.
        fd=os.open(a.report,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        with os.fdopen(fd,'w',encoding='utf-8') as f:
            json.dump(result,f,ensure_ascii=False,indent=2);f.write('\n')
        print(json.dumps({'status':'passed','production_authorized':False}));return 0
    except Exception:
        print(json.dumps({'status':'blocked_or_failed','production_authorized':False}));return 2

if __name__=='__main__':raise SystemExit(main())
