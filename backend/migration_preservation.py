"""V4 RC15: all-workspace preservation and frozen migration coverage.
Operator CLI only. No normalized writes, no live database switch, no production approval.
A private encrypted scratch volume and independently stored existing keys are required.
"""
import argparse
import collections
import json
import os
import sqlite3
from contextlib import closing, contextmanager
import tempfile
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.engine import URL

from . import cutover_readiness as cut
from .cloud_backup import prepare_paths, private_dir
from .cloud_config import load_project_env
from .encrypted_backup import seal, open_backup
from .pilot_transfer import exact_schema, meta
from .recovery_drill import fingerprint, file_hash
from .release import RELEASE


def full_snapshot(path):
    """Strict schema + raw typed table parity, never connect to the live app engine."""
    engine = create_engine(URL.create('sqlite', database=path.as_uri()+'?mode=ro', query={'uri':'true'}), hide_parameters=True)
    try:
        with engine.connect() as conn:
            exact_schema(conn)
    finally:
        engine.dispose()
    snap = cut.snapshot(path)
    if set(snap['tables']) != set(meta.tables)-{'pilot_sessions'}:
        raise ValueError('Inventaire des tables incomplet.')
    if len(snap['workspaces']) != snap['integrity']['workspaces']:
        raise ValueError('Inventaire des dossiers incomplet.')
    return snap


def compare_all(source, candidate):
    """Source and restore must be identical except for deliberately revoked sessions."""
    if any(source[k] != candidate[k] for k in ('schema','tables','workspaces','integrity','identity','document_inventory','review_inventory','report_inventory')) or candidate['sessions'] != 0:
        raise ValueError('Restauration globale divergente ou sessions actives.')
    return {'status':'all_pilot_contents_verified', 'tables_compared':len(source['tables']),
            'rows_compared':sum(t['rows'] for t in source['tables'].values()),
            'sessions_revoked':source['sessions'], 'restored_sessions':0}


def coverage(snap):
    """Classify every source row by workspace, even if a projection plan is blocked."""
    rows = []
    total = collections.Counter()
    by_form = collections.defaultdict(collections.Counter)
    for wid, item in snap['workspaces'].items():
        state, rev = item['state'], item['revision']
        entry = {'workspace_id':wid,'revision':rev,'state_sha256':cut.bridge.state_digest(state)}
        try:
            plan = cut.inventory(state, wid, rev)
            counts = dict(plan['totals'])
            entry.update(status='projection_plan_prepared', inventory=plan)
            forms = plan['rows_by_form']
        except (ValueError, TypeError, KeyError, OverflowError) as exc:
            # Never lose the coverage accounting on a non-projectable dossier.
            forms = {form: {'blocked_preserve':len(records)} for form,records in state['rows'].items() if records}
            counts = {'blocked_preserve':sum(map(len,state['rows'].values()))}
            entry.update(status='projection_plan_blocked', reason_type=type(exc).__name__)
        if sum(counts.values()) != sum(map(len,state['rows'].values())):
            raise ValueError('Couverture dossier divergente.')
        entry['row_counts'] = counts
        entry['rows_by_form'] = forms
        for form, form_counts in forms.items():
            by_form[form].update(form_counts)
        total.update(counts)
        rows.append(entry)
    form_total = collections.Counter()
    for counts in by_form.values():
        form_total.update(counts)
    if form_total != total or sum(total.values()) != snap['integrity']['records'] or sum(total.values()) != snap['tables']['pilot_records']['rows']:
        raise ValueError('Couverture globale non reconciliee.')
    return {'workspaces':rows,'workspace_count':len(rows),
            'projection_plans_prepared':sum(r['status']=='projection_plan_prepared' for r in rows),
            'projection_plans_blocked':sum(r['status']=='projection_plan_blocked' for r in rows),
            'record_counts':dict(total),'rows_by_form':{k:dict(v) for k,v in sorted(by_form.items())},
            'all_snapshot_records_classified':True,'normalized_migration_complete':False}


