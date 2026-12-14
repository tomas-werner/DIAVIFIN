"""Offline pilot freeze evidence; compare all persistent tables against a verified DFB.
No server lock, no mutation, no automatic cutover authorization.
"""
import argparse, json, os, sqlite3, tempfile
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from sqlalchemy import create_engine
from backend.backup_job import read_receipt, validate_paths, private_dir, digest, exclusive
from backend.encrypted_backup import open_backup
from backend.pilot_transfer import fingerprint, exact_schema, meta, verified_source
from .v5_rc065_pg import private_file


def migration_coverage(base, detail):
    """Private per-form coverage, never proof of SQL insertion."""
    from tools import v5_rc061_migration as catalogue, v5_rc062_transfer as transfer, v5_rc063_special as special
    schema = catalogue.mapping()
    if base['static_contract_sha256'] != transfer.digest(schema):
        raise ValueError('Migration catalogue mismatch')
    known = {f['form']: {'form': f['form'], 'route': f['projection_contract'],
                         'catalogue_fields': f['field_count'], 'base': Counter(),
                         'special': Counter(), 'dependency_blocked': 0} for f in schema['forms']}
    custom = {'form': None, 'route': 'uncatalogued_preserve', 'catalogue_fields': 0,
              'base': Counter(), 'special': Counter(), 'dependency_blocked': 0}
    expected_special = {}
    base_totals = Counter()
    for dossier in base['workspaces']:
        seen, local = set(), Counter()
        tokens = [r['token'] for r in dossier['records']]
        deps = dossier.get('dependencies', {})
        blocked = deps.get('blocked_by_cycle_or_dependency', [])
        ordered = [t for layer in deps.get('layers', []) for t in layer] + blocked
        if len(tokens) != len(set(tokens)) or len(ordered) != len(tokens) or set(ordered) != set(tokens):
            raise ValueError('Incomplete dependency frontier')
        blocked = set(blocked)
        for rows, projected in ((dossier['records'], True), (dossier['preserved_rows'], False)):
            for row in rows:
                sid, form = row['source_id'], row['source_form']
                if sid in seen or (projected and (form not in known or form in special.FORMS)):
                    raise ValueError('Duplicate or unexpected projected source row')
                seen.add(sid)
                state = 'projection_candidate' if projected else row['disposition']
                group = known.get(form, custom)
                group['base'][state] += 1
                local[state] += 1
                if projected and row['token'] in blocked:
                    group['dependency_blocked'] += 1
                if form in special.FORMS:
                    token = transfer.digest([special.VERSION, base['source_sha256'], dossier['workspace_id'], sid, form])
                    if token in expected_special:
                        raise ValueError('Duplicate special row token')
                    expected_special[token] = (form, row['source_sha256'], state)
        if local != Counter(dossier['row_counts']):
            raise ValueError('Workspace coverage mismatch')
        base_totals.update(local)
    if base_totals != Counter(base['row_counts']):
        raise ValueError('Base coverage mismatch')
    for evidence in detail['row_evidence']:
        token, form = evidence['row_token'], evidence['form']
        match = (form, evidence['source_row_sha256'], evidence['base_disposition'])
        if expected_special.pop(token, None) != match:
            raise ValueError('Special row evidence mismatch')
        known[form]['special'][evidence['disposition']] += 1
    if expected_special or set(detail['special_forms']) != set(special.FORMS):
        raise ValueError('Incomplete special evidence')
    for form in special.FORMS:
        counts = known[form]['special']
        reported = detail['special_forms'][form]
        if (counts != Counter(reported['dispositions']) or sum(counts.values()) != reported['source_rows']
                or counts['candidate_rehearsal_only'] != reported['candidate_source_rows']):
            raise ValueError('Special form coverage mismatch')

    def aggregate(group):
        b, s = group['base'], group['special']
        candidates, sc = b['projection_candidate'], s['candidate_rehearsal_only']
        return {'form': group['form'], 'route': group['route'], 'catalogue_fields': group['catalogue_fields'],
                'source_rows': sum(b.values()), 'base_dispositions': dict(sorted(b.items())),
                'base_candidates': candidates, 'base_dependency_blocked': group['dependency_blocked'],
                'special_dispositions': dict(sorted(s.items())), 'special_candidates': sc,
                'special_rows': sum(s.values()), 'preserved_without_candidate': sum(b.values()) - candidates - sc}
    forms = [aggregate(group) for _, group in sorted(known.items())]
    uncatalogued = aggregate(custom)
    keys = ('source_rows', 'base_candidates', 'base_dependency_blocked', 'special_candidates',
            'special_rows', 'preserved_without_candidate')
    totals = {k: sum(f[k] for f in forms + [uncatalogued]) for k in keys}
    if (totals['source_rows'] != sum(base_totals.values()) or totals['special_rows'] != detail['special_rows']
            or totals['special_candidates'] != detail['candidate_source_rows']):
        raise ValueError('Combined coverage totals mismatch')
    return {'catalogue_forms': len(forms), 'catalogue_fields': sum(f['catalogue_fields'] for f in forms),
            'forms': forms, 'uncatalogued': uncatalogued, 'totals': totals,
            'classification_only': True, 'full_migration_verified': False, 'production_authorized': False}


