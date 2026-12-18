"""Compare PostgreSQL object privileges by name, never by cluster-local OID.

Read-only catalogue queries for the disposable cumulative recovery drill.
No role passwords, role settings or login memberships are copied.
"""
from collections import Counter
from hashlib import sha256
import json

from tools.v51_cumulative_recovery import ROLES, require

# Include empty ACLs, owner and implicit defaults. Result ordering must not
# depend on role creation order, OIDs, or the database collation.
_QUERY = """
WITH ns AS (
    SELECT oid,nspname,nspowner,nspacl FROM pg_catalog.pg_namespace
    WHERE nspname !~ '^pg_' AND nspname NOT IN ('information_schema','public')
), objects(kind,ns,obj,part,owner,acl) AS (
    SELECT 'schema',nspname::text,'','',nspowner,
           coalesce(nspacl,acldefault('n',nspowner)) FROM ns
    UNION ALL
    SELECT CASE c.relkind WHEN 'S' THEN 'sequence' WHEN 'v' THEN 'view'
               WHEN 'm' THEN 'materialized_view' ELSE 'table' END,
           n.nspname,c.relname,'',c.relowner,coalesce(c.relacl,
            CASE WHEN c.relkind='S' THEN acldefault('s',c.relowner)
                 ELSE acldefault('r',c.relowner) END)
    FROM pg_class c JOIN ns n ON n.oid=c.relnamespace
    WHERE c.relkind IN ('r','p','v','m','f','S')
    UNION ALL
    SELECT 'column',n.nspname,c.relname,a.attname,c.relowner,a.attacl
    FROM pg_class c JOIN ns n ON n.oid=c.relnamespace JOIN pg_attribute a ON a.attrelid=c.oid
    WHERE c.relkind IN ('r','p','v','m','f') AND a.attnum>0 AND NOT a.attisdropped
    UNION ALL
    SELECT 'routine',n.nspname,p.proname,pg_get_function_identity_arguments(p.oid),
           p.proowner,coalesce(p.proacl,acldefault('f',p.proowner))
    FROM pg_proc p JOIN ns n ON n.oid=p.pronamespace
    UNION ALL
    SELECT 'type',n.nspname,t.typname,'',t.typowner,coalesce(t.typacl,acldefault('T',t.typowner))
    FROM pg_type t JOIN ns n ON n.oid=t.typnamespace
    UNION ALL
    SELECT 'default',coalesce(n.nspname::text,''),d.defaclobjtype::text,'',
           d.defaclrole,d.defaclacl
    FROM pg_default_acl d LEFT JOIN pg_namespace n ON n.oid=d.defaclnamespace
)
SELECT kind,ns,obj,part,pg_get_userbyid(owner)::text,
    CASE WHEN a.grantee=0 THEN 'PUBLIC' WHEN a.grantee IS NOT NULL THEN pg_get_userbyid(a.grantee)::text END,
    CASE WHEN a.grantor IS NOT NULL THEN pg_get_userbyid(a.grantor)::text END,
    a.privilege_type,a.is_grantable
FROM objects LEFT JOIN LATERAL aclexplode(acl) AS a ON true
"""


def inventory(conn):
    """Only roles and owners of the known technical fixture may be referenced."""
    with conn.transaction():
        conn.execute('SET LOCAL search_path = pg_catalog')
        rows = conn.execute(_QUERY).fetchall()
    principals = set()
    for _, _, _, _, owner, grantee, grantor, privilege, grantable in rows:
        require(owner == 'diavifin_test', 'Unexpected fixture object owner')
        if grantee is None:
            require(grantor is privilege is grantable is None, 'Invalid empty privilege')
            continue
        require(grantor == owner and grantee in ROLES | {owner, 'PUBLIC'},
                'Unexpected grantor or grantee in fixture')
        if grantee in ROLES:
            principals.add(grantee)
    require(principals == ROLES, 'Missing technical grantees')
    keys = {row[:5] for row in rows}
    counts = dict(sorted(Counter(k[0] for k in keys).items()))
    require(counts.get('table') == 162 and counts.get('view') == 28 and
            counts.get('column', 0) >= 2507 and counts.get('routine', 0) > 0,
            'Incomplete catalogue for privilege comparison')
    encoded = sorted(json.dumps(row, ensure_ascii=True, separators=(',', ':')) for row in rows)
    return dict(objects=counts, privileges=sum(r[5] is not None for r in rows),
                technical_grantees=len(principals),
                sha256=sha256('\n'.join(encoded).encode()).hexdigest())


def check(conn, expected):
    require(inventory(conn) == expected, 'Restored object privileges differ')


def verify_restored(conn, expected):
    """Any changed or extra grant must be detected. Roll back each control."""
    check(conn, expected)
    changes = (
        'REVOKE SELECT ON accounting.account FROM diavifin_sage_reader',
        'GRANT UPDATE (name) ON accounting.account TO diavifin_sage_reader',
        'GRANT SELECT ON cloud4.login_scope TO PUBLIC',
        'GRANT USAGE ON SCHEMA cloud4 TO diavifin_sage_reader',
    )
    for statement in changes:
        with conn.transaction(force_rollback=True):
            conn.execute(statement)
            try:
                check(conn, expected)
            except ValueError as exc:
                if str(exc) != 'Restored object privileges differ':
                    raise
            else:
                raise ValueError('Privilege change not detected')
    check(conn, expected)
    return dict(**expected, verified=True, negative_controls=len(changes),
                scope='application_schemas_and_default_acl',
                global_memberships_replayed=False, production_authorized=False)
