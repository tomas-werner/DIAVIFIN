"""RC22: offline identity inventory and conditional work-log SQL rehearsal.

No login provisioning, password/MFA transfer, ACL grant, historical approval or
production writes. Private explicit bindings must be verified by the operator.
Only a synthetic, already projected, disposable target may be used for writes.
"""
import argparse
from collections import Counter
from datetime import date
import json
import os
from pathlib import Path
import re
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import make_url
from . import normalized_bridge as b, legacy_normalization as legacy
from . import unified_projection as unified, migration_readback as readback

FORM = 'workflow.work_log'
DIRECTORY = 'local.collaborator'
ACTOR_FIELDS = {'pilot_versions': ('actor_id',), 'pilot_record_events': ('actor_id',),
                'pilot_admin_events': ('actor_id',), 'pilot_workflow_policies': ('actor_id',),
                'pilot_team_tasks': ('assignee','creator','submitted_by','approved_by'),
                'pilot_team_events': ('actor',), 'pilot_vault_documents': ('actor_id',),
                'pilot_vault_events': ('actor_id',), 'pilot_financial_proofs': ('actor_id',)}
FIELDS = {'task_id','collaborator_id','work_date','summary','minutes','next_step','source_document_id'}
COLS = ('company_id','fiscal_year_id','task_id','collaborator_id','work_date','summary',
        'minutes','next_step','source_document_id','validation_status','created_by','updated_by','deleted_at','row_version')


def task_eligibility(conn, memberships, users):
    """Apply team_work.eligible semantics on the frozen SQLite source."""
    from . import read_access, write_access
    from .deployment import settings
    family=write_access.catalog()[0]['workflow.task']
    reads={(w,u):raw for w,u,raw in conn.execute('SELECT workspace_id,user_id,policy FROM pilot_read_policies')}
    writes={(w,u):raw for w,u,raw in conn.execute('SELECT workspace_id,user_id,policy FROM pilot_write_policies')}
    eligible=[]
    for wid,uid,role in memberships:
        if role not in ('editor','reviewer') or not users.get(uid,{}).get('active'):
            continue
        key=(wid,uid)
        try:
            if key in reads:
                r=json.loads(reads[key])
                policy=read_access.canonical(r['mode'],r['forms'],r['approved_only'],r.get('edit_snapshot'),r.get('years'))
                if policy['mode']!='full':continue
            elif settings.require_read_policy:continue
            if key in writes:
                w=json.loads(writes[key])
                policy=write_access.canonical(w['families'],w['special'])
                if not {'edit','submit'}<=set(policy['families'].get(family,[])):continue
            elif settings.require_write_policy:continue
        except (ValueError,TypeError,KeyError,AttributeError,RecursionError):
            continue
        eligible.append(key)
    return eligible


def capture(conn):
    """Called in the same read transaction as the verified frozen snapshot.
    Never select a password, MFA secret, login, name, email or session token.
    """
    users = {r[0]: {'active': bool(r[1]), 'admin': bool(r[2])}
             for r in conn.execute('SELECT id,active,admin FROM pilot_users ORDER BY id')}
    memberships = [tuple(r) for r in conn.execute('SELECT workspace_id,user_id,role FROM pilot_memberships ORDER BY workspace_id,user_id')]
    actor_counts = {}
    for table, fields in ACTOR_FIELDS.items():
        for field in fields:
            counts = conn.execute(f'SELECT count(t.{field}), count(u.id), coalesce(sum(CASE WHEN u.active=0 THEN 1 ELSE 0 END),0) FROM {table} t LEFT JOIN pilot_users u ON u.id=t.{field}').fetchone()
            if counts[0] != counts[1]: raise ValueError('Historical actor reference absent')
            actor_counts[table+'.'+field] = {'references':counts[0], 'inactive_actor_references':counts[2]}
    return {'users':users, 'memberships':memberships, 'actor_counts':actor_counts,
            'task_eligible':task_eligibility(conn,memberships,users)}


def digest(snap, wid):
    item = snap['workspaces'][wid]
    # Bind an explicit correspondence to the exact source revision AND the
    # current users, memberships and policy contents. Never output this plan.
    return b.state_digest({'workspace_id':wid,'revision':item['revision'], 'state':item['state'],
                           'identity':snap['identity'], 'tables':snap['tables']})


