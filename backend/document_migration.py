"""RC22: offline document inventory and synthetic metadata SQL rehearsal.
The encrypted vault remains authoritative. No file copying, external storage,
ACL conversion, author attribution, or production writes are supported.
"""
from collections import Counter
from datetime import date, datetime, timezone
from hashlib import sha256
import argparse
import json
import re
from pathlib import Path
from sqlalchemy import text
from . import normalized_bridge as b, legacy_normalization as legacy
from . import unified_projection as unified, migration_readback as readback
from .identity_migration import identifier, verified_target
from .document_limits import MAX_DOCUMENT_BYTES

FORM = 'documents.document'
FIELDS = {'period_id','document_type','title','file_name','storage_key','mime_type',
          'size_bytes','sha256','issued_on','received_on','confidential','uploaded_by','created_at'}
COLS = ('company_id','period_id','document_type','title','file_name','storage_key',
        'mime_type','size_bytes','sha256','issued_on','received_on','confidential',
        'uploaded_by','created_at','deleted_at')
VAULT_COLS = ('workspace_id','id','name','category','scope','reference','record_id','year_id',
              'sha256','size','media_type','created','actor_id','withdrawn')


def capture(conn):
    """Called after cryptographic vault verification, in the same read transaction.
    No ciphertext, key identifier, nonce, decrypted bytes, or event text retained.
    """
    docs = [dict(r) for r in conn.execute('SELECT '+','.join(VAULT_COLS)+' FROM pilot_vault_documents ORDER BY workspace_id,id')]
    events = conn.execute('SELECT count(*) FROM pilot_vault_events').fetchone()[0]
    return {'documents':docs,'events':events}


def inventory(snap):
    counts=Counter(); docs=snap['document_inventory']['documents']; seen=set()
    for d in docs:
        ident=(d['workspace_id'],d['id'])
        if ident in seen or d['workspace_id'] not in snap['workspaces'] or d['scope'] not in {'team','reviewers'}:
            raise ValueError('Invalid vault identity or scope')
        seen.add(ident); counts['vault_documents']+=1
        counts['withdrawn_documents']+=bool(d['withdrawn'])
        counts['reviewer_only_documents']+=d['scope']=='reviewers'
    for item in snap['workspaces'].values():
        for r in item['state']['rows'].get(FORM,[]):
            counts['catalogue_rows']+=1;counts['archived_catalogue_rows']+=bool(r.get('deleted'))
    if len(docs)!=snap['integrity']['documents_verified'] or len(docs)!=snap['tables']['pilot_vault_documents']['rows'] or snap['document_inventory']['events']!=snap['tables']['pilot_vault_events']['rows']:
        raise ValueError('Unreconciled vault inventory')
    return {'scope':'private_document_inventory','counts':dict(counts),
            'vault_events_preserved':snap['document_inventory']['events'],
            'file_content_authenticated_at_snapshot':True,'storage_migrated':False,
            'acl_migrated':False,'production_authorized':False}


def digest(snap,wid):
    item=snap['workspaces'][wid]
    return b.state_digest({'workspace_id':wid,'revision':item['revision'],'state':item['state'],
                           'tables':snap['tables'],'document_inventory':snap['document_inventory']})


def optional_date(v,k):
    x=v.get(k)
    if legacy.blank(x):return None
    if not isinstance(x,str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}',x):raise ValueError('Invalid date')
    return date.fromisoformat(x)


