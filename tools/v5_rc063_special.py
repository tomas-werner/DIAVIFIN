"""Private RC06.3 special-path migration evidence, never an execution plan.
No target connection, no document bytes, identities, approvals or ACL export.
All paths reuse the historical conservative recipe engines.
"""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path

from backend import (reference_migration as refs, identity_migration as identities,
    document_migration as documents, review_migration as reviews,
    intercompany_migration as interco, report_snapshot_migration as reports,
    analysis_basis_rehearsal as basis, normalized_journal_rehearsal as journal,
    combined_transaction_rehearsal as combined, migration_preservation as preservation,
    legacy_normalization as legacy, normalized_bridge as bridge)
from backend.cloud_backup import private_dir
from backend.cutover_readiness import write_private_report
from backend.recovery_drill import fingerprint
from tools import v5_rc062_transfer as transfer
from tools.v5_rc061_migration import SEPARATE, PILOT_DISPOSITION

VERSION = 'diavifin.v5.rc063.special-paths.v1'
FORMS = tuple(sorted(SEPARATE))
LOCAL = {key: module for key, (module, _) in combined.COMPONENTS.items()}
ERRORS = (ValueError, TypeError, KeyError, ArithmeticError, OverflowError)


def _inventory(snap):
    rows = {}
    for wid, item in sorted(snap['workspaces'].items()):
        if not isinstance(wid, str) or not wid or type(item['revision']) is not int or item['revision'] < 0:
            raise ValueError('Invalid workspace context')
        idx = transfer.index_source(item['state'])
        for sid, (form, row) in idx.items():
            if form in SEPARATE:
                rows[wid, form, sid] = row
    return rows


def _bindings(snap, source_sha256, bindings):
    if bindings is None:
        return {}, None
    if not isinstance(bindings, dict) or set(bindings) != {'source_sha256','workspaces','intercompany'} or bindings['source_sha256'] != source_sha256:
        raise ValueError('Stale or malformed binding envelope')
    per = bindings['workspaces']
    if not isinstance(per, dict) or not set(per) <= set(snap['workspaces']):
        raise ValueError('Unknown workspace binding')
    for value in per.values():
        if not isinstance(value, dict) or not set(value) <= set(LOCAL):
            raise ValueError('Unknown local binding path')
        if any(not isinstance(b, dict) for b in value.values()):
            raise ValueError('Explicit binding cannot be null')
    return per, bindings['intercompany']


def _identity_pair(by_user, by_subject, uid, subject):
    if by_user.get(uid, subject) != subject or by_subject.get(subject, uid) != uid:
        raise ValueError('Inconsistent identity across workspaces or pathways')
    by_user[uid] = subject
    by_subject[subject] = uid


def _base_exclusions(snap, base, rows):
    # No special record may disappear or be scheduled twice across RC06.2/3.
    ds = {d['workspace_id']: d for d in base['workspaces']}
    if len(ds) != len(base['workspaces']) or set(ds) != set(snap['workspaces']):
        raise ValueError('Base workspace mismatch')
    exclusions = {}
    for wid, d in ds.items():
        item = snap['workspaces'][wid]
        if d['revision'] != item['revision'] or d['state_sha256'] != bridge.state_digest(item['state']):
            raise ValueError('Base revision or source mismatch')
        for r in d['records']:
            if r['source_form'] in SEPARATE:
                raise ValueError('Special row also scheduled by base transfer')
        for r in d['preserved_rows']:
            if r['source_form'] not in SEPARATE:
                continue
            key = (wid, r['source_form'], r['source_id'])
            if key not in rows or key in exclusions or r['source_sha256'] != legacy.sha(rows[key]):
                raise ValueError('Base special row mismatch')
            exclusions[key] = r['disposition']
    if set(exclusions) != set(rows):
        raise ValueError('Incomplete special-path coverage in base transfer')
    return exclusions


