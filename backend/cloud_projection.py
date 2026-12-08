"""Cloud3: audit an authenticated .dfb snapshot and optionally project synthetic data.
The pilot remains canonical. Never posts entries or sends data to Sage. No HTTP writes.
"""
import argparse
import json
import os
from pathlib import Path
import re
import sys
import tempfile
from collections import defaultdict
from decimal import Decimal

from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool

from . import collaboration as c, unified_projection as unified, unified_read
from . import normalized_bridge as bridge, sage_exchange as sage, external_adapter as external
from .cloud_backup import prepare_paths, private_dir, outside
from .cloud_config import ROOT, load_project_env, database_url
from .encrypted_backup import open_backup
from .pilot_transfer import verified_source
from .pg_recipe_url import recipe_url
from .recovery_drill import file_hash
from .cutover_readiness import inventory, write_private_report
from .release import RELEASE


class ProjectionError(ValueError):
    """Operator-safe failure."""


def sage_control(state, plan):
    """Exact disjoint partition of the controlled journal, not a Sage delivery proof."""
    rec = c.record_map(state)
    cid = plan['legacy']['company_links']['company_source_id']
    book = plan['ledger']
    entries = {e['source_entry_id']: e for e in book['entries']}
    lines = {l['source_line_id']: l for l in book['lines']}
    if len(entries) != book['entry_count'] or len(lines) != book['line_count']:
        raise ProjectionError('Identifiants journal dupliques.')
    by_entry = defaultdict(list)
    for line in lines.values():
        if line['source_entry_id'] not in entries:
            raise ProjectionError('Ligne hors journal controle.')
        by_entry[line['source_entry_id']].append(line)
    packages, acks, reserved, _, _ = sage.verify_receipts(rec)
    events, decisions, *_ = external.receipts(rec)
    status = {eid: 'not_reserved' for eid in entries}
    package_counts = {'awaiting_attestation': 0, 'attested': 0}
    for pid, (record, package) in packages.items():
        if record['company'] != cid:
            raise ProjectionError('Lot Sage hors societe.')
        bucket = 'attested' if pid in acks else 'awaiting_attestation'
        package_counts[bucket] += 1
        wanted = set(package['entry_hashes'])
        expected = {l['source_line_id'] for eid in wanted for l in by_entry[eid]}
        actual = {l['source_line_id'] for l in package['lines']}
        if not wanted <= set(entries) or expected != actual or len(actual) != len(package['lines']):
            raise ProjectionError('Lot Sage hors projection ou incomplet.')
        for eid in wanted:
            if status[eid] != 'not_reserved':
                raise ProjectionError('Double reservation Sage.')
            status[eid] = bucket
        for line in package['lines']:
            ref = lines[line['source_line_id']]
            if (line['source_entry_id'], Decimal(line['debit']), Decimal(line['credit'])) != (ref['source_entry_id'], ref['debit'], ref['credit']):
                raise ProjectionError('Ecart de montant journal / lot Sage.')
    if reserved != {(cid, eid) for eid, stage in status.items() if stage != 'not_reserved'}:
        raise ProjectionError('Reservations Sage non reconciliees.')
    counts = {k: {'entries': 0, 'lines': 0, 'debit': Decimal(0), 'credit': Decimal(0)} for k in ('not_reserved', 'awaiting_attestation', 'attested')}
    for eid, stage in status.items():
        debit = sum((l['debit'] for l in by_entry[eid]), Decimal(0))
        credit = sum((l['credit'] for l in by_entry[eid]), Decimal(0))
        if not by_entry[eid] or debit != credit:
            raise ProjectionError('Ecriture controlee non equilibree.')
        bucket = counts[stage]
        bucket['entries'] += 1; bucket['lines'] += len(by_entry[eid])
        bucket['debit'] += debit; bucket['credit'] += credit
    if any(sum(v[k] for v in counts.values()) != book[k2] for k,k2 in (('entries','entry_count'),('lines','line_count'),('debit','total_debit'),('credit','total_credit'))):
        raise ProjectionError('Totaux Sage non reconcilies.')
    incoming = {rid: m for rid, m in events.items() if m['company_id'] == cid and m['event']['system'] == 'sage'}
    if any(m['company_id'] != cid for m in events.values()):
        raise ProjectionError('Evenement externe hors societe.')
    reviews = {'pending': 0, 'attest_match': 0, 'reject': 0}
    for rid in incoming:
        reviews[decisions[rid]['decision'] if rid in decisions else 'pending'] += 1
    return {'journal_partition': {k: {a: format(b, 'f') if isinstance(b, Decimal) else b for a,b in v.items()} for k,v in counts.items()},
            'packages': package_counts, 'incoming_sage_reviews': reviews,
            'currency': book['currency'], 'exchange_currency_supported': book['currency'] == 'MAD',
            'source_ids_and_amounts_reconciled': True, 'live_sage_connection_verified': False,
            'external_delivery_proven': False, 'automatic_transmission': False, 'official_posting': False}