def prepare(snap,wid,binding):
    """Explicit one-to-one binding, never infer from a filename or hash alone.
    Source values and historical references remain in the private pilot.
    """
    inventory(snap)
    if not isinstance(binding,dict) or set(binding)!={'workspace_id','source_digest','links'} or binding['workspace_id']!=wid or binding['source_digest']!=digest(snap,wid) or not isinstance(binding['links'],list):
        raise ValueError('Missing, stale or foreign document binding')
    item=snap['workspaces'][wid];state=item['state'];rev=item['revision'];p=unified.prepare(state,wid,rev)
    cid=p['legacy']['company_links']['company_source_id']; projected={r['source_id']:r for r in readback.business_rows(p)}
    rows=state['rows'].get(FORM,[]); byid={r['id']:r for r in rows}
    vault={d['id']:d for d in snap['document_inventory']['documents'] if d['workspace_id']==wid}
    links={}; used=set()
    for l in binding['links']:
        if not isinstance(l,dict) or set(l)!={'source_id','vault_id'}:raise ValueError('Invalid explicit document link')
        sid,did=(identifier(l[k]) for k in ('source_id','vault_id'))
        if sid in links or did in used or sid not in byid or did not in vault:raise ValueError('Ambiguous or out-of-dossier document link')
        links[sid]=did;used.add(did)
    planned=[];counts=Counter()
    for r in rows:
        counts['source_rows']+=1
        if r.get('deleted'):counts['archived_preserve']+=1;continue
        d=vault.get(links.get(r['id']));v=r['values']
        if not d:counts['unbound_preserve']+=1;continue
        if d['withdrawn']:counts['withdrawn_preserve']+=1;continue
        # SQL's confidential flag does not encode the reviewer-only policy.
        if d['scope']!='team':counts['restricted_preserve']+=1;continue
        pid=v.get('period_id') or None;period=projected.get(pid);fy=r.get('year') or ''
        if (r.get('company')!=cid or (pid is not None and (not period or period['table']!='core.period'))
                or (fy and (not period or not projected.get(fy) or projected[fy]['table']!='core.fiscal_year'))
                or (fy and period and period['references'].get('fiscal_year_id')!=fy)
                or (d['year_id'] and (not period or period['references'].get('fiscal_year_id')!=d['year_id']))
                or (d['record_id'] and d['record_id']!=r['id'])):
            counts['dependency_preserve']+=1;continue
        if any(not legacy.blank(v.get(k)) for k in ('uploaded_by','created_at')):
            counts['historical_actor_or_date_preserve']+=1;continue
        try:
            if any(k not in FIELDS and not legacy.blank(x) for k,x in v.items()):raise ValueError('Unknown field')
            category=legacy.exact(v,'document_type',24);name=legacy.exact(v,'file_name',180)
            title=legacy.exact(v,'title',12000);legacy.exact(v,'storage_key',2048)
            mime=legacy.exact(v,'mime_type',64);h=legacy.exact(v,'sha256',64)
            size=v.get('size_bytes')
            if isinstance(size,bool) or not re.fullmatch(r'[0-9]{1,10}',str(size)) or not 0<int(size)<=MAX_DOCUMENT_BYTES:raise ValueError('Invalid size')
            if (category,name,mime,h,int(size))!=(d['category'],d['name'],d['media_type'],d['sha256'],d['size']) or not re.fullmatch(r'[0-9a-f]{64}',h):raise ValueError('Vault metadata disagreement')
            if v.get('confidential') is not True:raise ValueError('Confidentiality must be explicit')
            issued=optional_date(v,'issued_on');received=optional_date(v,'received_on')
            if issued and received and received<issued:raise ValueError('Inconsistent document dates')
            created=datetime.fromtimestamp(d['created'],tz=timezone.utc)
        except (ValueError,TypeError,KeyError,OverflowError,OSError):
            counts['invalid_preserve']+=1;continue
        # Deliberately non-resolving key. No source URI, path, key or secret is
        # copied to SQL; this metadata test cannot act as an actual file locator.
        synthetic_key='recipe-only:'+sha256(json.dumps([wid,d['id']],separators=(',',':')).encode()).hexdigest()
        planned.append({'source_id':r['id'],'vault_id':d['id'],'source_status':r['status'],
                        'source_sha256':legacy.sha(r),'period_id':pid,
                        'values':{'document_type':category,'title':title,'file_name':name,'storage_key':synthetic_key,
                                  'mime_type':mime,'size_bytes':int(size),'sha256':h,'issued_on':issued,'received_on':received,
                                  'confidential':True,'uploaded_by':None,'created_at':created,'deleted_at':None}})
        counts['candidate_rows']+=1
    if counts['source_rows']!=sum(v for k,v in counts.items() if k!='source_rows'):raise ValueError('Unreconciled catalogue')
    return {'workspace_id':wid,'revision':rev,'source_state_sha256':b.state_digest(state),'projection':p,'rows':planned,
            'report':{'counts':dict(counts),'explicit_bindings':len(links),'unbound_vault_documents':len(vault)-len(used),
                      'source_of_truth':'pilot_register','storage_migrated':False,'acl_migrated':False,
                      'historical_actor_transferred':False,'production_authorized':False}}