def report(snap, archive_hash, proof=None):
    from .reference_migration import prepare as prepare_references
    try:
        reference_inventory = prepare_references(snap['workspaces'])['report']
    except (ValueError, TypeError, KeyError, ArithmeticError, OverflowError) as exc:
        reference_inventory = {'status':'blocked_preserve','error_type':type(exc).__name__,'production_authorized':False}
    from .identity_migration import inventory as identity_inventory
    identity = identity_inventory(snap)
    from .document_migration import inventory as document_inventory
    documents = document_inventory(snap)
    from .review_migration import inventory as review_inventory
    reviews = review_inventory(snap)
    from .intercompany_migration import inventory as intercompany_inventory
    try:
        intercompany = intercompany_inventory(snap['workspaces'])
    except (ValueError, TypeError, KeyError, ArithmeticError, OverflowError) as exc:
        intercompany = {'status':'blocked_preserve','error_type':type(exc).__name__,'production_authorized':False}
    from .report_snapshot_migration import inventory as report_inventory
    reports = report_inventory(snap)
    return {'build':RELEASE,'scope':'offline_all_workspace_preservation',
            'report_snapshot_inventory':reports,
            'identity_inventory':identity,'document_inventory':documents,'review_inventory':reviews,'intercompany_inventory':intercompany,
            'archive_sha256':archive_hash,'source_of_truth':'pilot_register',
            'integrity':snap['integrity'], 'preserved_tables':{k:v['rows'] for k,v in snap['tables'].items()},
            'restored_sessions':snap['sessions'],'coverage':coverage(snap), 'global_reference_inventory':reference_inventory, 'source_parity':proof,
            'source_parity_verified':proof is not None,
            'archive_key_required_for_documents_and_mfa':True,
            'postgresql_executed':False,'normalized_rows_written':0,'production_authorized':False,
            'production_cutover':False}


def frozen(source, scratch, archive):
    p = Path(source)
    if p.is_symlink() or not p.is_absolute() or not p.is_file():
        raise ValueError('Copie SQLite absolue non liee requise.')
    p = p.resolve(strict=True)
    if p == archive or scratch in p.parents or archive.parent in p.parents:
        raise ValueError('Separer source, travail et sauvegarde.')
    private_dir(p.parent)
    if os.name == 'posix' and (p.stat().st_uid != os.geteuid() or p.stat().st_mode & 0o077):
        raise ValueError('Copie source privee 0600 requise.')
    return p


def create(source, archive, scratch):
    """Seal a frozen SQLite source; publish exclusively only after full readback."""
    scratch, archive = prepare_paths(scratch, archive)
    source = frozen(source, scratch, archive)
    if archive.exists(): raise FileExistsError('Archive existante.')
    before = fingerprint(source)
    original = full_snapshot(source)
    with tempfile.TemporaryDirectory(prefix='diavifin-rc15-',dir=scratch) as td, \
         tempfile.TemporaryDirectory(prefix='.rc15-stage-',dir=archive.parent) as stage:
        tmp = Path(td); encrypted = Path(stage)/'preserved.dfb'; restored = tmp/'restored.sqlite3'
        sanitized = tmp/'sanitized.sqlite3'
        revoked = cut.restore_copy(source, sanitized)['revoked_sessions']
        if revoked != original['sessions']:
            raise ValueError('Nombre de sessions a exclure divergent.')
        # Rebuild the isolated copy to discard freed pages before encryption.
        with closing(sqlite3.connect(sanitized)) as conn:
            conn.execute('VACUUM')
        compare_all(original, full_snapshot(sanitized))
        seal(sanitized, encrypted, scratch=tmp)
        open_backup(encrypted, restored, scratch=tmp)
        snap = full_snapshot(restored)
        proof = compare_all(original, snap)
        result = report(snap, file_hash(encrypted), proof)
        if fingerprint(source) != before:
            raise ValueError('Copie source modifiee pendant la recette.')
        os.link(encrypted, archive)  # same filesystem, no overwrite even on race
        if os.name == 'posix':
            fd=os.open(archive.parent,os.O_RDONLY|os.O_DIRECTORY)
            try: os.fsync(fd)
            finally: os.close(fd)
    return {**result,'source_sha256':before,'source_unchanged':True,'archive_published':True,
            'archive_authenticated':True,'sessions_excluded_before_encryption':True}


JOURNAL_FORMS=frozenset(('accounting.journal_entry','accounting.journal_line'))
MAX_JOURNAL_HISTORY_REVISIONS=256