def inventory(snap):
    ids=snap['identity']; users=ids['users']; memberships=ids['memberships']; counts=Counter()
    for wid, uid, role in memberships:
        if wid not in snap['workspaces'] or uid not in users or role not in {'viewer','editor','reviewer'}:
            raise ValueError('Invalid source membership')
        counts['memberships']+=1
        counts['inactive_memberships']+=not users[uid]['active']
    for item in snap['workspaces'].values():
        rows=item['state']['rows']
        for r in rows.get(DIRECTORY,[]):
            counts['directory_records']+=1
            counts['active_directory_records']+=not r.get('deleted') and r['values'].get('active') is True
        for r in rows.get(FORM,[]):
            counts['work_log_records']+=1
            counts['archived_work_logs']+=bool(r.get('deleted'))
    return {'scope':'private_identity_inventory','users':len(users),'active_users':sum(u['active'] for u in users.values()),
            'inactive_users':sum(not u['active'] for u in users.values()),'administrator_accounts':sum(u['admin'] for u in users.values()),
            'counts':dict(counts),'historical_actor_references':ids['actor_counts'], 'implicit_identity_matching':False,
            'credentials_exported':False,'permissions_transferred':False,'production_authorized':False}


def identifier(value):
    if not isinstance(value,str) or not value or value.strip()!=value or len(value)>512 or '\x00' in value:
        raise ValueError('Invalid explicit identity')
    return value


def prepare(snap, wid, binding):
    """Rebuild private plan from source and explicit, revision-bound links.
    A directory ID is not a pilot user ID; never match names or emails.
    Current membership is a prerequisite, NOT historical authorization proof.
    """
    inventory(snap)
    if not isinstance(binding,dict) or set(binding)!={'workspace_id','source_digest','links'} or binding['workspace_id']!=wid or binding['source_digest']!=digest(snap,wid) or not isinstance(binding['links'],list):
        raise ValueError('Missing, stale or foreign identity binding')
    item=snap['workspaces'][wid]; state=item['state']; rev=item['revision']; identity=snap['identity']
    p=unified.prepare(state,wid,rev); cid=p['legacy']['company_links']['company_source_id']
    projected={r['source_id']:r for r in readback.business_rows(p)}
    rows=state['rows']; directory={r['id']:r for r in rows.get(DIRECTORY,[]) if not r.get('deleted')}
    members={uid:role for w,uid,role in identity['memberships'] if w==wid}
    links={}; pilot_ids=set(); subjects=set()
    for link in binding['links']:
        if not isinstance(link,dict) or set(link)!={'directory_id','pilot_user_id','external_subject'}:
            raise ValueError('Invalid binding contract')
        local,uid,subject=(identifier(link[k]) for k in ('directory_id','pilot_user_id','external_subject'))
        if local in links or uid in pilot_ids or subject in subjects:
            raise ValueError('Ambiguous identity binding')
        r=directory.get(local); account=identity['users'].get(uid)
        if not r or r['values'].get('active') is not True or r.get('company') or r.get('year') or not account or not account['active'] or uid not in members:
            raise ValueError('Inactive, absent or out-of-workspace identity')
        links[local]={'pilot_user_id':uid,'external_subject':subject};pilot_ids.add(uid);subjects.add(subject)
    eligible={user for workspace,user in identity.get("task_eligible",[]) if workspace==wid}
    assignments=[]
    deferred=0
    for task in rows.get('workflow.task', []):
        uid=task.get('pilot_assignee')
        if not uid or task.get('deleted'):
            continue
        local=task['values'].get('collaborator_id')
        candidate=projected.get(task['id'])
        if (not candidate or candidate['table']!='workflow.task' or not local or
                links.get(local,{}).get('pilot_user_id')!=uid or members.get(uid) not in ('editor','reviewer') or uid not in eligible):
            deferred+=1
            continue
        assignments.append(dict(task_id=task['id'],directory_id=local,fiscal_year_id=task['year']))
    planned=[]; counts=Counter()
    for r in rows.get(FORM,[]):
        counts['source_rows']+=1
        if r.get('deleted'):
            counts['archived_preserve']+=1;continue
        v=r['values']; fy=r.get('year'); task=projected.get(v.get('task_id'))
        year=projected.get(fy)
        if r.get('company')!=cid or not year or year['table']!='core.fiscal_year' or not task or task['table']!='workflow.task' or task['references'].get('fiscal_year_id')!=fy:
            counts['dependency_preserve']+=1;continue
        if not legacy.blank(v.get('source_document_id')):
            counts['document_preserve']+=1;continue
        if v.get('collaborator_id') not in links:
            counts['identity_preserve']+=1;continue
        try:
            if any(k not in FIELDS and not legacy.blank(x) for k,x in v.items()):raise ValueError('Unknown field')
            raw=v.get('work_date')
            if not isinstance(raw,str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}',raw):raise ValueError('Invalid date')
            work_date=date.fromisoformat(raw)
            if not year['values']['start_date']<=work_date<=year['values']['end_date']:raise ValueError('Outside fiscal year')
            minutes=v.get('minutes')
            if legacy.blank(minutes):minutes=None
            else:
                if isinstance(minutes,bool) or not re.fullmatch(r'\d{1,4}',str(minutes)) or not 0<=int(minutes)<=1440:raise ValueError('Invalid minutes')
                minutes=int(minutes)
            values={'work_date':work_date,'summary':legacy.exact(v,'summary',12000),
                    'minutes':minutes,'next_step':legacy.exact(v,'next_step',12000,True),
                    'source_document_id':None,'validation_status':'draft','created_by':None,
                    'updated_by':None,'deleted_at':None,'row_version':1}
        except (ValueError,TypeError,KeyError):
            counts['invalid_preserve']+=1;continue
        planned.append({'source_id':r['id'],'source_status':r['status'],'sha256':legacy.sha(r),
                        'task_id':v['task_id'],'fiscal_year_id':fy,'directory_id':v['collaborator_id'],'values':values})
        counts['candidate_rows']+=1
    if counts['source_rows']!=sum(v for k,v in counts.items() if k!='source_rows'):raise ValueError('Unreconciled work-log inventory')
    return {'workspace_id':wid,'revision':rev,'source_state_sha256':b.state_digest(state),'projection':p,
            'links':links,'rows':planned,'assignments':assignments,
            'report':{'assignment_candidates':len(assignments),'deferred_assignments':deferred,'counts':dict(counts),'explicit_bindings':len(links),
            'source_of_truth':'pilot_register','approval_transfer':False,'permission_transfer':False,
            'historical_authorization_verified':False,'production_authorized':False}}


