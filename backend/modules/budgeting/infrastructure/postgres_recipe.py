"""Guarded disposable PostgreSQL recipe. No production connection."""
import os
from datetime import date
from ..application.recipe_contract import (
    DB, GROUP, RecipeFailure, require, check_binding, check_environment,
    MonthlyComparison, RevisionComparison, OutlookComparison, AppendDraft, IdempotentAppend, CreateScenario, IdempotentCreateScenario, ReviseScenario, AdjustDraft, WorkbookAppend, WorkbookAdjust, check_result,
)

def sql_status(code):
    return {'42501':403,'P0002':404,'PBA01':409,'PBL01':409,'40001':409,'40P01':409,
            '23514':422,'22023':422,'55P03':503,'57014':503}.get(code,503)

def execute(binding, kind, body, *, env=None):
    """Use the actual individual login. No shared privileged pool or SET ROLE."""
    check_binding(binding,body)
    env=os.environ if env is None else env
    check_environment(env)
    archive=None
    if kind in ('workbook_append','workbook_adjust') and body.source_raw is not None:
        from . import workbook_archive
        operation='append' if kind=='workbook_append' else 'adjust'
        key=workbook_archive.load_explicit_key(env)
        archive=workbook_archive.encrypt(body,operation,key)
    try:
        import psycopg
    except ImportError:
        raise RecipeFailure() from None
    queries={
        'preview':('SELECT budget_v5_recipe.preview(%s,%s)', (body.company_id,body.scenario_id)),
        'transition':('SELECT budget_v5_recipe.transition(%s,%s,%s,%s,%s)',
                      (body.company_id,body.scenario_id,getattr(body,'version',None),getattr(body,'action',None),getattr(body,'fingerprint',None))),
        'receipt':('SELECT budget_v5_recipe.receipt(%s,%s,%s)',(body.company_id,body.scenario_id,getattr(body,'cycle',None))),
    }
    if kind=='comparison':
        require(isinstance(body,MonthlyComparison))
        queries['comparison']=('SELECT budget_v5_recipe.compare_month(%s,%s,%s,%s,%s)',
            (body.company_id,body.scenario_id,body.cycle,date.fromisoformat(body.period),body.plan_type))
    if kind=='append':
        require(isinstance(body,AppendDraft))
        from psycopg.types.json import Jsonb
        queries['append']=('SELECT budget_v5_recipe.append_draft(%s,%s,%s,%s)',
                           (body.company_id,body.scenario_id,body.version,Jsonb([r.model_dump() for r in body.rows])))
    if kind=='append_idempotent':
        require(isinstance(body,IdempotentAppend))
        from psycopg.types.json import Jsonb
        queries[kind]=('SELECT budget_v5_recipe.append_idempotent(%s,%s,%s,%s,%s)',
                       (body.company_id,body.scenario_id,body.version,Jsonb([r.model_dump() for r in body.rows]),body.request_key))
    if kind=='create':
        require(isinstance(body,CreateScenario))
        queries[kind]=('SELECT budget_v5_recipe.create_scenario(%s,%s,%s,%s,%s,%s)',
                       (body.company_id,body.code,body.label,body.scenario_type,date.fromisoformat(body.start_date),date.fromisoformat(body.end_date)))
    if kind=='create_idempotent':
        require(isinstance(body,IdempotentCreateScenario))
        queries[kind]=('SELECT budget_v5_recipe.create_idempotent(%s,%s,%s,%s,%s,%s,%s)',
                       (body.company_id,body.code,body.label,body.scenario_type,date.fromisoformat(body.start_date),date.fromisoformat(body.end_date),body.request_key))
    if kind=='revise':
        require(isinstance(body,ReviseScenario))
        queries[kind]=('SELECT budget_v5_recipe.revise(%s,%s,%s,%s,%s,%s,%s)',
                       (body.company_id,body.scenario_id,body.version,body.cycle,body.fingerprint,body.label,body.request_key))
    if kind=='adjust':
        require(isinstance(body,AdjustDraft))
        from psycopg.types.json import Jsonb
        queries[kind]=('SELECT budget_v5_recipe.adjust_draft(%s,%s,%s,%s,%s,%s)',
                       (body.company_id,body.scenario_id,body.version,body.fingerprint,Jsonb([r.model_dump() for r in body.rows]),body.request_key))
    if kind=='revision_comparison':
        require(isinstance(body,RevisionComparison))
        queries[kind]=('SELECT budget_v5_recipe.compare_revisions(%s,%s,%s,%s,%s,%s,%s)',
                       (body.company_id,body.scenario_id,body.cycle,body.revised_scenario_id,
                        body.revised_cycle,date.fromisoformat(body.period),body.plan_type))
    if kind=='outlook':
        require(isinstance(body,OutlookComparison))
        queries[kind]=('SELECT budget_v5_recipe.compare_outlook(%s,%s,%s,%s,%s,%s,%s,%s)',
                       (body.company_id,body.scenario_id,body.cycle,body.revised_scenario_id,
                        body.revised_cycle,body.forecast_scenario_id,body.forecast_cycle,date.fromisoformat(body.period)))
    if kind in ('workbook_append','workbook_adjust'):
        append=kind=='workbook_append'
        require(isinstance(body,WorkbookAppend if append else WorkbookAdjust))
        from psycopg.types.json import Jsonb
        queries[kind]=('SELECT budget_v5_recipe.apply_workbook(%s,%s,%s,%s,%s,%s,%s,%s,%s)',
            (body.company_id,body.scenario_id,'append' if append else 'adjust',body.version,
             None if append else body.fingerprint,Jsonb([r.model_dump() for r in body.rows]),
             body.request_key,body.source_sha256,body.source_bytes))
    require(kind in queries)
    try:
        with psycopg.connect(host='127.0.0.1',hostaddr='127.0.0.1',port=binding.port,dbname=DB,
                user=binding.login,password=binding.password,sslmode='disable',options='',connect_timeout=5) as conn:
            conn.execute("SET LOCAL statement_timeout='15s'")
            conn.execute("SET LOCAL lock_timeout='5s'")
            conn.execute("SET LOCAL search_path=pg_catalog")
            conn.execute("SET LOCAL TimeZone='UTC'")
            identity=conn.execute("""SELECT current_database(),session_user,current_user,
                inet_server_addr()='127.0.0.1'::inet,current_setting('server_version_num')::int>=150000,
                rolcanlogin AND NOT (rolsuper OR rolcreaterole OR rolcreatedb OR rolreplication OR rolbypassrls)
                FROM pg_roles WHERE rolname=session_user""").fetchone()
            require(identity==(DB,binding.login,binding.login,True,True,True))
            parents=conn.execute("SELECT rolname FROM pg_roles WHERE rolname<>session_user AND pg_has_role(session_user,oid,'MEMBER') ORDER BY rolname").fetchall()
            require(parents==[(GROUP,)])
            # Inspect catalog metadata, not inaccessible business schemas.
            require(conn.execute("""SELECT NOT EXISTS(SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
                WHERE n.nspname='public' AND left(c.relname,6)='pilot_')
                AND EXISTS(SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
                WHERE n.nspname='pilot_bridge' AND c.relname='projection_manifest' AND c.relkind='r')
                AND NOT pg_has_role(session_user,datdba,'MEMBER')
                FROM pg_database WHERE datname=current_database()""").fetchone()==(True,))
            row=conn.execute(*queries[kind]).fetchone()
            require(row is not None and len(row)==1)
            result=check_result(kind,body,row[0],base_only=archive is not None)
            if archive is not None:
                saved=conn.execute('SELECT * FROM budget_v5_recipe.store_workbook_archive(%s,%s,%s,%s,%s,%s,%s,%s,%s)',
                    (body.company_id,body.scenario_id,operation,body.request_key,body.source_sha256,body.source_bytes,*archive)).fetchone()
                result={**result,'archive':workbook_archive.verify(body,operation,key,saved)}
                check_result(kind,body,result)
        # Exiting the connection context successfully is the commit boundary.
        # Only the exact authenticated SQL readback may be mirrored.
        if archive is not None:
            result['archive']['cloud_verified']=workbook_archive.mirror_after_commit(saved,env)
        return result
    except psycopg.Error as exc:
        raise RecipeFailure(sql_status(exc.sqlstate)) from None
    except RecipeFailure:
        raise
    except Exception:
        raise RecipeFailure() from None