def target_values(conn,plan):
    company,ids=verified_target(conn,plan)
    return company,[{**r['values'],'company_id':company,'period_id':ids[r['period_id']] if r['period_id'] else None} for r in plan['rows']]


def verify(conn,company,expected):
    actual=conn.execute(text('SELECT id,'+','.join(COLS)+' FROM documents.document WHERE company_id=:c'),{'c':company}).mappings().all()
    if len(actual)!=len(expected) or {r['id'] for r in actual}!=set(expected):raise ValueError('Document cardinality mismatch')
    for r in actual:
        if any(not readback.equal(r[k],v) for k,v in expected[r['id']].items()):raise ValueError('Document metadata divergence')
    return {'rows_checked':len(actual),'fields_checked':len(actual)*len(COLS)}


def _insert_synthetic(conn,company,values):
    if conn.execute(text('SELECT count(*) FROM documents.document WHERE company_id=:c'),{'c':company}).scalar_one():raise ValueError('Document target not empty')
    expected={}
    for v in values:
        if set(v)!=set(COLS) or v['company_id']!=company or v['confidential'] is not True or v['uploaded_by'] is not None or v['deleted_at'] is not None or not re.fullmatch(r'recipe-only:[0-9a-f]{64}',v['storage_key']):raise ValueError('Invalid synthetic document contract')
        bound={k:x.isoformat() if conn.dialect.name=='sqlite' and isinstance(x,date) else x for k,x in v.items()}
        rid=conn.execute(text('INSERT INTO documents.document ('+','.join(COLS)+') VALUES ('+','.join(':'+k for k in COLS)+') RETURNING id'),bound).scalar_one()
        expected[rid]=v
    return expected


DOCUMENT_MAP = 'pilot_bridge.document_metadata_identity'
DOCUMENT_GUARD = 'pilot_bridge.reject_document_identity_mutation'


def _document_context(conn, snap, workspace, binding):
    from . import unified_read
    plan = prepare(snap, workspace, binding)
    counts = plan['report']['counts']
    if not plan['rows'] or len(plan['rows']) + counts.get('archived_preserve', 0) != counts['source_rows']:
        raise ValueError('Every active catalogue row must match an eligible team document')
    item = snap['workspaces'][workspace]
    unified_read.read_verified(conn, item['state'], workspace, item['revision'])
    company, values = target_values(conn, plan)
    return plan, company, values


def _links(conn, prepared):
    """Match by opaque key, independently of generated IDs and insertion order."""
    plan, company, values = prepared
    targets = conn.execute(text('SELECT storage_key,id FROM documents.document WHERE company_id=:c'),
                           {'c': company}).all()
    ids = dict(targets)
    if len(ids) != len(targets) or len(ids) != len(values):
        raise ValueError('Unexpected stored document inventory')
    workspace = plan['workspace_id']
    expected, links = {}, []
    for row, value in zip(plan['rows'], values, strict=True):
        rid = ids.pop(value['storage_key'], None)
        if rid is None:
            raise ValueError('Document key mismatch')
        expected[rid] = value
        links.append(dict(workspace_id=workspace, company_id=company,
                          source_revision=plan['revision'], state_sha256=plan['source_state_sha256'],
                          source_token=b.state_digest([workspace, row['source_id']]),
                          source_sha256=row['source_sha256'], target_document_id=rid))
    verify(conn, company, expected)
    return sorted(links, key=lambda x: x['source_token'])