def verified_target(conn, plan):
    """Resolve existing normalized IDs using exact bridge provenance and readback."""
    args={'w':plan['workspace_id'],'r':plan['revision']}
    manifest=conn.execute(text('SELECT company_id,source_revision,source_state_sha256 FROM pilot_bridge.projection_manifest WHERE workspace_id=:w'),args).mappings().one_or_none()
    if not manifest or manifest['source_revision']!=args['r'] or manifest['source_state_sha256']!=plan['source_state_sha256']:
        raise ValueError('Target projection is stale or absent')
    company=manifest['company_id']; p=plan['projection']; ids={}
    actual={r['source_id']:r for r in conn.execute(text('SELECT source_id,source_revision,target_table,target_id,source_status,row_sha256 FROM pilot_bridge.source_map WHERE workspace_id=:w'),args).mappings()}
    # The independent legacy readback checks every mapped business table,
    # optional NULL links and protected data before any work log is prepared.
    for r in readback.mapped_rows(p):
        a=actual.get(r['source_id'])
        if not a or (a['source_revision'],a['target_table'],a['source_status'],a['row_sha256'])!=(args['r'],r['table'],r['source_status'],r['sha256']):
            raise ValueError('Target provenance mismatch')
        ids[r['source_id']]=a['target_id']
    if ids[p['legacy']['company_links']['company_source_id']]!=company:raise ValueError('Target company mismatch')
    readback.verify(conn,p,ids,company)
    return company,ids


def _resolve(conn, plan):
    """Resolve explicit users, without provisioning or granting rights."""
    company,ids=verified_target(conn,plan)
    target_users={};used=set()
    for local, link in plan['links'].items():
        candidates=conn.execute(text('''SELECT DISTINCT u.id FROM core.app_user u
            JOIN core.company_access a ON a.user_id=u.id
            JOIN core.company c ON c.id=a.company_id AND c.organization_id=a.organization_id
            JOIN core.organization_member m ON m.organization_id=a.organization_id AND m.user_id=a.user_id AND m.role_code=a.role_code
            WHERE u.external_subject=:s AND u.active AND m.active AND c.id=:c'''),{'s':link['external_subject'],'c':company}).scalars().all()
        if len(candidates)!=1 or candidates[0] in used:raise ValueError('Target identity not uniquely authorized for company')
        target_users[local]=candidates[0];used.add(candidates[0])
    return company,ids,target_users


def target_values(conn, plan):
    company,ids,target_users=_resolve(conn,plan)
    values=[{**r['values'],'company_id':company,'task_id':ids[r['task_id']],
             'fiscal_year_id':ids[r['fiscal_year_id']],'collaborator_id':target_users[r['directory_id']]} for r in plan['rows']]
    return company,values


def _assign_synthetic(conn, plan):
    """Run after explicit resolution and before the enclosing mandatory rollback."""
    if plan['report']['deferred_assignments']:
        raise ValueError('Unresolved pilot task identity')
    company,ids,users=_resolve(conn,plan)
    for task in plan['assignments']:
        params=dict(company=company,task=ids[task['task_id']],year=ids[task['fiscal_year_id']],
                    directory=ids[task['directory_id']],uid=users[task['directory_id']])
        stmt=text("""UPDATE workflow.task SET assigned_to=:uid
            WHERE company_id=:company AND id=:task AND fiscal_year_id=:year
              AND collaborator_id=:directory AND assigned_to IS NULL
              AND validation_status='draft' RETURNING assigned_to""")
        if conn.execute(stmt,params).scalar_one_or_none()!=params['uid']:
            raise ValueError('Unverified task assignment')
        if conn.execute(text('SELECT assigned_to FROM workflow.task WHERE company_id=:company AND id=:task'),
                        params).scalar_one()!=params['uid']:
            raise ValueError('Task assignment readback mismatch')
    return len(plan['assignments'])


