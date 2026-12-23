"""Emit an atomic PostgreSQL 18 installation plan for a new, empty registry.

Offline only. No connection string, passwords, user accounts or data imports.
Execute the entire output as one transaction on the named database.
"""
import argparse
import re

from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import CreateIndex, CreateTable

from backend.registry_privileges import acl_sql


def _identifier(name):
    if not re.fullmatch(r"diavifin_[a-z][a-z0-9_]{0,52}", name):
        raise ValueError("Expected a dedicated diavifin_ identifier")
    return name


def statements(database, runtime, loader):
    for name in (database, runtime, loader):
        _identifier(name)
    if len({database, runtime, loader}) != 3 or database.startswith("diavifin_test_"):
        raise ValueError("Distinct production database and profiles required")

    from backend import collaboration, document_vault, financial_server  # register all tables

    tables = collaboration.meta.sorted_tables
    if len(tables) != 19 or any(t.schema or not t.name.startswith("pilot_") for t in tables):
        raise ValueError("Unexpected registry version")
    dialect = postgresql.dialect()
    roles = f"{runtime}, {loader}"
    yield "SET LOCAL search_path = public"
    yield "SET LOCAL lock_timeout = '5s'"
    yield f"""DO $guard$
    BEGIN
      IF current_database() <> '{database}' OR current_user <> session_user
        OR current_setting('server_version_num')::int / 10000 <> 18
        OR current_setting('server_encoding') <> 'UTF8'
        OR current_schema() IS DISTINCT FROM 'public'
        OR NOT EXISTS (SELECT FROM pg_catalog.pg_database WHERE datname=current_database()
                       AND datdba=current_user::regrole)
        OR EXISTS (SELECT FROM pg_catalog.pg_namespace WHERE nspname !~ '^pg_'
                   AND nspname NOT IN ('public','information_schema'))
        OR EXISTS (SELECT FROM pg_catalog.pg_class WHERE relnamespace='public'::regnamespace)
        OR EXISTS (SELECT FROM pg_catalog.pg_proc WHERE pronamespace='public'::regnamespace)
        OR EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname IN ('{runtime}','{loader}'))
      THEN RAISE EXCEPTION 'A fresh PostgreSQL 18 registry and unused profiles are required';
      END IF;
    END $guard$"""
    yield f"REVOKE ALL ON DATABASE {database} FROM PUBLIC"
    yield "REVOKE ALL ON SCHEMA public FROM PUBLIC"
    for role in (runtime, loader):
        yield (f"CREATE ROLE {role} NOLOGIN NOINHERIT NOSUPERUSER NOCREATEDB "
               "NOCREATEROLE NOREPLICATION NOBYPASSRLS")
    yield f"GRANT CONNECT ON DATABASE {database} TO {roles}"
    yield f"GRANT USAGE ON SCHEMA public TO {roles}"
    for table in tables:
        yield str(CreateTable(table).compile(dialect=dialect)).strip()
        for index in sorted(table.indexes, key=lambda x: x.name):
            yield str(CreateIndex(index).compile(dialect=dialect)).strip()
    writable = ", ".join("public." + t.name for t in tables if t.name != "pilot_workflow_policies")
    yield "REVOKE ALL ON ALL TABLES IN SCHEMA public FROM PUBLIC"
    yield f"GRANT SELECT, INSERT ON ALL TABLES IN SCHEMA public TO {roles}"
    yield f"GRANT UPDATE, DELETE ON {writable} TO {runtime}"
    yield f"GRANT MAINTAIN ON ALL TABLES IN SCHEMA public TO {loader}"
    for role, migration in ((runtime, False), (loader, True)):
        acl = acl_sql(180000, migration=migration, subject="r.oid")
        yield f"""DO $verify$
        BEGIN
          IF NOT EXISTS (
            SELECT FROM pg_catalog.pg_roles r
            CROSS JOIN LATERAL ({acl}) AS a
            WHERE r.rolname='{role}' AND NOT (r.rolcanlogin OR r.rolsuper OR r.rolbypassrls
              OR r.rolcreatedb OR r.rolcreaterole OR r.rolreplication OR r.rolinherit)
              AND NOT EXISTS (SELECT FROM pg_catalog.pg_auth_members m
                              WHERE m.member=r.oid OR (m.roleid=r.oid AND (m.set_option OR m.inherit_option)))
              AND has_database_privilege(r.oid,current_database(),'CONNECT')
              AND NOT has_database_privilege(r.oid,current_database(),'TEMP,CREATE')
              AND has_schema_privilege(r.oid,'public','USAGE')
              AND NOT has_schema_privilege(r.oid,'public','CREATE')
            HAVING count(*)={len(tables)*8} AND bool_and(a.rights_ok AND a.scope_ok)
          ) THEN RAISE EXCEPTION 'Registry role verification failed'; END IF;
        END $verify$"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", required=True)
    parser.add_argument("--runtime-role", required=True)
    parser.add_argument("--loader-role", required=True)
    args = parser.parse_args()
    sql = list(statements(args.database, args.runtime_role, args.loader_role))
    print(";\n".join(["BEGIN", *sql, "COMMIT"]) + ";")


if __name__ == "__main__":
    main()
