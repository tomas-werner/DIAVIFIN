"""RC22: independently evidenced review-history rehearsal, never approval replay.
The frozen pilot remains authoritative. No runtime route, ACL grant or commit.
Only explicit catalogue rows matched to native server transitions are eligible.
"""
from collections import Counter, defaultdict
from datetime import datetime, timezone
from functools import lru_cache
import json
import re
from sqlalchemy import text
from . import normalized_bridge as b, legacy_normalization as legacy
from . import unified_projection as unified, migration_readback as readback
from .identity_migration import identifier, verified_target

FORM = 'workflow.review_event'
FIELDS = {'entity_schema','entity_table','record_id','actor_id','previous_status','new_status','comment','occurred_at'}
COLS = ('company_id','entity_schema','entity_table','record_id','actor_id','previous_status','new_status','comment','occurred_at')
TRANSITIONS = {('draft','submitted'),('submitted','reviewed'),('reviewed','approved'),('submitted','draft'),('reviewed','draft')}


def capture(conn, workspaces):
    """Select only transition evidence for catalogue-referenced records.
    Verify each against adjacent immutable workspace revisions; never expose
    the historical payloads or identity details in the aggregate report.
    """
    @lru_cache(maxsize=4)
    def version(wid, rev):
        r=conn.execute('SELECT actor_id,created,state FROM pilot_versions WHERE workspace_id=? AND revision=?',(wid,rev)).fetchone()
        if r is None:return None
        state=json.loads(r['state']); rows={}
        for form,records in state['rows'].items():
            for record in records:
                if record['id'] in rows:raise ValueError('Duplicate historical row identity')
                rows[record['id']]=(form,record)
        return r['actor_id'],r['created'],rows
    evidence=[]
    for wid,item in workspaces.items():
        references={r['values'].get('record_id') for r in item['state']['rows'].get(FORM,[]) if not r.get('deleted') and isinstance(r['values'].get('record_id'),str)}
        for rid in sorted(references):
            for e in conn.execute("SELECT record_id,revision,form_code,actor_id,created,action,payload FROM pilot_record_events WHERE workspace_id=? AND record_id=? AND action IN ('draft','submitted','reviewed','approved') ORDER BY revision",(wid,rid)):
                before=version(wid,e['revision']-1);after=version(wid,e['revision'])
                a=before[2].get(rid) if before else None;z=after[2].get(rid) if after else None
                if not a or not z or a[0]!=e['form_code'] or z[0]!=e['form_code']:continue
                p,q=a[1],z[1];pair=(p['status'],q['status'])
                if (pair not in TRANSITIONS or e['action']!=q['status'] or q!=json.loads(e['payload'])
                        or e['actor_id']!=after[0] or not before[1]<=e['created']<=after[1]
                        or not 0<e['revision']<=item['revision'] or p.get('deleted') or q.get('deleted')
                        or p.get('company')!=q.get('company') or p.get('year')!=q.get('year')):continue
                evidence.append({'workspace_id':wid,'record_id':rid,'revision':e['revision'],'form':e['form_code'],
                                 'actor_id':e['actor_id'],'created':e['created'],'previous_status':pair[0],
                                 'new_status':pair[1],'company':q.get('company'),'year':q.get('year'),
                                 'before_sha256':legacy.sha(p),'after_sha256':legacy.sha(q)})
    return {'events':evidence,'record_events_total':conn.execute('SELECT count(*) FROM pilot_record_events').fetchone()[0]}


def inventory(snap):
    data=snap['review_inventory'];seen=set();counts=Counter()
    if data['record_events_total']!=snap['tables']['pilot_record_events']['rows'] or len(data['events'])>data['record_events_total']:
        raise ValueError('Unreconciled review inventory')
    for e in data['events']:
        key=(e['workspace_id'],e['record_id'],e['revision'])
        item=snap['workspaces'].get(e['workspace_id'])
        if key in seen or not item or not 0<e['revision']<=item['revision'] or e['actor_id'] not in snap['identity']['users'] or (e['previous_status'],e['new_status']) not in TRANSITIONS:
            raise ValueError('Invalid review evidence identity')
        if type(e['created']) is not int or not 0<=e['created']<=253402300799 or any(not isinstance(e[k],str) or not re.fullmatch(r'[0-9a-f]{64}',e[k]) for k in ('before_sha256','after_sha256')):
            raise ValueError('Invalid review evidence timestamp or digest')
        seen.add(key);counts['native_transitions_matched_to_versions']+=1
    for item in snap['workspaces'].values():
        for r in item['state']['rows'].get(FORM,[]):
            counts['catalogue_rows']+=1;counts['archived_catalogue_rows']+=bool(r.get('deleted'))
    return {'scope':'private_review_inventory','counts':dict(counts),'native_record_events_preserved':data['record_events_total'],
            'historical_authorization_verified':False,'approval_replayed':False,'production_authorized':False}


