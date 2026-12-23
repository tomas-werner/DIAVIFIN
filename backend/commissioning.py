"""RC20: read-only commissioning of an EXISTING local SQLite recipe.
No production approval, no creation/repair of storage, no secrets in output.
Stop the server before inspection and keep the OS storage access restricted.
"""
import argparse
import json
import os
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from sqlalchemy import create_engine, inspect, select, func
from sqlalchemy.engine import make_url
from . import collaboration as c
from . import document_vault, financial_server  # register complete metadata
from .schema_guard import check_schema
from .restore_copy import verify
from .deployment import settings


def budget_path(conn, wid, members):
    """Check current routing and explicit ACLs without taking write locks."""
    from .workflow_builder import current
    from .write_access import catalog
    from .modules.governance.domain.workflow import routing_principal

    code = 'planning.scenario'
    rule = current(conn, wid)['rules'].get(code)
    if not rule or not rule['distinct']:
        return False
    family = catalog()[0][code]
    editors = {u for u, (role, families) in members.items()
               if role in ('editor', 'reviewer')
               and {'create', 'edit', 'submit'} <= set(families.get(family, []))}
    if not editors:
        return False

    def eligible(uid, form, action):
        role, families = members.get(uid, (None, {}))
        return role == 'reviewer' and action in families.get(catalog()[0][form], [])

    at = int(time.time())
    def actors(slot):
        for uid in members:
            principal = routing_principal(uid, code, rule, slot, at, eligible=eligible)
            if principal:
                yield {uid, principal}

    approvers = list(actors('approvers'))
    return any(review.isdisjoint(approve) and editors - review - approve
               for review in actors('reviewers') for approve in approvers)


def coverage(conn):
    """Aggregate only; count explicit grants, not their business suitability."""
    active = set(conn.execute(select(c.users.c.id).where(c.users.c.active.is_(True))).scalars())
    admins = set(conn.execute(select(c.users.c.id).where(c.users.c.active.is_(True), c.users.c.admin.is_(True))).scalars())
    enrolled = set(conn.execute(select(c.mfa_credentials.c.user_id)).scalars())
    # Validate dormant grants too. A role change or account reactivation
    # must not expose an unexamined policy after migration.
    from .read_access import canonical as read_policy
    from .write_access import canonical as write_policy
    memberships=[]
    for w,u,role in conn.execute(select(c.members)):
        if role not in c.ROLES:raise ValueError('Unknown workspace role')
        if u in active:memberships.append((w,u,role))
    reads={}
    writes={}
    for w,u,raw in conn.execute(select(c.read_policies)):
        p=json.loads(raw)
        reads[w,u]=read_policy(p['mode'],p['forms'],p['approved_only'],p.get('edit_snapshot'),p.get('years'))['mode']
    for w,u,raw in conn.execute(select(c.write_policies)):
        p=json.loads(raw)
        writes[w,u]=write_policy(p['families'],p['special'])['families']
    reviewers = set()
    editors = {}
    eligible = {}
    for w,u,r in memberships:
        # Require explicit policy even if compatibility defaults allow more.
        if (w,u) not in reads or (w,u) not in writes or r not in ('reviewer','editor'):
            continue
        if reads[w,u]!='full':continue
        eligible.setdefault(w,{})[u]=(r,writes[w,u])
        for family,acts in writes[w,u].items():
            grants=set(acts)
            if r=='reviewer' and {'review','approve'}<=grants:reviewers.add((w,u,family))
            if {'create','edit','submit'}<=grants:editors.setdefault((w,family),set()).add(u)
    spaces=set(conn.execute(select(c.spaces.c.id)).scalars())
    pairs={(w,family) for w,u,family in reviewers if editors.get((w,family),set())-{u}}
    separable={w for w,_ in pairs}
    budget={w for w,family in pairs if family=='17'}
    return {'active_accounts':len(active),'active_admins':len(admins),
            'active_without_mfa':len(active-enrolled),'active_memberships':len(memberships),
            'missing_read_policies':sum((w,u) not in reads for w,u,r in memberships),
            'missing_write_policies':sum((w,u) not in writes for w,u,r in memberships if r in ('editor','reviewer')),
            'workspaces_without_distinct_budget_review_candidate':len(spaces-budget),
            'workspaces_without_budget_path':sum(not budget_path(conn,w,eligible.get(w,{})) for w in spaces),
            'workspaces':len(spaces),'workspaces_without_distinct_review_candidate':len(spaces-separable)}


def source_from_config():
    value=os.getenv('DIAVIFIN_DATABASE_URL','')
    if not value:raise ValueError('Explicit SQLite recipe path required')
    url=make_url(value)
    if url.drivername!='sqlite' or url.host or url.query or not url.database or not Path(url.database).is_absolute():
        raise ValueError('Absolute SQLite path required; PostgreSQL has a separate recipe')
    return Path(url.database).resolve(strict=True)


