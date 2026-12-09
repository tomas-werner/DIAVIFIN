"""RC22 offline explicit identity preflight. Read-only, recipe only, no HTTP route.
Never creates users, transfers roles, matches names/emails or persists preferences.
"""
import argparse
import json
import os
import re
from pathlib import Path
from sqlalchemy import create_engine, text
from . import identity_migration as im, unified_projection as unified
from . import normalized_bridge as bridge
from .pg_recipe_url import recipe_url


def prepare(snap, binding):
    im.inventory(snap)
    if not isinstance(binding,dict) or set(binding)!={'workspace_id','source_digest','target_company_id','links'}:
        raise ValueError('Invalid private binding contract')
    wid=im.identifier(binding['workspace_id'])
    if wid not in snap['workspaces'] or binding['source_digest']!=im.digest(snap,wid):
        raise ValueError('Missing or stale source binding')
    company=binding['target_company_id']
    if not isinstance(company,str) or not re.fullmatch(r'[1-9][0-9]{0,18}',company) or int(company)>9223372036854775807:
        raise ValueError('Invalid explicit company identifier')
    source=snap['workspaces'][wid];identity=snap['identity']
    members={uid:role for w,uid,role in identity['memberships'] if w==wid and identity['users'][uid]['active']}
    if not isinstance(binding['links'],list) or not binding['links'] or len(binding['links'])>len(members):
        raise ValueError('Empty or invalid explicit binding')
    links={};subjects=set()
    for link in binding['links']:
        if not isinstance(link,dict) or set(link)!={'pilot_user_id','external_subject','expected_target_roles'}:
            raise ValueError('Invalid identity link contract')
        uid=im.identifier(link['pilot_user_id']);subject=im.identifier(link['external_subject'])
        roles=link['expected_target_roles']
        if (uid not in members or uid in links or subject in subjects or not isinstance(roles,list) or not roles or
            any(not isinstance(r,str) or r not in {'admin','analyst','reviewer','director','partner','auditor'} for r in roles) or len(set(roles))!=len(roles)):
            raise ValueError('Invalid, duplicate or inactive identity binding')
        links[uid]={'external_subject':subject,'roles':set(roles)};subjects.add(subject)
    return {'workspace_id':wid,'revision':source['revision'],'source_state_sha256':bridge.state_digest(source['state']),
            'projection':unified.prepare(source['state'],wid,source['revision']), 'expected_company':int(company),
            'links':links,'active_members':len(members)}


def verify(conn, plan):
    company,_=im.verified_target(conn,plan)
    if company!=plan['expected_company']:
        raise ValueError('Target company mismatch')
    used=set()
    for link in plan['links'].values():
        # Explicitly compare ALL current active target roles. No implicit role
        # equivalence or grant: expected roles are independently operator reviewed.
        rows=conn.execute(text('''SELECT DISTINCT u.id,a.role_code
           FROM core.app_user u JOIN core.company_access a ON a.user_id=u.id
           JOIN core.company c ON c.id=a.company_id AND c.organization_id=a.organization_id
           JOIN core.organization_member m ON m.organization_id=a.organization_id AND m.user_id=a.user_id AND m.role_code=a.role_code
           WHERE u.external_subject=:subject AND u.active AND m.active AND c.active AND c.id=:company'''),
           {'subject':link['external_subject'],'company':company}).mappings().all()
        ids={r['id'] for r in rows}
        if len(ids)!=1 or ids&used or {r['role_code'] for r in rows}!=link['roles']:
            raise ValueError('Target active identity or role set mismatch')
        used.update(ids)
    return {'scope':'explicit_identity_preflight','active_source_members':plan['active_members'],
            'verified_bindings':len(used),'unbound_active_members':plan['active_members']-len(used),
            'all_active_members_bound':len(used)==plan['active_members'], 'projection_readback_verified':True,
            'role_sets_verified':True,'identity_owner_independently_verified':False,
            'form_permissions_verified':False,'permissions_transferred':False,
            'credentials_exported':False,'preferences_written':False,'production_authorized':False}


