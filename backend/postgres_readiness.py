"""Read-only PostgreSQL recipe diagnostic. Never initializes a target.
No credentials, user names, DB names or financial data in report.
"""
import json
import os
from sqlalchemy import create_engine, inspect, text
from .pilot_transfer import recipe_url, exact_schema
from .collaboration import meta


def inspect_runtime(conn, expected_database):
    """Call in a fresh transaction. Check exact physical schema and runtime role."""
    conn.execute(text('SET TRANSACTION READ ONLY'))
    i=conn.execute(text("SELECT current_database(), current_setting('server_version_num')::int, current_setting('server_encoding'), current_schema(), current_user=session_user")).one()
    result={'connection':True,'database_identity_match':i[0]==expected_database,'server_version_num':i[1],'utf8':i[2]=='UTF8','public_schema':i[3]=='public','session_identity_match':bool(i[4])}
    role=conn.execute(text('SELECT rolsuper,rolbypassrls,rolcreaterole,rolcreatedb,rolreplication FROM pg_catalog.pg_roles WHERE rolname=current_user')).one()
    result['role_non_privileged']=not any(role)
    # Inherited powerful roles and ability to SET ROLE are also unsafe. This
    # deliberately disallows membership in any of the privileged predefined roles.
    result['no_privileged_role_membership']=not conn.execute(text("SELECT EXISTS (SELECT 1 FROM pg_catalog.pg_roles r WHERE (r.rolsuper OR r.rolbypassrls OR r.rolcreaterole OR r.rolcreatedb OR r.rolreplication OR left(r.rolname,3)='pg_') AND pg_has_role(current_user,r.oid,'MEMBER'))")).scalar_one()
    result['not_database_owner']=not conn.execute(text("SELECT pg_has_role(current_user,datdba,'MEMBER') FROM pg_catalog.pg_database WHERE datname=current_database()")).scalar_one()
    result['no_schema_create']=not conn.execute(text("SELECT has_schema_privilege(current_user,'public','CREATE') OR has_database_privilege(current_user,current_database(),'CREATE') OR has_database_privilege(current_user,current_database(),'TEMP')")).scalar_one()
    result['no_normalized_schemas']=not ({'core','accounting','pilot_bridge'} & set(inspect(conn).get_schema_names()))
    try:exact_schema(conn);result['schema_compatible']=True
    except (RuntimeError,ValueError):result['schema_compatible']=False
    result['dml_access']=False;result['not_table_owner']=False;result['no_truncate_trigger']=False
    if result['schema_compatible']:
        result['dml_access']=True
        for t in meta.sorted_tables:
            actual=tuple(conn.execute(text("SELECT has_table_privilege(current_user,:t,'SELECT'),has_table_privilege(current_user,:t,'INSERT'),has_table_privilege(current_user,:t,'UPDATE'),has_table_privilege(current_user,:t,'DELETE')"),{'t':'public.'+t.name}).one())
            expected=(True,True,False,False) if t.name=='pilot_workflow_policies' else (True,True,True,True)
            result['dml_access']=result['dml_access'] and actual==expected
        result['not_table_owner']=not conn.execute(text("SELECT EXISTS (SELECT 1 FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='public' AND c.relkind IN ('r','p') AND pg_has_role(current_user,c.relowner,'MEMBER'))")).scalar_one()
        result['no_truncate_trigger']=not any(any(conn.execute(text("SELECT has_table_privilege(current_user,:t,'TRUNCATE'),has_table_privilege(current_user,:t,'TRIGGER')"),{'t':'public.'+t.name}).one()) for t in meta.sorted_tables)
    checks=[v for k,v in result.items() if k!='server_version_num']
    result['recipe_runtime_ready']=i[1]>=140000 and all(checks)
    result['production_authorized']=False
    return result


def check(url):
    if os.getenv('DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST')!='1':raise ValueError('Explicit synthetic recipe opt-in required.')
    u=recipe_url(url)
    engine=create_engine(u,hide_parameters=True,connect_args={'connect_timeout':5},pool_pre_ping=True)
    try:
        with engine.begin() as conn:return inspect_runtime(conn,u.database)
    finally:engine.dispose()

if __name__=='__main__':
    try:
        report=check(os.environ.get('DIAVIFIN_RECIPE_RUNTIME_URL',''));print(json.dumps(report,indent=2));raise SystemExit(0 if report['recipe_runtime_ready'] else 1)
    except Exception as e:
        print(json.dumps({'connection_or_check_failed':True,'error_type':type(e).__name__,'production_authorized':False}));raise SystemExit(1)
