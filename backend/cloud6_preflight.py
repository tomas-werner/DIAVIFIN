"""Neon read-only diagnostic. No bootstrap, schema change, uploads or TLS authorization."""
import json
import os
from .cloud_config import database_url, load_project_env
from .release import RELEASE


def assess_postgres(env=None, *, factory=None):
    from sqlalchemy import create_engine, inspect, text
    from sqlalchemy.engine import make_url
    env=os.environ if env is None else env
    result={'release':RELEASE,'scope':'synthetic_postgresql_read_only','checks':{},'coverage':None,'schema':'not_checked',
            'error_type':None,'tls_pilot_authorized':False,'production_authorized':False}
    c=result['checks']
    try:
        url=database_url(env)
        if not url or make_url(url).drivername!='postgresql+psycopg':raise ValueError('Explicit PostgreSQL recipe required')
        parsed=make_url(url)
        c['explicit_recipe_url']=True
        c['direct_endpoint']=not ('-pooler' in parsed.host.lower())
        engine=(factory or create_engine)(url,hide_parameters=True,pool_pre_ping=True,connect_args={'connect_timeout':5})
        try:
            with engine.connect().execution_options(isolation_level='REPEATABLE READ') as conn:
                with conn.begin():
                    # First transaction command, before any inspection.
                    conn.execute(text('SET TRANSACTION READ ONLY'))
                    conn.execute(text("SET LOCAL statement_timeout = '15s'"))
                    conn.execute(text("SET LOCAL lock_timeout = '3s'"))
                    info=conn.execute(text("SELECT current_database(), current_schema(), current_setting('server_version_num')::int, current_setting('server_encoding'), current_user = session_user, current_setting('transaction_read_only')")).one()
                    c['identity_version_encoding']=info[0]==parsed.database and info[1]=='public' and info[2]>=160000 and info[3]=='UTF8' and bool(info[4])
                    c['read_only_transaction']=info[5]=='on'
                    if not all(c[k] for k in ('identity_version_encoding','read_only_transaction')):raise RuntimeError('Incompatible recipe database')
                    role=conn.execute(text('SELECT rolsuper, rolcreatedb, rolcreaterole, rolbypassrls, rolreplication FROM pg_catalog.pg_roles WHERE rolname=current_user')).one()
                    c['role_not_elevated']=not any(role)
                    c['no_custom_schemas']=not any(not n.startswith('pg_') for n in set(inspect(conn).get_schema_names())-{'public','information_schema'})
                    if not c['no_custom_schemas']:raise RuntimeError('Separate pilot database required')
                    from .pilot_transfer import exact_schema
                    if not inspect(conn).get_table_names(schema='public'):
                        result['schema']='empty_or_incomplete';c['exact_pilot_schema']=False
                    else:
                        exact_schema(conn);result['schema']='compatible';c['exact_pilot_schema']=True
                        from .commissioning import coverage
                        q=coverage(conn);result['coverage']=q
                        c['active_accounts_and_workspaces']=q['active_admins']>0 and q['workspaces']>0
                        c['mfa_coverage']=q['active_accounts']>0 and q['active_without_mfa']==0
                        c['read_policy_coverage']=q['active_memberships']>0 and q['missing_read_policies']==0
                        c['write_policy_coverage']=q['missing_write_policies']==0
                        c['independent_review_candidates']=q['workspaces']>0 and q['workspaces_without_distinct_review_candidate']==0
        finally:engine.dispose()
    except Exception as exc:result['error_type']=type(exc).__name__
    result['diagnostic_passed']=result['error_type'] is None and bool(c) and all(c.values())
    return result


def main():
    load_project_env()
    report=assess_postgres()
    print(json.dumps(report,ensure_ascii=False,indent=2))
    return 0 if report['diagnostic_passed'] else 1

if __name__=='__main__':raise SystemExit(main())