def _verify_journal_history(conn,workspace,head,start_revision):
    """Check a bounded consecutive journal history on the restored read-only copy.

    The caller already authenticated the archive and verified its whole head.
    Compare version snapshots to the independent event stream, never infer an
    absent historical approval or disclose individual records/actors in reports.
    """
    if not conn.in_transaction or conn.execute('PRAGMA query_only').fetchone()[0]!=1:
        raise ValueError('Read-only history transaction required')
    if not isinstance(workspace,str) or not 1<=len(workspace)<=128 or chr(0) in workspace:
        raise ValueError('Invalid history workspace')
    end=head['revision']
    if type(start_revision) is not int or type(end) is not int or not 0<=start_revision<=end or end-start_revision+1>MAX_JOURNAL_HISTORY_REVISIONS:
        raise ValueError('Invalid or too large history interval')
    state_hash=cut.bridge.state_digest
    def company(state):
        active=[r['id'] for r in state['rows'].get('core.company',[]) if not r.get('deleted')]
        if len(active)>1:raise ValueError('Ambiguous historical company')
        return active[0] if active else None
    source_company=company(head['state'])
    if source_company is None:raise ValueError('Uninitialized history workspace')
    conn.row_factory=sqlite3.Row
    seen={};company_seen=False
    def journal(state):
        nonlocal company_seen
        co=company(state)
        if co not in (None,source_company) or (company_seen and co is None):
            raise ValueError('Historical company changed')
        company_seen=company_seen or co is not None
        rows={};ids=set()
        for form,items in state['rows'].items():
            for row in items:
                rid=row['id']
                if not isinstance(rid,str) or not rid or rid in ids or seen.get(rid,form)!=form:
                    raise ValueError('Invalid or reused historical identity')
                ids.add(rid);seen[rid]=form
                if form in JOURNAL_FORMS:
                    if co is None or row.get('company')!=co:
                        raise ValueError('Historical journal company mismatch')
                    rows[rid]=(form,row)
        return rows
    def same(a,b):
        return a is not None and b is not None and a[0]==b[0] and state_hash(a[1])==state_hash(b[1])
    def relevant(events,known):
        out={}
        for ev in events:
            rid=ev['record_id']
            if ev['form_code'] in JOURNAL_FORMS or rid in known:
                if rid in out:raise ValueError('Duplicate journal history event')
                out[rid]=ev
        return out
    def check(ev,wanted,actor=None,action=None):
        if ev['form_code']!=wanted[0] or state_hash(json.loads(ev['payload']))!=state_hash(wanted[1]):
            raise ValueError('Historical journal event content mismatch')
        if ev['version_actor'] is None or ev['actor_id']!=ev['version_actor'] or (actor is not None and ev['actor_id']!=actor):
            raise ValueError('Historical journal event actor mismatch')
        if action is not None and ev['action']!=action:
            raise ValueError('Historical journal event action mismatch')
    prev=None;start_hash=None;last_hash=None;checked=0;baseline_count=0;version_count=0;chain=[]
    q=conn.execute('SELECT revision,actor_id,state FROM pilot_versions WHERE workspace_id=? AND revision BETWEEN ? AND ? ORDER BY revision',(workspace,start_revision,end))
    for v in q:
        rev=v['revision']
        if rev!=start_revision+version_count:raise ValueError('Missing historical revision')
        state=json.loads(v['state']);last_hash=state_hash(state);rows=journal(state)
        revision_events=0
        if prev is None:
            start_hash=last_hash
            # Verify the latest event for every initial journal row, including a
            # legacy baseline if it already existed at the chosen start.
            events=relevant(conn.execute('SELECT e.*,v.actor_id AS version_actor FROM pilot_record_events e '
                'JOIN (SELECT record_id,max(revision) AS r FROM pilot_record_events WHERE workspace_id=? AND revision<=? GROUP BY record_id) x '
                'ON e.record_id=x.record_id AND e.revision=x.r '
                'LEFT JOIN pilot_versions v ON v.workspace_id=e.workspace_id AND v.revision=e.revision '
                'WHERE e.workspace_id=?',(workspace,rev,workspace)),rows)
            if set(events)!=set(rows):raise ValueError('Incomplete journal history baseline')
            for rid,ev in events.items():check(ev,rows[rid])
            baseline_count=len(events)
        else:
            if set(prev)-set(rows):raise ValueError('Historical journal row disappeared')
            expected={rid:x for rid,x in rows.items() if not same(prev.get(rid),x)}
            events=relevant(conn.execute('SELECT e.*,v.actor_id AS version_actor FROM pilot_record_events e '
                'LEFT JOIN pilot_versions v ON v.workspace_id=e.workspace_id AND v.revision=e.revision '
                'WHERE e.workspace_id=? AND e.revision=?',(workspace,rev)),set(prev)|set(rows))
            if set(events)!=set(expected):raise ValueError('Historical journal event coverage mismatch')
            for rid,ev in events.items():
                row=rows[rid][1];old=prev.get(rid)
                if old is None:action='create'
                else:
                    old=old[1]
                    action=('archive' if row.get('deleted') and not old.get('deleted') else
                        'restore' if old.get('deleted') and not row.get('deleted') else
                        row['status'] if row['status']!=old['status'] else 'update')
                check(ev,rows[rid],v['actor_id'],action)
                checked+=1
            revision_events=len(events)
        chain.append(dict(source_revision=rev,source_state_sha256=last_hash,
            previous_revision=chain[-1]['source_revision'] if chain else None,
            previous_state_sha256=chain[-1]['source_state_sha256'] if chain else None,
            journal_row_count=len(rows),journal_event_count=revision_events))
        prev=rows;version_count+=1
    if version_count!=end-start_revision+1 or last_hash!=state_hash(head['state']):
        raise ValueError('Incomplete journal history or divergent head')
    manifest=dict(workspace_id=workspace,revisions=chain)
    manifest['manifest_sha256']=state_hash(manifest)
    return dict(revision_manifest=manifest,start_revision=start_revision,end_revision=end,versions_verified=version_count,
        baseline_journal_rows_verified=baseline_count,journal_events_verified=checked,
        current_journal_rows=len(prev),start_state_sha256=start_hash,end_state_sha256=last_hash,
        consecutive_interval_verified=True,event_actor_consistency_verified=True,
        historical_actor_signatures_verified=False,history_before_start_verified=False,
        durable_target_mapping_created=False,history_persisted=False,production_authorized=False)


