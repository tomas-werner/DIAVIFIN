"""Restricted PostgreSQL preview; delegates calculation to application."""
import os
from ..domain import certificate as calc
from ..application.workpapers import (
    SOURCE_SCHEMA, RESULT_SCHEMA, REQUEST_FIELDS, SOURCE_FIELDS, MAX_BYTES, MAX_ROWS,
    SQL_CHECK_SCHEMA, REVIEW_SCHEMA, TOTAL_KEYS, CERTIFICATE_KEYS,
    _json, request_scope, _source_docs, build, _expected_crosscheck,
    _check_amounts, compare_arithmetic, build_review_preview,
)

ROLE='diavifin_rc073_source_reader'
FUNCTION='market_rc073.certificate_source(bigint,bigint,integer)'
SQL='SELECT market_rc073.certificate_source(:company_id,:contract_id,:certificate_no)'

def read_preview(conn,request):
    """Fixed, parameterized query; only local least-privilege recipe sessions.

    Caller owns and must roll back the transaction. Never opens a connection,
    never commits, never grants rights. The proposed role must be provisioned
    and tested separately before this physical path can run.
    """
    from sqlalchemy import text
    from backend import normalized_pg_adapter as security
    request_scope(request)
    calc.require(os.getenv('DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST')=='1'
                 and conn.dialect.name=='postgresql' and conn.in_transaction(),
                 'Transaction PostgreSQL de recette requise')
    u=conn.engine.url
    calc.require(u.host=='127.0.0.1' and u.database=='diavifin_test_normalized_cloud4' and not u.query,
                 'Base locale jetable uniquement')
    calc.require(not any(os.getenv(k) and not os.getenv(k).startswith('sqlite:') for k in
        ('DATABASE_URL','DIAVIFIN_DATABASE_URL','DIAVIFIN_RESTORE_DATABASE_URL','DIAVIFIN_NORMALIZED_DATABASE_URL')),
        'Processus de recette distinct requis')
    identity=conn.execute(text(security.IDENTITY_SQL)).mappings().one()
    calc.require(identity['db']==u.database and identity['version']>=150000
                 and identity['login']==u.username==identity['active_role']
                 and identity['rolcanlogin'] and not any(identity[k] for k in
                 ('rolsuper','rolbypassrls','rolcreaterole','rolcreatedb','rolreplication'))
                 and identity['isolation'] in ('repeatable read','serializable') and identity['read_only']=='off',
                 'Identite ou isolation de recette invalide')
    calc.require(conn.execute(text(security.PARENTS_SQL)).scalars().all()==[ROLE],
                 'Role de lecture specialise requis')
    calc.require(not any(conn.execute(text(q)).scalar_one() for q in
        (security.PILOT_SQL,security.OWNER_SQL,security.SCHEMA_SQL,security.TABLE_SQL)),
        'Acces direct ou propriete interdits')
    oid=conn.execute(text(security.FUNC_SQL),{'signature':FUNCTION}).scalar_one()
    calc.require(oid is not None and set(conn.execute(text(security.ROUTINE_SQL)).scalars())=={oid},
                 'Droits de fonctions divergents')
    conn.execute(text("SET LOCAL statement_timeout='30s'"))
    conn.execute(text("SET LOCAL lock_timeout='2s'"))
    conn.execute(text('SET LOCAL search_path=pg_catalog'))
    source=conn.execute(text(SQL),{k:request[k] for k in
        ('company_id','contract_id','certificate_no')}).scalar_one()
    return build(request,source)