def digest(snap,wid):
    item=snap['workspaces'][wid]
    return b.state_digest({'workspace_id':wid,'revision':item['revision'],'state':item['state'],
                           'identity':snap['identity'],'review_inventory':snap['review_inventory'],'tables':snap['tables']})


def prepare(snap,wid,binding):
    inventory(snap)
    if not isinstance(binding,dict) or set(binding)!={'workspace_id','source_digest','links'} or binding['workspace_id']!=wid or binding['source_digest']!=digest(snap,wid) or not isinstance(binding['links'],list):
        raise ValueError('Missing, stale or foreign review identity binding')
    item=snap['workspaces'][wid];state=item['state'];rev=item['revision'];p=unified.prepare(state,wid,rev)
    cid=p['legacy']['company_links']['company_source_id'];projected={r['source_id']:r for r in readback.business_rows(p)}
    users=snap['identity']['users'];members={uid for w,uid,_ in snap['identity']['memberships'] if w==wid}
    links={};subjects=set()
    for link in binding['links']:
        if not isinstance(link,dict) or set(link)!={'pilot_user_id','external_subject'}:raise ValueError('Invalid identity binding')
        uid,subject=(identifier(link[k]) for k in ('pilot_user_id','external_subject'))
        if uid in links or subject in subjects or uid not in members or not users.get(uid,{}).get('active'):
            raise ValueError('Ambiguous, inactive or unauthorized identity binding')
        links[uid]=subject;subjects.add(subject)
    native=defaultdict(list)
    for e in snap['review_inventory']['events']:
        if e['workspace_id']==wid:native[e['record_id']].append(e)
    counts=Counter();candidates=[];used=Counter()
    for r in state['rows'].get(FORM,[]):
        counts['source_rows']+=1
        if r.get('deleted'):counts['archived_preserve']+=1;continue
        v=r['values']
        try:
            if any(k not in FIELDS and not legacy.blank(x) for k,x in v.items()):raise ValueError('Unknown field')
            schema=identifier(v['entity_schema']);table=identifier(v['entity_table']);rid=identifier(v['record_id']);uid=identifier(v['actor_id'])
            pair=(v['previous_status'],v['new_status'])
            if pair not in TRANSITIONS:raise ValueError('Invalid transition')
            raw=v['occurred_at']
            if not isinstance(raw,str):raise ValueError('Missing timestamp')
            when=datetime.fromisoformat(raw.replace('Z','+00:00'))
            if when.tzinfo is None or when.microsecond:raise ValueError('Unqualified timestamp')
            when=when.astimezone(timezone.utc)
        except (ValueError,TypeError,KeyError,OverflowError):counts['invalid_preserve']+=1;continue
        if not legacy.blank(v.get('comment')):counts['comment_preserve']+=1;continue
        target=projected.get(rid); form=schema+'.'+table
        if r.get('company')!=cid or not target or target['table']!=form or form in {'core.company','core.company_group'}:
            counts['dependency_preserve']+=1;continue
        if uid not in links:counts['identity_preserve']+=1;continue
        matches=[e for e in native.get(rid,[]) if e['form']==form and e['actor_id']==uid and e['company']==cid and (e['year'] or '')==(r.get('year') or '') and (e['previous_status'],e['new_status'])==pair and datetime.fromtimestamp(e['created'],timezone.utc)==when]
        if len(matches)!=1:counts['unproven_or_ambiguous_preserve']+=1;continue
        e=matches[0];key=(rid,e['revision']);used[key]+=1
        candidates.append((key,{'source_id':r['id'],'source_sha256':legacy.sha(r),'native_revision':e['revision'],
                               'record_source_id':rid,'pilot_user_id':uid,'values':{'entity_schema':schema,'entity_table':table,'previous_status':pair[0],'new_status':pair[1],'comment':None,'occurred_at':when}}))
    planned=[]
    for key,r in candidates:
        if used[key]!=1:counts['duplicate_preserve']+=1
        else:planned.append(r);counts['candidate_rows']+=1
    if counts['source_rows']!=sum(v for k,v in counts.items() if k!='source_rows'):raise ValueError('Unreconciled review rows')
    return {'workspace_id':wid,'revision':rev,'source_state_sha256':b.state_digest(state),'projection':p,'links':links,'rows':planned,
            'report':{'counts':dict(counts),'source_of_truth':'pilot_register','approval_replayed':False,
                      'historical_authorization_verified':False,'permissions_transferred':False,'production_authorized':False}}