@contextmanager
def verified_journal_snapshot(archive,scratch,source,workspace,expected_revision,*,start_revision=0):
    """Private in-memory handoff; archive authenticated and equal to frozen copy.

    Restore and check history within the same private temporary directory.
    Never accept an externally supplied history manifest as archive evidence.
    Freshness is relative only to the explicitly selected frozen copy, not a
    live system. Keep private state inside trusted operator code; never export it.
    """
    if type(expected_revision) is not int or expected_revision<0:
        raise ValueError('Explicit expected source revision required')
    scratch,archive=prepare_paths(scratch,archive)
    if not archive.is_file() or (os.name=='posix' and
        (archive.stat().st_uid!=os.geteuid() or archive.stat().st_mode & 0o077)):
        raise ValueError('Archive privee existante requise.')
    source=frozen(source,scratch,archive)
    archive_hash=file_hash(archive);source_hash=fingerprint(source)
    try:
        with tempfile.TemporaryDirectory(prefix='diavifin-journal-handoff-',dir=scratch) as td:
            restored=Path(td)/'restored.sqlite3'
            open_backup(archive,restored,scratch=td)
            restored_hash=fingerprint(restored)
            snap=full_snapshot(restored)
            parity=compare_all(full_snapshot(source),snap)
            item=snap['workspaces'].get(workspace)
            if item is None or item['revision']!=expected_revision:
                raise ValueError('Archive workspace or revision mismatch')
            with closing(sqlite3.connect(restored.as_uri()+'?mode=ro',uri=True)) as conn:
                conn.execute('PRAGMA query_only=ON');conn.execute('BEGIN')
                history=_verify_journal_history(conn,workspace,item,start_revision)
            evidence=dict(archive_sha256=archive_hash,source_sha256=source_hash,
                source_revision=expected_revision,source_state_sha256=history['end_state_sha256'],
                archive_authenticated=True,freshness_against_frozen_source_verified=True,
                history_manifest_sha256=history['revision_manifest']['manifest_sha256'],
                history_start_revision=start_revision,history_revisions_verified=history['versions_verified'],
                historical_actor_signatures_verified=False,live_source_freshness_verified=False,
                tables_compared=parity['tables_compared'],rows_compared=parity['rows_compared'],
                production_authorized=False)
            try:
                yield snap,history['revision_manifest'],evidence
            finally:
                if fingerprint(restored)!=restored_hash:
                    raise ValueError('Restored copy changed during handoff')
    finally:
        if fingerprint(source)!=source_hash or file_hash(archive)!=archive_hash:
            raise ValueError('Frozen source or archive changed during handoff')