def _verify_links(conn, prepared):
    expected = _links(conn, prepared)
    actual = conn.execute(text('SELECT * FROM ' + DOCUMENT_MAP + ' ORDER BY source_token COLLATE "C"')).mappings()
    if [dict(r) for r in actual] != expected:
        raise ValueError('Document identity mismatch')
    guarded = conn.execute(text(
        "SELECT count(*) FROM pg_catalog.pg_trigger WHERE tgrelid=to_regclass(:t) "
        "AND tgname='document_identity_immutable' AND tgfoid=to_regprocedure(:f) "
        "AND tgenabled='O' AND tgtype=62 AND NOT tgisinternal"),
        {'t': DOCUMENT_MAP, 'f': DOCUMENT_GUARD+'()'}).scalar_one()
    if guarded != 1:
        raise ValueError('Missing document identity protection')
    return dict(documents_verified=len(expected), fields_verified=len(expected)*len(COLS),
                mapping_sha256=b.state_digest(expected), storage_migrated=False,
                acl_migrated=False, production_authorized=False)


def _project_documents(conn, snap, workspace, write, *, binding):
    prepared = _document_context(conn, snap, workspace, binding)
    if write:
        _, company, values = prepared
        _insert_synthetic(conn, company, values)
        links = _links(conn, prepared)
        conn.execute(text(f"""CREATE TABLE {DOCUMENT_MAP} (
            workspace_id text NOT NULL, company_id bigint NOT NULL, source_revision bigint NOT NULL,
            state_sha256 text NOT NULL CHECK(length(state_sha256)=64),
            source_token text NOT NULL CHECK(length(source_token)=64),
            source_sha256 text NOT NULL CHECK(length(source_sha256)=64),
            target_document_id bigint NOT NULL,
            PRIMARY KEY(workspace_id,source_token), UNIQUE(company_id,target_document_id),
            FOREIGN KEY(workspace_id,company_id) REFERENCES pilot_bridge.projection_manifest(workspace_id,company_id),
            FOREIGN KEY(company_id,target_document_id) REFERENCES documents.document(company_id,id))"""))
        conn.execute(text('REVOKE ALL ON ' + DOCUMENT_MAP + ' FROM PUBLIC'))
        conn.execute(text('INSERT INTO ' + DOCUMENT_MAP + ' (' + ','.join(links[0]) +
                          ') VALUES (' + ','.join(':'+k for k in links[0]) + ')'), links)
        conn.execute(text('CREATE FUNCTION ' + DOCUMENT_GUARD + '() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog AS '
                          "'BEGIN RAISE EXCEPTION ''Document identity sealed'' USING ERRCODE=''55000''; END;'"))
        conn.execute(text('REVOKE ALL ON FUNCTION ' + DOCUMENT_GUARD + '() FROM PUBLIC'))
        conn.execute(text('CREATE TRIGGER document_identity_immutable BEFORE INSERT OR UPDATE OR DELETE OR TRUNCATE '
                          'ON ' + DOCUMENT_MAP + ' FOR EACH STATEMENT EXECUTE FUNCTION ' + DOCUMENT_GUARD + '()'))
        conn.execute(text('SET CONSTRAINTS ALL IMMEDIATE'))
    return _verify_links(conn, prepared)


def verify_from_archive(engine, archive, scratch, source, workspace, expected_revision, binding):
    from functools import partial
    from . import archive_projection
    project = partial(_project_documents, binding=binding)
    return archive_projection.verify(engine, 'documents', project, archive, scratch,
                                     source, workspace, expected_revision)


def publish_from_archive(engine, archive, scratch, source, workspace, expected_revision, binding, *,
                         confirm_disposable=False):
    """One local synthetic metadata batch. The private vault retains files and ACLs."""
    from functools import partial
    from . import archive_projection
    project = partial(_project_documents, binding=binding)
    return archive_projection.publish(engine, 'documents', project, archive, scratch,
                                      source, workspace, expected_revision,
                                      confirm_disposable=confirm_disposable)


def inspect_frozen(path):
    from .migration_preservation import full_snapshot
    from .cloud_backup import private_dir
    from .recovery_drill import fingerprint
    p=Path(path)
    if not p.is_absolute() or p.is_symlink() or not p.is_file():raise ValueError('Private frozen source required')
    p=p.resolve(strict=True);private_dir(p.parent)
    import os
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
