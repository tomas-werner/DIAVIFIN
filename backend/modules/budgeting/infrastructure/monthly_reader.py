"""One private PostgreSQL login per subject. Never reuse a writer or a pilot DSN."""
import json
import os
from pathlib import Path
import re
import stat

from backend.pg_recipe_url import supported_recipe_version
from ..application.recipe_contract import DB, RecipeFailure, check_environment, require

GROUP = 'diavifin_budget_reader'
CONFIG = 'DIAVIFIN_BUDGET_READ_CONFIG'


def enabled(settings):
    return (settings.budget_read_profile == 'isolated' and settings.mode == 'local'
            and settings.require_mfa and settings.require_read_policy
            and settings.require_write_policy and not settings.hosted_neon_recipe)


def _unique(items):
    result = {}
    for key, value in items:
        require(key not in result)
        result[key] = value
    return result


def credentials(subject):
    check_environment(os.environ)
    require(os.name == 'posix' and os.environ.get('DIAVIFIN_CLOUD_MIRROR', '0') == '0')
    # No inherited libpq login, service file, writer password or options.
    require(not any(k.startswith('PG') and v for k, v in os.environ.items()))
    path = Path(os.environ[CONFIG])
    require(path.is_absolute() and path.resolve(strict=True) == path
            and not path.is_relative_to(Path(__file__).resolve().parents[4]))
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), 'rb') as f:
        info = os.fstat(f.fileno())
        require(stat.S_ISREG(info.st_mode) and info.st_uid == os.geteuid()
                and stat.S_IMODE(info.st_mode) == 0o600 and info.st_nlink == 1)
        raw = f.read(65537)
    require(len(raw) <= 65536)
    cfg = json.loads(raw.decode('utf-8'), object_pairs_hook=_unique)
    require(isinstance(cfg, dict) and set(cfg) == {'port','subjects'})
    require(type(cfg['port']) is int and 1024 <= cfg['port'] <= 65535)
    subjects = cfg['subjects']
    require(isinstance(subjects, dict))
    logins = set()
    for entry in subjects.values():
        require(isinstance(entry, dict) and set(entry) == {'login','password'})
        require(re.fullmatch(r'budget_ro_[a-f0-9]{16}', entry['login'])
                and re.fullmatch(r'[a-f0-9]{48}', entry['password']) and entry['login'] not in logins)
        logins.add(entry['login'])
    if subject not in subjects:
        raise RecipeFailure(403)
    return cfg['port'], subjects[subject]['login'], subjects[subject]['password']


# Reject privilege drift before accessing the view, including indirect memberships,
# schema creation, column-specific grants and privileges on the writer functions.
_UNSAFE = """
WITH domain AS (
  SELECT oid,nspowner FROM pg_namespace
  WHERE nspname NOT IN ('pg_catalog','information_schema') AND left(nspname,3)<>'pg_'
)
SELECT EXISTS (SELECT 1 FROM domain WHERE pg_has_role(session_user,nspowner,'MEMBER')
               OR has_schema_privilege(session_user,oid,'CREATE'))
OR EXISTS (SELECT 1 FROM pg_class c JOIN domain n ON c.relnamespace=n.oid
  WHERE pg_has_role(session_user,c.relowner,'MEMBER') OR CASE
    WHEN c.relkind IN ('r','p','v','m','f') THEN
       has_table_privilege(session_user,c.oid,'INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')
       OR has_any_column_privilege(session_user,c.oid,'INSERT,UPDATE,REFERENCES')
       OR (c.oid<>'budget_read.monthly'::regclass
           AND has_any_column_privilege(session_user,c.oid,'SELECT'))
    WHEN c.relkind='S' THEN has_sequence_privilege(session_user,c.oid,'USAGE,SELECT,UPDATE')
    ELSE false END)
OR EXISTS (SELECT 1 FROM pg_proc p JOIN domain n ON n.oid=p.pronamespace
           WHERE has_schema_privilege(session_user,n.oid,'USAGE')
             AND has_function_privilege(session_user,p.oid,'EXECUTE')
             AND NOT EXISTS (SELECT 1 FROM pg_depend d WHERE d.classid='pg_proc'::regclass
                             AND d.objid=p.oid AND d.deptype='e'))
OR EXISTS (SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
           WHERE n.nspname='public' AND left(c.relname,6)='pilot_')
OR NOT EXISTS (SELECT 1 FROM pg_class WHERE oid='budget_read.monthly'::regclass
               AND relkind='v' AND 'security_barrier=true'=ANY(reloptions))
"""


def _check(conn, login):
    identity = conn.execute("""SELECT current_database(),session_user,current_user,
        current_setting('transaction_isolation'),current_setting('transaction_read_only'),
        inet_server_addr()='127.0.0.1'::inet,
        rolcanlogin AND NOT (rolsuper OR rolcreaterole OR rolcreatedb OR rolreplication OR rolbypassrls),
        NOT pg_has_role(session_user,datdba,'MEMBER')
        FROM pg_roles,pg_database WHERE rolname=session_user AND datname=current_database()""").fetchone()
    require(identity == (DB, login, login, 'repeatable read', 'on', True, True, True))
    require(supported_recipe_version(conn.info.server_version))
    parents = conn.execute("""SELECT rolname FROM pg_roles WHERE rolname<>session_user
        AND pg_has_role(session_user,oid,'MEMBER')""").fetchall()
    require(parents == [(GROUP,)] and conn.execute(_UNSAFE).fetchone() == (False,))


def read(subject, workspace, company, scenario):
    """No credentials or target identifiers from the browser. No fallback."""
    try:
        import psycopg
        from psycopg.rows import dict_row
        port, login, password = credentials(subject)
        with psycopg.connect(host='127.0.0.1', hostaddr='127.0.0.1', dbname=DB,
                             user=login, password=password, port=port, options='',
                             sslmode='disable', connect_timeout=4) as conn:
            conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
            conn.execute('SET LOCAL search_path=pg_catalog')
            conn.execute("SET LOCAL statement_timeout='5s'")
            conn.execute("SET LOCAL lock_timeout='2s'")
            _check(conn, login)
            with conn.cursor(row_factory=dict_row) as cur:
                cur.execute("""SELECT company_code,company_id,scenario_id,scenario_code,revision,
                    start_date,end_date,scenario_type,sql_status,row_version,line_id,plan_type,
                    amount,month_start,month_end,year_start,year_end,account_code,project_code,
                    center_code,consistent FROM budget_read.monthly
                    WHERE external_subject=%s AND workspace_id=%s AND company_key=%s AND scenario_key=%s
                    ORDER BY month_start,plan_type,account_code,project_code,center_code,line_id LIMIT 2001""",
                    (subject, workspace, company, scenario))
                rows = cur.fetchall()
        if not rows:
            raise RecipeFailure(403)
        return rows
    except RecipeFailure:
        raise
    except Exception:
        raise RecipeFailure() from None