def verify(conn, company, expected):
    actual=conn.execute(text('SELECT id,'+','.join(COLS)+' FROM workflow.work_log WHERE company_id=:c'),{'c':company}).mappings().all()
    if len(actual)!=len(expected) or {r['id'] for r in actual}!=set(expected):raise ValueError('Work-log readback cardinality')
    for r in actual:
        if any(not readback.equal(r[k],v) for k,v in expected[r['id']].items()):raise ValueError('Work-log readback divergence')
    return {'rows_checked':len(actual),'fields_checked':len(actual)*len(COLS)}


def _insert_synthetic(conn, company, values):
    if conn.execute(text('SELECT count(*) FROM workflow.work_log WHERE company_id=:c'),{'c':company}).scalar_one():raise ValueError('Work-log target not empty')
    expected={}
    for v in values:
        if set(v)!=set(COLS) or v['company_id']!=company or v['validation_status']!='draft' or any(v[k] is not None for k in ('source_document_id','created_by','updated_by','deleted_at')):
            raise ValueError('Invalid documentary target contract')
        bound={k:x.isoformat() if conn.dialect.name=='sqlite' and isinstance(x,date) else x for k,x in v.items()}
        rid=conn.execute(text('INSERT INTO workflow.work_log ('+','.join(COLS)+') VALUES ('+','.join(':'+k for k in COLS)+') RETURNING id'),bound).scalar_one()
        expected[rid]=v
    return expected


def postgres_synthetic(snap, wid, binding, url):
    """Synthetic operator recipe: pre-projected local target; always rolls back."""
    u=make_url(url)
    if os.getenv('DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST')!='1' or u.drivername!='postgresql+psycopg' or not re.fullmatch(r'diavifin_test_[a-z0-9_]{1,40}',u.database or '') or u.host!='127.0.0.1' or u.query:
        raise ValueError('Local disposable PostgreSQL recipe required')
    plan=prepare(snap,wid,binding);engine=create_engine(u,hide_parameters=True)
    try:
        with engine.connect() as conn:
            tx=conn.begin()
            try:
                conn.execute(text('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ'))
                if conn.execute(text('SELECT current_database()')).scalar_one()!=u.database or any(n.startswith('pilot_') for n in inspect(conn).get_table_names(schema='public')):
                    raise ValueError('Wrong target database')
                conn.execute(text('LOCK TABLE workflow.work_log IN ACCESS EXCLUSIVE MODE'))
                company, values=target_values(conn,plan)
                assigned=_assign_synthetic(conn,plan)
                expected=_insert_synthetic(conn,company,values); proof=verify(conn,company,expected)
                proof['assignments_verified']=assigned
            finally:tx.rollback()
        return {**plan['report'],**proof,'rolled_back':True,'postgresql_executed':True,'production_authorized':False}
    finally:engine.dispose()


def inspect_frozen(path):
    """Read-only aggregate inventory; no secrets or user IDs in output."""
    from .migration_preservation import full_snapshot
    from .cloud_backup import private_dir
    from .recovery_drill import fingerprint
    p=Path(path)
    if not p.is_absolute() or p.is_symlink() or not p.is_file():raise ValueError('Private frozen source required')
    p=p.resolve(strict=True);private_dir(p.parent)
    if os.name=='posix' and (p.stat().st_uid!=os.geteuid() or p.stat().st_mode&0o077):raise ValueError('Private source permissions required')
    if any(Path(str(p)+s).exists() for s in ('-wal','-shm','-journal')):raise ValueError('Standalone frozen source required')
    before=fingerprint(p);report=inventory(full_snapshot(p))
    if fingerprint(p)!=before or any(Path(str(p)+s).exists() for s in ('-wal','-shm','-journal')):raise ValueError('Source changed during inventory')
    return {**report,'verified_pilot_snapshot':True,'source_unchanged':True,'postgresql_executed':False}


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--frozen-source',required=True,type=Path);args=parser.parse_args()
    try:print(json.dumps(inspect_frozen(args.frozen_source),ensure_ascii=False,indent=2))
    except (OSError,ValueError,KeyError,TypeError,ArithmeticError) as exc:
        print(json.dumps({'status':'blocked','error_type':type(exc).__name__,'production_authorized':False}));return 2
    return 0


if __name__=='__main__':raise SystemExit(main())