def inspect_archive(archive, scratch, source=None, *, journal_workspace=None, journal_start_revision=None):
    """Reopen an existing authenticated .dfb (including cloud_backup output).
    Optional frozen SQLite comparison proves freshness only for that copy.
    """
    scratch, archive = prepare_paths(scratch, archive)
    if not archive.is_file() or (os.name=='posix' and (archive.stat().st_uid != os.geteuid() or archive.stat().st_mode & 0o077)):
        raise ValueError('Archive privee existante requise.')
    if journal_workspace is None and journal_start_revision is not None:
        raise ValueError('Journal workspace required for history interval')
    before = file_hash(archive)
    with tempfile.TemporaryDirectory(prefix='diavifin-rc15-inspect-',dir=scratch) as td:
        restored=Path(td)/'restored.sqlite3'
        open_backup(archive,restored,scratch=td)
        snap=full_snapshot(restored)
        proof=None
        if source is not None:
            source=frozen(source,scratch,archive); src_hash=fingerprint(source)
            proof=compare_all(full_snapshot(source),snap)
            if fingerprint(source)!=src_hash: raise ValueError('Source modifiee pendant la recette.')
        result=report(snap,before,proof)
        if journal_workspace is not None:
            if journal_workspace not in snap['workspaces']:raise ValueError('Journal history workspace absent')
            with closing(sqlite3.connect(restored.as_uri()+'?mode=ro',uri=True)) as conn:
                conn.execute('PRAGMA query_only=ON');conn.execute('BEGIN')
                result['journal_history']={**_verify_journal_history(conn,journal_workspace,
                    snap['workspaces'][journal_workspace],0 if journal_start_revision is None else journal_start_revision),
                    'archive_authenticated':True,'freshness_against_frozen_source_verified':proof is not None}
        if file_hash(archive)!=before: raise ValueError('Archive modifiee pendant la lecture.')
    return {**result,'archive_authenticated':True,'freshness_against_frozen_source_verified':proof is not None,
            'source_sha256':src_hash if proof is not None else None,
            'source_unchanged':True if proof is not None else None}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('action',choices=['create','inspect']);p.add_argument('--archive',type=Path,required=True)
    p.add_argument('--scratch',type=Path,required=True);p.add_argument('--source',type=Path)
    p.add_argument('--report',type=Path,required=True)
    p.add_argument('--journal-workspace',help='Optional journal history check on authenticated restored archive (inspect only)')
    p.add_argument('--journal-start-revision',type=int,help='First revision of bounded interval ending at restored head')
    p.add_argument('--offline-recipe',action='store_true',required=True,help='Frozen synthetic source and private encrypted scratch volume')
    a=p.parse_args()
    try:
        load_project_env()
        parent=private_dir(a.report.parent)
        if (a.report.exists() or a.report.is_symlink() or a.report.resolve()==a.archive.resolve()
                or parent==a.scratch.resolve() or a.scratch.resolve() in parent.parents):
            raise ValueError('Rapport prive nouveau, hors travail, requis.')
        if a.action=='create':
            if a.journal_workspace is not None or a.journal_start_revision is not None:
                raise ValueError('Journal history options require inspect')
            if a.source is None: raise ValueError('Source figee requise.')
            result=create(a.source,a.archive,a.scratch)
        else: result=inspect_archive(a.archive,a.scratch,a.source,journal_workspace=a.journal_workspace,journal_start_revision=a.journal_start_revision)
        cut.write_private_report(a.report,result)
        print('Archive et inventaire verifies ; production_authorized=false')
        return 2 if result['coverage']['projection_plans_blocked'] else 0
    except Exception as exc:
        print('Recette bloquee : '+type(exc).__name__+' ; production_authorized=false')
        return 1


if __name__=='__main__': raise SystemExit(main())