def compare_migration_plans(source, source_sha256):
    """Rebuild both plans from the exact frozen source, never write target SQL.

    Return only aggregate evidence; no record values or identity bindings.
    Preserved or blocked rows remain blockers, not completed transfers.
    """
    from tools import v5_rc062_transfer as transfer, v5_rc063_special as special
    base=transfer.prepare(source)
    detail=special.prepare(source)
    if (base['source_sha256'] != source_sha256 or detail['source_sha256'] != source_sha256
            or detail['base_plan_sha256'] != base['plan_sha256']
            or base['workspace_count'] != detail['workspace_count']
            or base['sessions_to_revoke'] != detail['sessions_to_revoke_on_restore']):
        raise ValueError('Migration plans do not bind to the same frozen source')
    prepared=[d for d in base['workspaces'] if d['status']=='prepared_not_migrated']
    special_preserved=sum(1 for d in base['workspaces'] for row in d['preserved_rows']
                          if row['source_form'] in special.FORMS)
    if special_preserved != detail['special_rows']:
        raise ValueError('Special-path inventory does not reconcile to base plan')
    coverage=migration_coverage(base, detail)
    return {'coverage':coverage,'base_plan_sha256':base['plan_sha256'],'special_plan_sha256':detail['plan_sha256'],
            'source_sha256':source_sha256,'workspaces':base['workspace_count'],
            'base_row_counts':base['row_counts'],'base_blocked_workspaces':base['workspace_count']-len(prepared),
            'dependency_blocked_rows':sum(len(d['dependencies']['blocked_by_cycle_or_dependency']) for d in prepared),
            'special_rows':detail['special_rows'],'special_candidate_rows':detail['candidate_source_rows'],
            'special_preserved_rows':detail['preserved_without_candidate'],
            'special_rows_are_subset_of_base_preserved':True,'identity_bindings_supplied':False,
            'all_original_rows_retained':detail['all_original_rows_retained_in_source'],
            'normalized_rows_written':0,'postgresql_executed':False,'production_authorized':False}


def frozen_check(source,repo,scratch,run_id,max_age_hours,*,include_migration=False):
    source=private_file(source);repo,scratch,source=validate_paths(repo,scratch,source)
    if not 0<max_age_hours<=168:raise ValueError('Invalid maximum age.')
    def offline():
        if any(Path(str(source)+suffix).exists() for suffix in ('-wal','-shm','-journal')):raise ValueError('Stop writers and checkpoint source before checking.')
        return digest(source)
    with exclusive(repo):
        from backend.backup_job import RUN
        if not RUN.fullmatch(run_id):raise ValueError('Invalid run ID.')
        r=read_receipt(repo/run_id);archive=repo/run_id/'snapshot.dfb'
        age=(datetime.now(timezone.utc)-datetime.fromisoformat(r['started_utc'])).total_seconds()/3600
        before=offline()
        with tempfile.TemporaryDirectory(prefix='freeze-check-',dir=scratch) as td:
            dest=Path(td)/'restored.sqlite3';restored=open_backup(archive,dest,scratch=td)
            if restored['revoked_sessions']!=r['revoked_sessions']:raise ValueError('Receipt session mismatch.')
            engine=create_engine('sqlite:///'+str(dest))
            try:
                with verified_source(source,scratch=td) as (src,_),engine.connect() as dst:
                    exact_schema(dst);changes=[];rows=0;count=0
                    for table in meta.sorted_tables:
                        if table.name=='pilot_sessions':continue
                        a,b=fingerprint(src,table),fingerprint(dst,table);count+=1;rows+=a[0]
                        if a!=b:changes.append({'table':table.name,'source_rows':a[0],'backup_rows':b[0]})
            finally:engine.dispose()
        unchanged=before==offline();fresh=0<=age<=max_age_hours
        migration=None
        if include_migration and unchanged and fresh and not changes:
            migration=compare_migration_plans(source,before)
        # Recheck after the optional plan construction, not only after restoration.
        unchanged=unchanged and before==offline()
        age=(datetime.now(timezone.utc)-datetime.fromisoformat(r['started_utc'])).total_seconds()/3600
        fresh=0<=age<=max_age_hours
        matched=unchanged and fresh and not changes
        return {'status':'matched_offline_copy' if matched else 'blocked','tables_checked':count,'source_rows':rows,'differences':changes,'source_unchanged_during_check':unchanged,'backup_fresh':fresh,'age_hours':round(age,6),'archive_sha256':r['sha256'],'source_sha256':before if unchanged else None,'migration_preflight':migration if matched else None,'migration_preflight_requested':include_migration,'sessions_excluded':True,'writers_locked':False,'postgresql_verified':False,'production_authorized':False}


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--source',type=Path,required=True);p.add_argument('--repository',type=Path,required=True);p.add_argument('--scratch',type=Path,required=True);p.add_argument('--run-id',required=True);p.add_argument('--max-age-hours',type=float,default=24);p.add_argument('--offline-copy',action='store_true',required=True);p.add_argument('--migration-preflight',action='store_true',help='Rebuild both private plans in memory, aggregate evidence only')
    a=p.parse_args()
    try:r=frozen_check(a.source,a.repository,a.scratch,a.run_id,a.max_age_hours,include_migration=a.migration_preflight);print(json.dumps(r,indent=2));return int(r['status']!='matched_offline_copy')
    except Exception as exc:print(json.dumps({'status':'blocked','error_type':type(exc).__name__,'production_authorized':False}));return 1

if __name__=='__main__':raise SystemExit(main())
