"""RC13: explicitly configured, read-only relational recipe projection.
Pilot remains canonical. No client SQL, no credentials from HTTP, no dual write.
A separate DB login per projected workspace is required; RLS checks session_user.
"""
import json, os, re
from pathlib import Path
from datetime import date,datetime
from decimal import Decimal
from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import create_engine,text
from sqlalchemy.engine import make_url
from sqlalchemy.pool import NullPool
from . import collaboration as c
from .normalized_bridge import TABLES, VALUE_COLUMNS, REFERENCE_COLUMNS, state_digest

router=APIRouter(prefix='/api/collab')
# Columns are an explicit contract, not a general SQL console. Exclude private
# free-text notes and identifiers not needed in this reconciliation register.
COLUMNS={
 'core.company':('id','code','legal_name','currency_code','accounting_standard','active'),
 'core.fiscal_year':('id','label','start_date','end_date','closed'),
 'core.period':('id','fiscal_year_id','label','period_type','start_date','end_date','closed'),
 'accounting.account':('id','code','name','account_class','nature','expected_side','parent_id','active','validation_status'),
 'accounting.balance_snapshot':('id','period_id','label','revision','status'),
 'accounting.balance_line':('id','snapshot_id','account_id','opening_debit','opening_credit','movement_debit','movement_credit','closing_debit','closing_credit','validation_status'),
 'accounting.statement_snapshot':('id','period_id','label','revision','status'),
 'accounting.statement_line':('id','snapshot_id','statement_type','line_code','line_label','side','amount','unit','validation_status'),
 'operations.party':('id','code','legal_name','is_customer','is_supplier','country_code','currency_code','payment_terms_days','credit_limit','validation_status'),
 'treasury.bank_account':('id','code','bank_name','account_label','currency_code','account_id','active','validation_status'),
 'treasury.bank_statement':('id','bank_account_id','period_id','start_date','end_date','opening_balance','closing_balance','statement_reference','validation_status'),
 'treasury.bank_transaction':('id','statement_id','line_number','operation_date','value_date','original_label','bank_reference','cheque_number','debit','credit','reported_balance','cash_flow_class','party_id','validation_status'),
 'treasury.cash_account':tuple('id code label currency_code account_id validation_status'.split()),
 'operations.invoice':tuple('id party_id period_id direction invoice_kind invoice_number original_invoice_id invoice_date due_date currency_code fx_rate_to_base validation_status'.split()),
 'operations.invoice_line':tuple('id invoice_id line_number label quantity unit_price discount_rate tax_rate net_amount tax_amount gross_amount account_id validation_status'.split()),
 'operations.invoice_due':tuple('id invoice_id due_date amount sequence_no validation_status'.split()),
 'treasury.payment':tuple('id party_id period_id bank_account_id cash_account_id bank_transaction_id payment_date cleared_on direction method payment_reference cheque_number amount currency_code fx_rate_to_base payment_state validation_status'.split()),
 'operations.payment_allocation':tuple('id invoice_id payment_id invoice_due_id allocated_on invoice_amount payment_amount validation_status'.split()),
 'operations.credit_allocation':tuple('id invoice_id credit_note_id allocated_on amount validation_status'.split()),
}
assert set(COLUMNS)==set(TABLES)
SOFT_DELETE={'accounting.account','accounting.balance_line','accounting.statement_line','operations.party','treasury.bank_account','treasury.bank_statement','treasury.bank_transaction'}

SOFT_DELETE.update({'operations.invoice_line', 'treasury.payment', 'treasury.cash_account', 'operations.invoice', 'operations.credit_allocation', 'operations.payment_allocation', 'operations.invoice_due'})

def unavailable():return HTTPException(503,'Projection relationnelle de recette indisponible ou non configurée.')