def inventory(snap, base, source_sha256, bindings=None):
    """Construct evidence from one verified snapshot and its RC06.2 plan.

    Historical engines may select a row for synthetic rehearsal, not production.
    All originals remain in the source regardless of disposition. No raw values
    or explicit identity/ACL/file-locator bindings leave this function.
    """
    rows = _inventory(snap)
    if base['source_sha256'] != source_sha256:
        raise ValueError('Base source digest mismatch')
    excluded = _base_exclusions(snap, base, rows)
    per, global_binding = _bindings(snap, source_sha256, bindings)
    candidates = set(); group_counts = {}; target_counts = Counter()
    blocked = set(); by_user = {}; by_subject = {}

    # Historical inventory checks validate native evidence and metadata counts.
    id_report = identities.inventory(snap)
    doc_report = documents.inventory(snap)
    review_report = reviews.inventory(snap)

    def mark(wid, form, sid):
        key = (wid, form, sid)
        if key not in rows or key in candidates or rows[key].get('deleted'):
            raise ValueError('Invalid or duplicate special candidate')
        candidates.add(key)

    def counts(form, report, *, wid=None, candidate_key='candidate_rows'):
        # Record the engine's own classification and verify its arithmetic.
        n = sum(1 for w, f, _ in rows if f == form and (wid is None or w == wid))
        if report.get('source_rows', 0) != n or any(type(v) is not int or v < 0 for v in report.values()):
            raise ValueError('Special engine row count mismatch')
        selected = sum(1 for w, f, _ in candidates if f == form and (wid is None or w == wid))
        if report.get(candidate_key, 0) != selected:
            raise ValueError('Special engine candidate mismatch')
        group_counts.setdefault(form, Counter()).update(report)

    # Global references explicitly retain all duplicate origins; no visibility grant.
    rp = refs.prepare(snap['workspaces'])
    for r in rp['rows']:
        target_counts[r['table']] += 1
        for origin in r['origins']:
            mark(origin['workspace_id'], r['table'], origin['source_id'])
    for form in refs.TABLES:
        counts(form, rp['report']['forms'][form], candidate_key='candidate_source_rows')
    ip = interco.prepare(snap['workspaces'], global_binding)
    for r in ip['rows']:
        w, sid = r['key']; mark(w, interco.FORM, sid)
    counts(interco.FORM, ip['report']['counts'])

    base_ws = {d['workspace_id']: d for d in base['workspaces']}
    for wid, item in sorted(snap['workspaces'].items()):
        state, rev = item['state'], item['revision']
        local_rows = {f: state['rows'].get(f, []) for f in (identities.FORM, documents.FORM, reviews.FORM, journal.RECON, basis.BASIS)}
        # Even if a base company plan is blocked, preserved reports remain visible.
        pr = reports.prepare(snap, wid)
        for r in pr['rows']: mark(wid, reports.FORM, r['source_id'])
        counts(reports.FORM, pr['report']['counts'], wid=wid)
        if not any(local_rows.values()) and not per.get(wid):
            continue
        if base_ws[wid]['status'] != 'prepared_not_migrated':
            if per.get(wid):
                raise ValueError('Cannot bind an unprepared base workspace')
            blocked.add(wid)
            for form, rs in local_rows.items():
                if rs: counts(form, {'source_rows':len(rs), 'base_blocked_preserve':len(rs)}, wid=wid)
            continue
        # Missing operator bindings mean no automatic identity/file association.
        supplied = per.get(wid, {})
        explicit = {key: supplied.get(key, {'workspace_id':wid, 'source_digest':module.digest(snap,wid), 'links':[]}) for key,module in LOCAL.items()}
        # The existing combined contract also compares identity bindings across components.
        plans, jp = combined.prepare(snap, wid, explicit)
        for v in plans['work_log']['links'].values():
            _identity_pair(by_user, by_subject, v['pilot_user_id'], v['external_subject'])
        for uid, subject in plans['review_history']['links'].items():
            _identity_pair(by_user, by_subject, uid, subject)
        for key, mod in LOCAL.items():
            p = plans[key]
            for r in p['rows']: mark(wid, mod.FORM, r['source_id'])
            counts(mod.FORM, p['report']['counts'], wid=wid)
        # The bank recipe is all-or-nothing across active allocations.
        bp = jp['report']['bank_reconciliation']; active = [r for r in local_rows[journal.RECON] if not r.get('deleted')]
        if bp['candidate_rows'] not in (0, len(active)):
            raise ValueError('Partial bank candidate set')
        if bp['candidate_rows']:
            if len(jp['bank_rows']) != len(active): raise ValueError('Bank candidate cardinality')
            for r in active: mark(wid, journal.RECON, r['id'])
        counts(journal.RECON, {k:bp[k] for k in ('source_rows','archived_rows','candidate_rows','active_rows_preserved')}, wid=wid)
        ap = basis.prepare(state,wid,rev)
        for r in ap['candidates']: mark(wid,basis.BASIS,r['source_id'])
        counts(basis.BASIS, {k:ap['report'][k] for k in ('source_rows','candidate_rows','preserved_active_rows','archived_rows')}, wid=wid)

    # A candidate requiring a company target never bypasses the base gate.
    # Global reference rows have no company target, but still require separate
    # publication authorization; keep their candidacy independent of the base.
    blocked_candidates = {k for k in candidates if k[1] not in refs.TABLES and base_ws[k[0]]['status'] != 'prepared_not_migrated'}
    candidates -= blocked_candidates
    dispositions = []; forms = {}
    for form in FORMS:
        c = Counter()
        for key, row in sorted(rows.items()):
            wid, f, sid = key
            if f != form: continue
            if row.get('deleted'): decision = 'archived_preserve'
            elif key in candidates: decision = 'candidate_rehearsal_only'
            elif base_ws[wid]['status'] != 'prepared_not_migrated' and form not in refs.TABLES: decision = 'base_blocked_preserve'
            else: decision = 'active_preserve'
            c[decision] += 1
            dispositions.append({'form':form, 'row_token':transfer.digest([VERSION,source_sha256,wid,sid,form]),
                'source_row_sha256':legacy.sha(row), 'base_disposition':excluded[key], 'disposition':decision})
        total = sum(c.values()); engine = group_counts.get(form, Counter())
        if engine['source_rows'] != total: raise ValueError('Incomplete engine coverage')
        forms[form] = {'source_rows':total, 'candidate_source_rows':c['candidate_rehearsal_only'],
            'preserved_without_candidate':total-c['candidate_rehearsal_only'], 'dispositions':dict(c),
            'candidate_target_rows':target_counts[form] if form in refs.TABLES else c['candidate_rehearsal_only'],
            'engine_counts':dict(engine), 'migration_executed':False, 'production_authorized':False}
    if len(dispositions) != len(rows) or len({x['row_token'] for x in dispositions}) != len(rows):
        raise ValueError('Incomplete special inventory')
    if len(candidates) != sum(f['candidate_source_rows'] for f in forms.values()):
        raise ValueError('Unreconciled special candidates')
    proof = {'native_users':id_report['users'], 'memberships':id_report['counts'].get('memberships',0),
        'native_document_count':doc_report['counts'].get('vault_documents',0),
        'restricted_documents':doc_report['counts'].get('reviewer_only_documents',0),
        'native_vault_events':doc_report['vault_events_preserved'],
        'native_record_events':review_report['native_record_events_preserved'],
        'review_transitions_matched':review_report['counts'].get('native_transitions_matched_to_versions',0),
        'historical_report_receipts':snap['report_inventory']['receipts_total'],
        'historical_report_receipts_checked':len(snap['report_inventory']['verified'])}
    return {'contract':VERSION, 'source_sha256':source_sha256, 'base_plan_sha256':base['plan_sha256'],
        'binding_sha256':None if bindings is None else transfer.digest(bindings),
        'workspace_count':len(snap['workspaces']), 'special_forms':forms, 'special_rows':len(rows),
        'candidate_source_rows':len(candidates), 'candidate_target_rows':sum(f['candidate_target_rows'] for f in forms.values()),
        'preserved_without_candidate':len(rows)-len(candidates), 'blocked_workspaces':len(blocked),
        'row_evidence':dispositions,'native_evidence_counts':proof,
        'preserved_storage_tables':{k:{**v,'disposition':PILOT_DISPOSITION[k]} for k,v in sorted(snap['tables'].items())},
        'sessions_to_revoke_on_restore':snap['sessions'], 'all_original_rows_retained_in_source':True,
        'global_publication_authorized':False, 'credentials_exported':False,'storage_migrated':False,
        'permissions_transferred':False,'approval_replayed':False,'source_selection_activated':False,
        'source_of_truth':'pilot_register','source_backup_verified':False,'postgresql_executed':False,
        'normalized_rows_written':0,'production_authorized':False,'cutover_authorized':False}


