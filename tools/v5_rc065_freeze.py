"""Offline pilot freeze evidence; compare all persistent tables against a verified DFB.
No server lock, no mutation, no automatic cutover authorization.
"""
import argparse, json, os, sqlite3, tempfile
from datetime import datetime, timezone
from pathlib import Path
from sqlalchemy import create_engine
from backend.backup_job import read_receipt, validate_paths, private_dir, digest, exclusive
from backend.encrypted_backup import open_backup
from backend.pilot_transfer import fingerprint, exact_schema, meta, verified_source
from .v5_rc065_pg import private_file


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
    return {'base_plan_sha256':base['plan_sha256'],'special_plan_sha256':detail['plan_sha256'],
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
