"""Effective PostgreSQL grants, including inherited and column-only access."""

from sqlalchemy import text


def acl_sql(version, *, migration=False, subject="current_user"):
    """Build one catalogue query, usable by a login or an offline role audit."""
    if subject not in {"current_user", "r.oid"}:
        raise ValueError("Invalid catalogue subject")
    maintenance = ", ('MAINTAIN')" if version >= 170000 else ""
    if migration:
        lock = "MAINTAIN" if version >= 170000 else "UPDATE"
        expected = f"p.action IN ('SELECT','INSERT','{lock}')"
    else:
        expected = """p.action IN ('SELECT','INSERT') OR
            (c.relname <> 'pilot_workflow_policies' AND p.action IN ('UPDATE','DELETE'))"""
    # PostgreSQL distinguishes a table grant from grants on individual columns.
    # A grantable column is excessive even when the table grant itself is valid.
    return f"""
        SELECT c.relname, p.action,
            has_table_privilege({subject},c.oid,p.action) = ({expected}) AS rights_ok,
            NOT has_table_privilege({subject},c.oid,p.action || ' WITH GRANT OPTION')
            AND CASE WHEN p.action IN ('SELECT','INSERT','UPDATE','REFERENCES') THEN
                NOT has_any_column_privilege({subject},c.oid,p.action || ' WITH GRANT OPTION')
                AND (({expected}) OR NOT has_any_column_privilege({subject},c.oid,p.action))
            ELSE true END AS scope_ok
        FROM pg_catalog.pg_class c
        JOIN pg_catalog.pg_namespace n ON c.relnamespace=n.oid
        CROSS JOIN (VALUES ('SELECT'),('INSERT'),('UPDATE'),('DELETE'),
            ('TRUNCATE'),('TRIGGER'),('REFERENCES'){maintenance}) AS p(action)
        WHERE n.nspname='public' AND c.relkind IN ('r','p')
    """


def table_checks(conn, metadata, version, *, migration=False):
    rows = conn.execute(text(acl_sql(version, migration=migration))).all()
    complete = {row.relname for row in rows} == set(metadata.tables)
    return {
        "dml_access": complete and all(row.rights_ok for row in rows),
        "no_column_escalation_or_grant": complete and all(row.scope_ok for row in rows),
        "no_truncate_trigger": complete and all(
            row.rights_ok for row in rows if row.action in ("TRUNCATE", "TRIGGER")
        ),
    }


def isolated_login(conn):
    """Check direct login isolation on PostgreSQL 16+ in one round trip."""
    return dict(conn.execute(text("""
        SELECT NOT EXISTS (
            SELECT FROM pg_catalog.pg_roles r WHERE r.rolname <> session_user
              AND pg_has_role(session_user,r.oid,'SET')
        ) AS no_role_switch,
        NOT EXISTS (
            SELECT FROM pg_catalog.pg_auth_members m
            WHERE m.admin_option AND pg_has_role(session_user,m.member,'USAGE')
        ) AS no_role_administration,
        NOT EXISTS (
            SELECT FROM pg_catalog.pg_proc p JOIN pg_catalog.pg_namespace n ON n.oid=p.pronamespace
            WHERE p.prosecdef AND n.nspname NOT IN ('pg_catalog','information_schema')
              AND has_schema_privilege(session_user,n.oid,'USAGE')
              AND has_function_privilege(session_user,p.oid,'EXECUTE')
        ) AS no_definer_execution,
        NOT EXISTS (
            SELECT FROM pg_catalog.pg_namespace n WHERE n.nspname !~ '^pg_'
              AND has_schema_privilege(session_user,n.oid,'CREATE')
        ) AS no_user_schema_create,
        NOT EXISTS (
            SELECT FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
            WHERE n.nspname !~ '^pg_' AND n.nspname <> 'information_schema'
              AND has_schema_privilege(session_user,n.oid,'USAGE')
              AND (c.relkind IN ('v','m','f') OR
                   (c.relkind IN ('r','p') AND n.nspname <> 'public'))
              AND (has_table_privilege(session_user,c.oid,'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,TRIGGER,REFERENCES')
                   OR has_any_column_privilege(session_user,c.oid,'SELECT,INSERT,UPDATE,REFERENCES'))
        ) AS no_indirect_write,
        has_schema_privilege(session_user,'public','USAGE')
            AND NOT has_schema_privilege(session_user,'public','USAGE WITH GRANT OPTION')
            AND has_database_privilege(session_user,current_database(),'CONNECT')
            AND NOT has_database_privilege(session_user,current_database(),'CONNECT WITH GRANT OPTION')
            AS limited_connection
    """)).mappings().one())


def database_scope_sql(subject="session_user"):
    """Aggregate effective database grants without disclosing any database name.

    Only consult the local shared catalogue. A grant is not proof of network access.
    Keep connection-enabled templates separate from other databases.
    """
    if subject not in {"session_user", "r.oid"}:
        raise ValueError("Invalid catalogue subject")
    return f"""
        SELECT count(*) FILTER (WHERE NOT datistemplate) AS other_databases,
               count(*) FILTER (WHERE NOT datistemplate AND can_connect) AS with_connect,
               count(*) FILTER (WHERE NOT datistemplate AND can_temp) AS with_temp,
               count(*) FILTER (WHERE NOT datistemplate AND can_create) AS with_create,
               count(*) FILTER (WHERE datistemplate AND can_connect) AS templates_with_connect
        FROM (
            SELECT d.datistemplate,
                has_database_privilege({subject},d.oid,'CONNECT') AS can_connect,
                has_database_privilege({subject},d.oid,'TEMP') AS can_temp,
                has_database_privilege({subject},d.oid,'CREATE') AS can_create
            FROM pg_catalog.pg_database d
            WHERE d.datallowconn AND d.datname <> current_database()
        ) db
    """


def database_scope(conn):
    return dict(conn.execute(text(database_scope_sql())).mappings().one())