def prepare(source, bindings=None):
    source = transfer.frozen_source(source); before = fingerprint(source)
    base = transfer.prepare(source)
    snap = preservation.full_snapshot(source)
    if set(snap['tables']) != set(PILOT_DISPOSITION)-{'pilot_sessions'}:
        raise ValueError('Missing preservation table')
    if base['preserved_table_hashes'] != snap['tables'] or base['sessions_to_revoke'] != snap['sessions']:
        raise ValueError('Base preservation proof mismatch')
    result = inventory(snap, base, before, bindings)
    if fingerprint(source) != before:
        raise ValueError('Frozen source changed')
    result['source_unchanged'] = True
    return {**result,'plan_sha256':transfer.digest(result)}


def verify(source, plan, bindings=None):
    if not isinstance(plan, dict) or plan.get('plan_sha256') != transfer.digest({k:v for k,v in plan.items() if k!='plan_sha256'}):
        raise ValueError('Invalid special plan digest')
    expected = prepare(source, bindings)
    if transfer.canonical(plan) != transfer.canonical(expected):
        raise ValueError('Special plan differs from source reconstruction')
    return {'verified':True,'normalized_rows_written':0,'production_authorized':False}


def summary(plan):
    keys = ('contract','workspace_count','special_forms','special_rows','candidate_source_rows','candidate_target_rows',
        'preserved_without_candidate','blocked_workspaces','native_evidence_counts','sessions_to_revoke_on_restore',
        'all_original_rows_retained_in_source','normalized_rows_written','postgresql_executed','production_authorized')
    return {**{k:plan[k] for k in keys},'preserved_storage_tables':len(plan['preserved_storage_tables'])}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode',choices=('prepare','verify'))
    parser.add_argument('--source',type=Path,required=True);parser.add_argument('--plan',type=Path,required=True)
    parser.add_argument('--bindings',type=Path)
    parser.add_argument('--offline-copy',action='store_true');parser.add_argument('--confidential-plan',action='store_true')
    a = parser.parse_args()
    try:
        if not (a.offline_copy and a.confidential_plan):raise ValueError('Explicit acknowledgements required')
        b=json.loads(transfer.private_file(a.bindings).read_text(encoding='utf-8')) if a.bindings else None
        if a.mode=='verify':
            print(transfer.canonical(verify(a.source,json.loads(transfer.private_file(a.plan).read_text(encoding='utf-8')),b)));return 0
        if not a.plan.is_absolute() or a.plan.exists() or a.plan.is_symlink():raise ValueError('New private output required')
        path=private_dir(a.plan.parent)/a.plan.name
        p=prepare(a.source,b);write_private_report(path,p);print(transfer.canonical(summary(p)))
        return 2 if p['preserved_without_candidate'] or p['blocked_workspaces'] else 0
    except Exception as exc:
        print(transfer.canonical({'status':'blocked','error_type':type(exc).__name__,'production_authorized':False}));return 1


if __name__=='__main__':raise SystemExit(main())