def normalized_target(value, source=None, restore=None):
    if os.getenv('DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST') != '1':
        raise ProjectionError('Accord explicite de recette PostgreSQL requis.')
    if not value:
        raise ProjectionError('DIAVIFIN_NORMALIZED_DATABASE_URL manquante.')
    dst = recipe_url(value)
    if not dst.database.startswith('diavifin_test_normalized_'):
        raise ProjectionError('Base distincte diavifin_test_normalized_* obligatoire.')
    # Compare database names even when host aliases differ; refuse overlapping roles.
    if source and not str(source).startswith('sqlite:') and recipe_url(source).database == dst.database:
        raise ProjectionError('La cible normalisee ne doit pas etre la base pilote.')
    if restore and recipe_url(restore).database == dst.database:
        raise ProjectionError('La cible normalisee ne doit pas etre la base de restauration.')
    return dst


def audit(archive, scratch, workspace, *, target=None, expected_digest=None):
    """Only accepts authenticated backups, verifies all pilot tables before planning.
    Optional target writes the existing synthetic projection atomically, then reads it
    independently. A committed target is not rolled back by a later readback failure.
    """
    if not isinstance(workspace, str) or not 1 <= len(workspace) <= 128 or '\x00' in workspace:
        raise ProjectionError('Dossier invalide.')
    if target is not None and (not isinstance(expected_digest,str) or not re.fullmatch('[0-9a-f]{64}',expected_digest)):
        raise ProjectionError('Empreinte de la revision approuvee requise.')
    if target is not None:
        target = normalized_target(target, database_url(), os.getenv('DIAVIFIN_RESTORE_DATABASE_URL'))
    scratch, archive = prepare_paths(scratch, archive)
    if not archive.is_file() or (os.name == 'posix' and archive.stat().st_mode & 0o077):
        raise ProjectionError('Archive privee .dfb (0600) requise.')
    sha = file_hash(archive)
    with tempfile.TemporaryDirectory(prefix='diavifin-cloud3-',dir=scratch) as td:
        candidate = Path(td)/'candidate.sqlite3'
        opened = open_backup(archive,candidate,scratch=td)
        if opened['revoked_sessions'] != 0:
            raise ProjectionError('Archive cloud2 sans sessions requise.')
        with verified_source(candidate,scratch=td) as (conn, integrity):
            row = conn.execute(text('SELECT revision,state,company_id FROM pilot_workspaces WHERE id=:w'),{'w':workspace}).one_or_none()
            if row is None:
                raise ProjectionError('Dossier absent de la sauvegarde.')
            revision, raw, company = row
            state = json.loads(raw)
        digest = bridge.state_digest(state)
        if file_hash(archive) != sha:
            raise ProjectionError('Archive modifiee pendant la verification.')
        if expected_digest is not None and expected_digest != digest:
            raise ProjectionError('Revision ou empreinte source differente du diagnostic.')
        plan = unified.prepare(state, workspace, revision)
        if plan['legacy']['company_links']['company_source_id'] != company:
            raise ProjectionError('Societe du dossier non reconciliee.')
        coverage = inventory(state, workspace, revision)
        control = sage_control(state,plan)
        report = {'release':RELEASE,'scope':'authenticated_backup_projection_recipe','status':'plan_verified_not_published',
                  'archive_sha256':sha,'workspace_id':workspace,'source_revision':revision,'source_state_sha256':digest,
                  'source_integrity':{k:v for k,v in integrity.items() if k!='candidate'},
                  'other_workspaces_not_assessed':integrity['workspaces']-1,
                  'inventory':coverage, 'sage':control,
                  'journal':{k:plan['report'][k] for k in ('approved_entries','approved_lines','total_debit','total_credit','explicit_proposal_links','ledger_excluded_entries','ledger_excluded_lines')},
                  'source_of_truth':'pilot_register','target_status':'not_contacted','official_posting':False,
                  'full_migration':False,'production_authorized':False}
        if target is not None:
            # Guard the target before the existing write transaction. No bootstrap,
            # no privileges changes, no automatic migration/SQL execution from .env.
            engine = create_engine(target,poolclass=NullPool,hide_parameters=True,connect_args={'connect_timeout':5})
            try:
                with engine.begin() as conn:
                    conn.execute(text('SET TRANSACTION READ ONLY'))
                    info = conn.execute(text("SELECT current_database(),current_setting('server_version_num')::int,current_setting('server_encoding'),current_user=session_user")).one()
                    if info[0]!=target.database or info[1]<150000 or info[2]!='UTF8' or not info[3]:
                        raise ProjectionError('Identite de la cible normalisee incompatible.')
                    if conn.execute(text("SELECT count(*) FROM pg_class cl JOIN pg_namespace n ON n.oid=cl.relnamespace WHERE n.nspname='public' AND left(cl.relname,6)='pilot_' ")).scalar_one():
                        raise ProjectionError('Cible melangee avec le pilote.')
                # Existing atomic extension refuses nonempty organization and checks
                # all mapped journal, commercial, analytical and budget values.
                result = unified.apply_synthetic(state, workspace, revision, target, org_code='CLOUD3_RECIPE')
                report['target_status'] = 'committed_recipe_readback_pending'
                report['transactional_readback'] = result['report']['exact_readback']
                report['mapped_business_readback'] = result['report']['migration_readback']
                # If this later proof fails the committed isolated target is kept;
                # report the failure explicitly rather than claiming a rollback.
                try:
                    with engine.begin() as conn:
                        conn.execute(text('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY'))
                        conn.execute(text("SET LOCAL statement_timeout='60s'"))
                        observed = unified_read.read_verified(conn,state,workspace,revision,journal_limit=1)
                        if (observed['source_revision'],observed['source_state_sha256'],observed['official_posting']) != (revision,digest,False):
                            raise ProjectionError('Preuve SQL non liee a la source.')
                    report['target_status']='verified_committed_recipe'
                    report['target_evidence']=observed['evidence']
                except Exception as exc:
                    report['target_status']='committed_recipe_readback_failed'
                    report['readback_error_type']=type(exc).__name__
                report['status']=report['target_status']
            finally:
                engine.dispose()
    report['temporary_plaintext_removed']=True
    return report


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--archive',type=Path,required=True);p.add_argument('--scratch',type=Path,required=True)
    p.add_argument('--workspace',required=True);p.add_argument('--report',type=Path,required=True)
    p.add_argument('--recipe-only',action='store_true',required=True,help='Synthetic data only; encrypted private scratch')
    p.add_argument('--apply-synthetic',action='store_true',help='Write a separate prepared empty normalized recipe database')
    p.add_argument('--expected-state-sha256',help='Required to apply; from prior dry-run report')
    a = p.parse_args()
    try:
        os.chdir(ROOT); load_project_env()
        if not a.report.is_absolute() or a.report.suffix != '.json' or a.report.exists() or a.report.is_symlink():
            raise ProjectionError('Nouveau rapport JSON absolu requis.')
        parent = private_dir(a.report.parent)
        scratch, archive = prepare_paths(a.scratch,a.archive)
        if not outside(parent,scratch) or not outside(scratch,parent):
            raise ProjectionError('Rapport et espace temporaire separes requis.')
        if a.apply_synthetic and not a.expected_state_sha256:
            raise ProjectionError('Empreinte du diagnostic obligatoire.')
        target = normalized_target(os.getenv('DIAVIFIN_NORMALIZED_DATABASE_URL'),database_url(),os.getenv('DIAVIFIN_RESTORE_DATABASE_URL')) if a.apply_synthetic else None
        report = audit(archive,scratch,a.workspace,target=target,expected_digest=a.expected_state_sha256)
        # Never print report contents, connection strings, SQL error values or data.
        try:
            write_private_report(parent/a.report.name,report)
        except Exception:
            if target is not None:
                print('Publication de recette possiblement validee : verifier la cible avant toute relance.',file=sys.stderr)
            raise
        print('Rapport prive : '+report['status']+' ; production_authorized=false')
        return 2 if report['target_status']=='committed_recipe_readback_failed' else 0
    except Exception as exc:
        print('Recette bloquee ; type : '+type(exc).__name__+' ; production_authorized=false',file=sys.stderr)
        return 1


if __name__=='__main__': raise SystemExit(main())