def inspect_sqlite(source):
    """One read transaction for schema, integrity, history, receipts and coverage."""
    source=Path(source).resolve(strict=True)
    if not source.is_file():raise ValueError('Missing database file')
    def connect():
        raw=sqlite3.connect(source.as_uri()+'?mode=ro',uri=True,timeout=5)
        raw.execute('PRAGMA query_only=ON')
        return raw
    db=create_engine('sqlite://',creator=connect)
    try:
        with db.connect() as conn:
            conn.exec_driver_sql('BEGIN')
            try:
                if len(c.meta.tables)!=19 or set(inspect(conn).get_table_names())!=set(c.meta.tables):
                    raise ValueError('Unexpected pilot schema')
                schema=check_schema(conn,c.meta)
                counts=coverage(conn)
                raw=conn.connection.driver_connection
                integrity=verify(raw)
                return {'schema':schema,'integrity':integrity,'coverage':counts}
            finally:
                conn.rollback()
    finally:db.dispose()


EXTERNAL_GATES={
    'postgresql':'Execution PostgreSQL 16, migrations, RLS, performances, sauvegarde et restauration natives',
    'normalized':'Interconnexion relationnelle complete, migration des donnees et bascule validee',
    'accounting':'Plan comptable, mapping CGNC, fiscalite et rapprochement aux etats officiels',
    'business':'Recette MPI et autres societes, fichiers banque/notaire et workflows',
    'bi':'Power BI Desktop/Service, actualisation et confidentialite des exports',
    'security':'Audit independant, TLS reel, ACL OS, durcissement et protection des donnees',
    'operations':'Capacite cible, RPO/RTO, exercice de restauration hors site et supervision',
    'approval':'Formation, reception IT/metier et autorisation formelle de production',
}


def assess(source=None,require_configured=False):
    if os.getenv('DIAVIFIN_HOSTED_NEON_RECIPE')=='1':
        from .private_neon_host import assess_hosted
        if source is not None:
            return {'scope':'private_synthetic_neon','tls_recipe_precheck_passed':False,
                    'inspection_error_type':'ExplicitSQLiteSourceRefused','production_authorized':False}
        return assess_hosted()
    from .preflight import check
    diagnostics=check()
    checks={'runtime':diagnostics['runtime_ready'], 'ocr_fra_eng':diagnostics['ocr_french_english_ready'],
            'archive_key':diagnostics['archive_key_available'],'independent_backup_key':diagnostics['independent_backup_key_available'],
            'tls_recipe_profile':settings.tls,'mfa_mandatory':settings.require_mfa,
            'read_policy_mandatory':settings.require_read_policy,'write_policy_mandatory':settings.require_write_policy,
            'configured_source_match':False,'sqlite_schema_integrity':False,'accounts_configured':False,
            'all_active_mfa':False,'explicit_read_policies':False,'explicit_writer_policies':False,'review_candidates':False}
    detail=None;error=None
    try:
        if source is None:source=source_from_config()
        source=Path(source).resolve(strict=True)
        try:checks['configured_source_match']=source==source_from_config()
        except (OSError,ValueError):pass
        if require_configured and not checks['configured_source_match']:raise ValueError('Configured source mismatch')
        detail=inspect_sqlite(source);q=detail['coverage']
        checks.update(sqlite_schema_integrity=True,accounts_configured=q['active_admins']>0 and q['workspaces']>0,
                      all_active_mfa=q['active_accounts']>0 and not q['active_without_mfa'],
                      explicit_read_policies=q['active_memberships']>0 and not q['missing_read_policies'],
                      explicit_writer_policies=not q['missing_write_policies'],
                      review_candidates=q['workspaces']>0 and not q['workspaces_without_distinct_review_candidate'])
    except Exception as exc:
        # No path, names, DB contents, SQL statements, passwords or key bytes.
        error=type(exc).__name__
    return {'version':'3.0 RC32.1E','scope':'synthetic_sqlite_commissioning_only','checks':checks,
            'inspection':detail,'inspection_error_type':error,
            'tls_recipe_precheck_passed':all(checks.values()),'production_authorized':False,
            'external_gates':{k:{'status':'external_validation_required','description':v} for k,v in EXTERNAL_GATES.items()}}


def main():
    p=argparse.ArgumentParser(description='Read-only SQLite synthetic recipe precheck; never approves production')
    p.add_argument('--source',type=Path);p.add_argument('--require-ready',action='store_true');a=p.parse_args()
    report=assess(a.source,require_configured=a.require_ready)
    print(json.dumps(report,ensure_ascii=False,indent=2))
    return 1 if a.require_ready and not report['tls_recipe_precheck_passed'] else 0

if __name__=='__main__':raise SystemExit(main())