def configured_url(wid):
    # Path and connection strings are operator-managed secrets. Never echo them.
    try:
        if os.getenv('DIAVIFIN_ENABLE_NORMALIZED_RECIPE')!='1':raise ValueError()
        path=Path(os.environ['DIAVIFIN_NORMALIZED_READER_CONFIG'])
        if not path.is_file() or path.stat().st_size>65536:raise ValueError()
        if os.name=='posix' and path.stat().st_mode&0o077:raise ValueError()
        data=json.loads(path.read_text(encoding='utf-8'))
        u=make_url(data[wid])
        if u.drivername!='postgresql+psycopg' or not (u.database or '').startswith('diavifin_test_') or not u.username or not u.host:raise ValueError()
        # No arbitrary driver options in connection strings.
        if set(u.query)-{'sslmode','sslrootcert'}:raise ValueError()
        if u.host not in {'localhost','127.0.0.1','::1'} and u.query.get('sslmode')!='verify-full':raise ValueError()
        return u
    except Exception:raise unavailable() from None

def assert_reader(conn):
    role=conn.execute(text('SELECT rolname,rolsuper,rolbypassrls,rolcreaterole,rolcreatedb,rolreplication,rolcanlogin FROM pg_roles WHERE rolname=session_user')).mappings().one()
    if not role['rolcanlogin'] or any(role[k] for k in ('rolsuper','rolbypassrls','rolcreaterole','rolcreatedb','rolreplication')):raise unavailable()
    # The DB login must not be able to impersonate privileged roles. Enforce a
    # dedicated role with exactly one inherited group, including transitive checks.
    parents=conn.execute(text("SELECT rolname FROM pg_roles WHERE rolname<>session_user AND pg_has_role(session_user,oid,'MEMBER')")).scalars().all()
    if set(parents)!={'diavifin_projection_reader'}:raise unavailable()
    # Owner can alter policies; reject if the login or its group owns any domain object.
    unsafe=conn.execute(text("SELECT count(*) FROM pg_class cl JOIN pg_namespace ns ON ns.oid=cl.relnamespace WHERE ns.nspname IN ('core','accounting','operations','treasury','pilot_bridge') AND pg_has_role(session_user,cl.relowner,'MEMBER')")).scalar_one()
    if unsafe:raise unavailable()
    expected=set(TABLES)|{'pilot_bridge.reader_scope','pilot_bridge.projection_manifest','pilot_bridge.source_map'}
    got=set(conn.execute(text("SELECT ns.nspname||'.'||cl.relname FROM pg_class cl JOIN pg_namespace ns ON ns.oid=cl.relnamespace WHERE cl.relrowsecurity AND cl.relforcerowsecurity AND cl.relkind='r'")).scalars())
    if not expected<=got:raise unavailable()
    if conn.execute(text("SELECT count(*) FROM pg_class cl JOIN pg_namespace ns ON ns.oid=cl.relnamespace WHERE ns.nspname='public' AND left(cl.relname,6)='pilot_'")).scalar_one():raise unavailable()
    return role['rolname']

def serial(v):
    if isinstance(v,Decimal):return format(v,'f')
    if isinstance(v,(date,datetime)):return v.isoformat()
    # BIGINT identities must not be rounded by JavaScript.
    if type(v) is int and abs(v)>9007199254740991:return str(v)
    return v