def target_values(conn,plan):
    company,ids=verified_target(conn,plan)
    target_users={};used=set()
    for uid,subject in plan['links'].items():
        candidates=conn.execute(text('''SELECT DISTINCT u.id FROM core.app_user u
            JOIN core.company_access a ON a.user_id=u.id
            JOIN core.company c ON c.id=a.company_id AND c.organization_id=a.organization_id
            JOIN core.organization_member m ON m.organization_id=a.organization_id AND m.user_id=a.user_id AND m.role_code=a.role_code
            WHERE u.external_subject=:s AND u.active AND m.active AND c.id=:c'''),{'s':subject,'c':company}).scalars().all()
        if len(candidates)!=1 or candidates[0] in used:raise ValueError('Target actor not uniquely authorized for company')
        target_users[uid]=candidates[0];used.add(candidates[0])
    return company,[{**r['values'],'company_id':company,'record_id':ids[r['record_source_id']],
                    'actor_id':target_users[r['pilot_user_id']]} for r in plan['rows']]


# Fixed table identifiers from the explicit normalized readback contract.
REVIEW_TARGETS=frozenset(readback.TABLES)-{'core.company','core.company_group','workflow.review_event'}


def verify_references(conn,company,values):
    """Check company-scoped target and current actor membership independently.

    This proves neither historical authorization nor approval replay.
    """
    for v in values:
        if v['company_id']!=company:
            raise ValueError('Review event company scope mismatch')
        table=v['entity_schema']+'.'+v['entity_table']
        if table not in REVIEW_TARGETS:
            raise ValueError('Review target table not allowed')
        if type(v['record_id']) is not int or v['record_id']<=0:
            raise ValueError('Invalid review target identity')
        if conn.execute(text('SELECT count(*) FROM '+table+' WHERE company_id=:c AND id=:id'),
                        {'c':company,'id':v['record_id']}).scalar_one()!=1:
            raise ValueError('Review target absent or outside company')
        if type(v['actor_id']) is not int or v['actor_id']<=0:
            raise ValueError('Invalid review actor identity')
        if conn.execute(text("""SELECT count(DISTINCT u.id) FROM core.app_user u
            JOIN core.company_access a ON a.user_id=u.id
            JOIN core.company c ON c.id=a.company_id AND c.organization_id=a.organization_id
            JOIN core.organization_member m ON m.organization_id=a.organization_id AND m.user_id=a.user_id AND m.role_code=a.role_code
            WHERE u.id=:id AND u.active AND m.active AND c.id=:c"""),
            {'c':company,'id':v['actor_id']}).scalar_one()!=1:
            raise ValueError('Review actor absent or outside company')


def verify(conn,company,expected):
    actual=conn.execute(text('SELECT id,'+','.join(COLS)+' FROM workflow.review_event WHERE company_id=:c'),{'c':company}).mappings().all()
    if len(actual)!=len(expected) or {r['id'] for r in actual}!=set(expected):raise ValueError('Review event cardinality mismatch')
    for r in actual:
        if any(not readback.equal(r[k],v) for k,v in expected[r['id']].items()):raise ValueError('Review event readback divergence')
    verify_references(conn,company,actual)
    return {'rows_checked':len(actual),'fields_checked':len(actual)*len(COLS)}


def _insert_synthetic(conn,company,values):
    if conn.execute(text('SELECT count(*) FROM workflow.review_event WHERE company_id=:c'),{'c':company}).scalar_one():raise ValueError('Review event target not empty')
    verify_references(conn,company,values)
    expected={}
    for v in values:
        if set(v)!=set(COLS) or v['company_id']!=company or v['actor_id'] is None or v['comment'] is not None or (v['previous_status'],v['new_status']) not in TRANSITIONS:raise ValueError('Invalid review recipe contract')
        bound={k:x.isoformat() if conn.dialect.name=='sqlite' and isinstance(x,datetime) else x for k,x in v.items()}
        rid=conn.execute(text('INSERT INTO workflow.review_event ('+','.join(COLS)+') VALUES ('+','.join(':'+k for k in COLS)+') RETURNING id'),bound).scalar_one()
        expected[rid]=v
    return expected


def inspect_frozen(path):
    """Read-only private aggregate report; no identities or record details."""
    import os
    from pathlib import Path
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
    import argparse
    from pathlib import Path
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--frozen-source',required=True,type=Path);args=parser.parse_args()
    try:print(json.dumps(inspect_frozen(args.frozen_source),ensure_ascii=False,indent=2))
    except (OSError,ValueError,KeyError,TypeError,ArithmeticError) as exc:
        print(json.dumps({'status':'blocked','error_type':type(exc).__name__,'production_authorized':False}));return 2
    return 0


if __name__=='__main__':raise SystemExit(main())