def private_file(path, maximum=None):
    from .cloud_backup import private_dir
    p=Path(path)
    if not p.is_absolute() or p.is_symlink() or not p.is_file():raise ValueError('Absolute private file required')
    p=p.resolve(strict=True);private_dir(p.parent)
    if os.name=='posix' and (p.stat().st_uid!=os.geteuid() or p.stat().st_mode&0o077):raise ValueError('Private file permissions required')
    if maximum is not None and p.stat().st_size>maximum:raise ValueError('File too large')
    return p


def inspect_frozen(source,binding_path,url):
    from .migration_preservation import full_snapshot
    from .recovery_drill import fingerprint
    from sqlalchemy import inspect
    if os.getenv('DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST')!='1':raise ValueError('Explicit recipe opt-in required')
    u=recipe_url(url)
    source=private_file(source);binding_path=private_file(binding_path,1048576)
    if any(Path(str(source)+s).exists() for s in ('-wal','-shm','-journal')):raise ValueError('Standalone frozen source required')
    before=fingerprint(source);binding_before=fingerprint(binding_path)
    plan=prepare(full_snapshot(source),json.loads(binding_path.read_text(encoding='utf-8')))
    engine=create_engine(u,hide_parameters=True,connect_args={'connect_timeout':5})
    try:
        with engine.begin() as conn:
            conn.execute(text('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY'))
            conn.execute(text("SET LOCAL statement_timeout = '60s'"))
            conn.execute(text("SET LOCAL lock_timeout = '5s'"))
            if conn.execute(text('SELECT current_database()')).scalar_one()!=u.database or any(n.startswith('pilot_') for n in inspect(conn).get_table_names(schema='public')):
                raise ValueError('Wrong target database')
            report=verify(conn,plan)
        if fingerprint(source)!=before or fingerprint(binding_path)!=binding_before or any(Path(str(source)+s).exists() for s in ('-wal','-shm','-journal')):
            raise ValueError('Frozen files changed during preflight')
        return {**report,'source_unchanged':True,'postgresql_executed':True,'read_only':True}
    finally:engine.dispose()


def draft_binding(source, wid, output):
    """Private template only: explicit target IDs and roles must be filled by IT."""
    from .migration_preservation import full_snapshot
    from .recovery_drill import fingerprint
    from .cloud_backup import private_dir
    source=private_file(source);output=Path(output)
    if not output.is_absolute() or output.is_symlink():raise ValueError('Private output path required')
    parent=private_dir(output.parent);output=parent/output.name
    if any(Path(str(source)+s).exists() for s in ('-wal','-shm','-journal')):raise ValueError('Standalone frozen source required')
    before=fingerprint(source);snap=full_snapshot(source);im.inventory(snap)
    if wid not in snap['workspaces']:raise ValueError('Source workspace absent')
    ids=snap['identity'];links=[{'pilot_user_id':uid,'external_subject':'','expected_target_roles':[]} for w,uid,_ in ids['memberships'] if w==wid and ids['users'][uid]['active']]
    result={'workspace_id':wid,'source_digest':im.digest(snap,wid),'target_company_id':'','links':links}
    if fingerprint(source)!=before or any(Path(str(source)+s).exists() for s in ('-wal','-shm','-journal')):raise ValueError('Source changed')
    fd=os.open(output,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    with os.fdopen(fd,'w',encoding='utf-8') as f:json.dump(result,f,ensure_ascii=False,indent=2)
    return {'private_template_created':True,'active_members':len(links),'source_unchanged':True,'production_authorized':False}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--frozen-source',required=True,type=Path)
    group=parser.add_mutually_exclusive_group(required=True);group.add_argument('--private-binding',type=Path);group.add_argument('--draft-output',type=Path)
    parser.add_argument('--workspace-id');a=parser.parse_args()
    try:
        if a.draft_output:
            if not a.workspace_id:raise ValueError('Workspace required')
            report=draft_binding(a.frozen_source,a.workspace_id,a.draft_output)
        else:
            if a.workspace_id:raise ValueError('Use binding workspace')
            report=inspect_frozen(a.frozen_source,a.private_binding,os.environ.get('DIAVIFIN_BINDING_RECIPE_URL',''))
    except Exception:
        # Neither credentials, source identities nor error statements in logs.
        print(json.dumps({'status':'blocked_preflight','production_authorized':False}));return 2
    print(json.dumps(report,indent=2));return 0

if __name__=='__main__':raise SystemExit(main())