def query_projection(conn,wid,revision,digest,table=None,after=0,limit=50,reader_role=None):
    if table is not None and table not in COLUMNS:raise HTTPException(404,'Registre non disponible.')
    if type(after) is not int or not 0<=after<=9223372036854775807 or type(limit) is not int or not 1<=limit<=100:raise HTTPException(422,'Pagination invalide.')
    # Explicit workspace and company predicates are independent of RLS. The
    # production-facing adapter additionally verifies the database role and RLS.
    scope_sql='SELECT m.workspace_id,m.company_id,m.source_revision,m.source_state_sha256,m.summary,m.created_at FROM pilot_bridge.projection_manifest m JOIN pilot_bridge.reader_scope s ON s.workspace_id=m.workspace_id AND s.company_id=m.company_id WHERE m.workspace_id=:wid'
    params={'wid':wid}
    if reader_role is not None:scope_sql+=' AND s.role_name=:role';params['role']=reader_role
    m=conn.execute(text(scope_sql),params).mappings().one_or_none()
    if m is None:raise HTTPException(404,'Projection non affectée à ce dossier.')
    stale=(m['source_revision']!=revision or m['source_state_sha256'].strip()!=digest)
    summary=m['summary'];summary=json.loads(summary) if isinstance(summary,str) else summary
    if isinstance(summary,dict) and 'rc312_unified' in summary:
        raise HTTPException(409,'Projection commune : lecteur historique incomplet. Utiliser le lecteur de recette RC32.1G hors HTTP.')
    out={'scope':'synthetic_read_only_projection','source_revision':m['source_revision'],'current_revision':revision,'stale':stale,'created_at':serial(m['created_at']),'tables':list(COLUMNS),'summary':summary,'production_authorized':False}
    if table is None:return out
    if stale:raise HTTPException(409,'Projection périmée. Recréer une copie de recette avant consultation.')
    key='id' if table=='core.company' else 'company_id';columns=COLUMNS[table]
    sql=f"SELECT {','.join('t.'+k for k in columns)},sm.source_id,sm.source_status,sm.row_sha256 AS source_sha256 FROM {table} t JOIN pilot_bridge.source_map sm ON sm.target_table=:tab AND sm.target_id=t.id AND sm.workspace_id=:wid AND sm.source_revision=:rev WHERE t.{key}=:co AND t.id>:after"
    if table in SOFT_DELETE:sql+=' AND t.deleted_at IS NULL'
    sql+=' ORDER BY t.id LIMIT :lim'
    rows=conn.execute(text(sql),{'tab':table,'wid':wid,'rev':revision,'co':m['company_id'],'after':after,'lim':limit+1}).mappings().all()
    result_columns=columns+('source_id','source_status','source_sha256')
    out.update(table=table,columns=list(result_columns),rows=[{k:(str(r[k]) if k=='id' or k.endswith('_id') else serial(r[k])) if r[k] is not None else None for k in result_columns} for r in rows[:limit]],next_after=str(rows[limit-1]['id']) if len(rows)>limit else None)
    return out

def read_projection(wid,revision,digest,table,after,limit):
    u=configured_url(wid)
    engine=None
    try:
        engine=create_engine(u,poolclass=NullPool,hide_parameters=True,connect_args={'connect_timeout':4})
        with engine.begin() as conn:
            conn.execute(text('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY'))
            conn.execute(text("SET LOCAL statement_timeout = '5s'"))
            conn.execute(text("SET LOCAL lock_timeout = '2s'"))
            role=assert_reader(conn)
            return query_projection(conn,wid,revision,digest,table,after,limit,role)
    except HTTPException:raise
    except Exception:raise unavailable() from None
    finally:
        if engine is not None:engine.dispose()

def authorized_source(wid,user):
    with c.engine().begin() as conn:
        row,_=c.indexed_read(conn,wid,user)
        return row['revision'],state_digest(json.loads(row['state']))

@router.get('/workspaces/{wid}/normalized')
def normalized(wid:str,response:Response,table:str|None=None,after:int=Query(0,ge=0,le=9223372036854775807),limit:int=Query(50,ge=1,le=100),user=Depends(c.require_user)):
    revision,digest=authorized_source(wid,user)
    if table is not None and table not in COLUMNS:raise HTTPException(404,'Registre non disponible.')
    result=read_projection(wid,revision,digest,table,after,limit)
    # Recheck access after the external read, before returning the response.
    if authorized_source(wid,user)!=(revision,digest):raise HTTPException(409,'Source modifiée pendant la lecture. Actualiser.')
    response.headers['Cache-Control']='no-store'
    return result
