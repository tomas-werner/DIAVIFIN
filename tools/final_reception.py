"""Final V4 reception: run isolated recipes on a single verified public package.
Never connects to real services, never activates production. Reports are structural
proof of the supplied recipe outputs, not signed attestations or external approval.
"""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from contextlib import contextmanager

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend.release import RELEASE, RECIPE_VERSION
from run_recipe import JS, PY, UI
from tools.package_release import REGISTRY_PATH, safe_files
from tools.verify_release import verify_manifest
from tools.reception_v3 import local_coverage
from tools.recipe_postgres_rc301 import PROFILES, clean_environment
from tools import cloud8_recipe as pg

EXTERNAL = {
    'normalized_cutover': 'Migration complete des formulaires, historiques, documents, droits et ecritures; reconciliation et bascule a source unique.',
    'group_budget_history': 'Valider le contrat candidat 20 tables, les recus et marqueurs, les droits INSERT/SELECT, la restauration, le redemarrage et les API historiques avant activation; distinct du modele normalise 162 tables.',
    'budget_mpi': 'Recette metier budgetaire MPI B01-B18 sur donnees autorisees, trois acteurs distincts, preuves privees et PV du seul perimetre budgetaire.',
    'neon': 'Recette PostgreSQL sur branche Neon isolee, compatibilite PG18, TLS, droits, RLS effective, restauration et cible operationnelle distincte.',
    'cloudinary': 'Archivage chiffre, relecture et restauration hors site.',
    'sage': 'Sage i7 natif, plans general et tiers MPI a 10 chiffres en texte, correspondances, aller-retour et rapprochement reel.',
    'power_bi': 'Validation Power BI Desktop/Service et confidentialite.',
    'imports': 'OCR de scans, volumes cibles et affectations multi-factures si requis par le perimetre final.',
    'accounting': 'Validation CGNC, fiscalite et calculs sur donnees autorisees par les responsables.',
    'security': 'Audit independant, protection des donnees et revue des habilitations.',
    'runtime': 'Concevoir et recetter le profil de production explicite, sans transformer le mode synthetique ni contourner les gardes de base, de reseau ou de secrets.',
    'hosting': 'Serveur cible, domaine, HTTPS, supervision, capacite, exercice de retour arriere.',
    'hosted_browser_ci': 'Recette navigateur HTTPS Docker obligatoire dans cloud6-recipe.yml sur le meme SHA; verifier separement son resultat et le serveur cible.',
    'windows_distribution': 'Recette Windows sur le meme SHA, essai sur serveur prive reel, signature Authenticode, mises a jour signees et distribution IT.' ,
    'approval': 'Recette utilisateurs, formation et autorisation formelle de production.'
}


def external_requirements(*, public_recipe=False):
    """The plan and final report must expose the same external blockers."""
    return {**EXTERNAL, **({'historical_register':
        'Verifier le registre historique prive original et le package complet sur poste autorise.'}
        if public_recipe else {})}


def expected(kind, *, public_recipe=False):
    if kind == 'local':
        scripts = [('test_public_recipe_rc072.py' if f == 'test_patrimoine_v5rc01.py' else f) for f in PY] if public_recipe else PY
        return JS + scripts
    if kind == 'browser':
        return UI + ['smoke_shared_browser.py']
    raise ValueError('Unknown suite')


def identity(commit, *, public_recipe=False):
    pg.validate_commit(commit)
    if os.getenv('GITHUB_ACTIONS') == 'true' and os.getenv('GITHUB_SHA') != commit:
        raise ValueError('CI commit mismatch')
    if (ROOT / 'private').exists():
        raise ValueError('Public recipe only')
    if public_recipe and (ROOT / REGISTRY_PATH).exists():
        raise ValueError('Historical register excluded from public recipe')
    return verify_manifest(ROOT, {p.as_posix() for p in safe_files(public_recipe=public_recipe)})['manifest_sha256']


@contextmanager
def stage_package(*, public_recipe=False):
    # Copy only the allowlisted package; the test process never sees local data,
    # secrets or a .env. The caller retains the original verified source.
    with tempfile.TemporaryDirectory(prefix='diavifin-final-') as td:
        target = Path(td) / 'source'
        target.mkdir(mode=0o700)
        assets = safe_files(public_recipe=public_recipe)
        for p in [*assets, Path('SHA256SUMS.txt')]:
            dst = target / p
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / p, dst)
        verify_manifest(target, {p.as_posix() for p in assets})
        yield target, Path(td)


def write(path, report):
    with Path(path).open('x', encoding='utf-8') as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
        f.write('\n')


def run_phase(kind, commit, *, shard=None, timeout=120, public_recipe=False, runner='docker'):
    manifest = identity(commit, public_recipe=public_recipe)
    if runner not in ('docker', 'native') or (kind != 'postgres' and runner != 'docker'):
        raise ValueError('Invalid PostgreSQL runner')
    if not 10 <= timeout <= 600:
        raise ValueError('Invalid timeout')
    if kind not in ('local', 'browser', 'architecture', 'postgres'):
        raise ValueError('Unknown phase')
    if (kind == 'postgres') != (type(shard) is int and 0 <= shard < pg.SHARD_COUNT):
        raise ValueError('Invalid shard')
    with stage_package(public_recipe=public_recipe) as (target, td):
        report_file = td / 'result.json'
        if kind == 'architecture':
            args = ['tools/audit_cloud7.py', '--output', str(report_file)]
        elif kind == 'postgres':
            args = ['tools/cloud8_recipe.py', 'run', '--execute', '--shard', str(shard), '--commit', commit,
                    '--timeout', '600', '--runner', runner, '--report', str(report_file)]
        else:
            args = ['run_recipe.py', '--timeout', str(timeout), '--report', str(report_file)]
            args += ['--jobs', '4'] if kind == 'local' else ['--browser-only', '--network-browser']
            if public_recipe:
                args.append('--public-recipe')
        env = clean_environment(os.environ)
        env.update(DIAVIFIN_RECIPE_NO_DOTENV='1', DIAVIFIN_CLOUD_MIRROR='0', PYTHONDONTWRITEBYTECODE='1')
        result = subprocess.run([sys.executable, *args], cwd=target, env=env, check=False)
        report = json.loads(report_file.read_text(encoding='utf-8')) if report_file.is_file() else {}
    if identity(commit, public_recipe=public_recipe) != manifest:
        raise ValueError('Package modified during recipe')
    # The underlying local runner already records its manifest. Reject a mismatch
    # instead of overwriting it. Other phases ran in the verified isolated copy.
    if kind in ('local', 'browser') and report.get('manifest_sha256') != manifest:
        raise ValueError('Recipe source mismatch')
    if report.get('build') not in (None, RELEASE):
        raise ValueError('Recipe build mismatch')
    return {'build': RELEASE, 'version': RECIPE_VERSION, 'kind': kind,
            'source_commit': commit, 'manifest_sha256': manifest, 'returncode': result.returncode,
            'production_authorized': False, 'result': report,
            'package_scope': 'public_recipe' if public_recipe else 'full_release',
            **({'shard_index': shard} if kind == 'postgres' else {})}


def bound(envelope, kind, manifest, commit, *, public_recipe=False):
    return (isinstance(envelope, dict) and envelope.get('kind') == kind
            and envelope.get('package_scope', 'full_release') == ('public_recipe' if public_recipe else 'full_release')
            and envelope.get('build') == RELEASE and envelope.get('version') == RECIPE_VERSION
            and envelope.get('source_commit') == commit and envelope.get('manifest_sha256') == manifest
            and type(envelope.get('returncode')) is int and envelope['returncode'] == 0
            and envelope.get('production_authorized') is False and isinstance(envelope.get('result'), dict))


# Technical coverage only. B17 uses an offline mirror, B11 an export fixture.
BUDGET_CASES = {
    'B01': ('test_sage_ten_digit_roundtrip_v51.py','test_sage_reference_plans_v5.py'),
    'B02': ('test_sage_intake_rc11.py','test_sage_distribution_v4.py','test_sage_reconciliation_v51.py',
            'test_sage_incremental_commit_v5.py','smoke_sage_distribution_v4.py','test_sage_incremental_browser_v5.py'),
    'B03': ('test_budget_monthly_import_v5.py','test_budget_import_http_excel.py'),
    'B04': ('test_budget_outlook_browser_v51.py','test_budget_actual_after_approval_v5.py'),
    'B05': ('test_market_draft_pilot_v5.py','test_budget_approval_browser_v5.py'),
    'B06': ('test_market_commitment_evidence_v5.py','test_market_detail_design_v5.py'),
    'B07': ('test_budget_commitment_reconciliation_v5.py','test_budget_commitments_v5.py','test_market_draft_pilot_v5.py'),
    'B08': ('test_pilot_cost_price_v5.py','test_allocation_correction_browser_v5.py'),
    'B09': ('test_pilot_project_forecast_v5.py','test_cost_price_forecast_browser_v5.py'),
    'B10': ('test_pilot_cash_forecast_v5.py',),
    'B11': ('test_pilot_budget_exports_v5.py','test_verify_budget_bi.py'),
    'B12': ('test_budget_actual_after_approval_v5.py','test_budget_dossier_contract.py'),
    'B13': ('test_market_draft_pilot_v5.py','test_budget_approval_browser_v5.py'),
    'B14': ('test_market_draft_pilot_v5.py','test_budget_dossier_contract.py'),
    'B15': ('test_budget_actual_after_approval_v5.py','test_budget_approval_browser_v5.py'),
    'B16': ('test_market_draft_pilot_v5.py','test_budget_actual_after_approval_v5.py'),
    'B17': ('test_vault_independent_recovery_v5.py','test_document_vault.py','test_recovery_drill_rc20.py'),
    'B18': ('test_assignment_v51.py','test_access_matrix_rc325a.py','test_team_work_rc8.py'),
}


def budget_evidence(by_kind, coverage):
    passed = {row['script'] for kind in ('local','browser') if coverage[kind]['passed']
              for row in by_kind[kind][0]['result']['results']
              if row['status']=='passed' and not row.get('explicit_skips')}
    return {case:dict(scripts=list(names), technical_scripts_passed=set(names)<=passed,
                      mpi_signoff=False) for case,names in BUDGET_CASES.items()}


def evaluate(reports, manifest, commit, *, public_recipe=False):
    """Fail closed on missing, stale, duplicate, skipped or mismatched evidence."""
    pg.validate_commit(commit)
    if not isinstance(manifest, str) or len(manifest) != 64 or any(c not in '0123456789abcdef' for c in manifest):
        raise ValueError('Invalid package digest')
    by_kind = {k: [] for k in ('local', 'browser', 'architecture', 'postgres')}
    malformed = 0
    for report in reports:
        if not isinstance(report, dict) or not isinstance(report.get('kind'), str) or report['kind'] not in by_kind:
            malformed += 1
        else:
            by_kind[report['kind']].append(report)
    valid_pg = []
    for r in by_kind['postgres']:
        if (bound(r, 'postgres', manifest, commit, public_recipe=public_recipe) and type(r.get('shard_index')) is int
                and r['result'].get('shard_index') == r['shard_index']):
            valid_pg.append(r['result'])
        else:
            # Include an invalid entry so a valid duplicate cannot hide it.
            valid_pg.append(None)
    consolidated = pg.aggregate(valid_pg, commit)
    verified_pg = consolidated['profiles_verified'] if consolidated['all_profiles_passed'] else []
    coverage = {}
    for k in ('local', 'browser'):
        rows = by_kind[k]
        if len(rows) != 1 or not bound(rows[0], k, manifest, commit, public_recipe=public_recipe):
            coverage[k] = {'status': 'missing_duplicate_or_invalid', 'passed': False, 'expected': len(expected(k, public_recipe=public_recipe))}
            continue
        r = rows[0]['result']
        scope = ('isolated_public_local_recipe' if k == 'local' else 'isolated_public_browser_recipe') if public_recipe else ('isolated_local_recipe' if k == 'local' else 'isolated_browser_recipe')
        flag = k == 'browser'
        scope_ok = (r.get('scope') == scope and r.get('private_mpi_included') is False
                    and r.get('browser_included') is flag and r.get('network_browser_included') is flag
                    and r.get('linux_backup_recipe_included') is True
                    and r.get('postgresql_executed') is False)
        if public_recipe:
            scope_ok = scope_ok and r.get('historical_register_verified') is False and r.get('excluded_full_release_checks') == ['test_patrimoine_v5rc01.py']
        check = local_coverage({**r, 'scope': 'isolated_local_recipe'}, expected(k, public_recipe=public_recipe), manifest, verified_pg)
        coverage[k] = {**check, 'status': 'checked', 'expected': len(expected(k, public_recipe=public_recipe)),
                       'reported_passed': r.get('passed'), 'passed': scope_ok and check['all_steps_covered']}
    a = by_kind['architecture']
    arch = len(a) == 1 and bound(a[0], 'architecture', manifest, commit, public_recipe=public_recipe)
    if arch:
        r = a[0]['result']
        arch = (r.get('build') == RELEASE and r.get('static_checks_passed') is True and r.get('errors') == []
                and r.get('postgresql_executed') is False and r.get('production_authorized') is False)
    checks = {'local': coverage['local']['passed'], 'browser': coverage['browser']['passed'],
              'static_architecture': bool(arch), 'postgresql': consolidated['all_profiles_passed'],
              'report_set': malformed == 0 and len(by_kind['postgres']) == pg.SHARD_COUNT}
    return {'build': RELEASE, 'version': RECIPE_VERSION, 'manifest_sha256': manifest, 'source_commit': commit,
            'scope': 'final_public_technical_reception_not_production' if public_recipe else 'final_technical_reception_not_production',
            'package_scope': 'public_recipe' if public_recipe else 'full_release', 'checks': checks, 'coverage': coverage,
            'postgresql': consolidated, 'malformed_reports': malformed,
            'budget_synthetic_evidence': budget_evidence(by_kind,coverage),
            'status': ('public_technical_recipe_passed_full_release_and_external_gates_required' if public_recipe else 'technical_recipe_passed_external_gates_required') if all(checks.values()) else 'blocked_or_incomplete',
            'external_gates': {k: {'status': 'not_validated_by_this_tool', 'requirement': v} for k, v in external_requirements(public_recipe=public_recipe).items()},
            **({'historical_register_verified': False} if public_recipe else {}),
            'production_authorized': False, 'production_cutover': False,
            'note': 'Reports structurally checked, not digitally signed; independent review and external acceptance remain mandatory.'}


def read_reports(directory):
    reports = []
    for p in sorted(Path(directory).rglob('phase-*.json')):
        try:
            if p.is_symlink() or not p.is_file() or p.stat().st_size > 8_000_000:
                raise ValueError('Invalid report file')
            reports.append(json.loads(p.read_text(encoding='utf-8')))
        except (ValueError, OSError):
            reports.append(None)
    return reports


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('action', choices=['plan', 'local', 'browser', 'architecture', 'postgres', 'merge'])
    p.add_argument('--commit', required=True)
    p.add_argument('--shard', type=int)
    p.add_argument('--report', required=True, type=Path)
    p.add_argument('--reports', type=Path)
    p.add_argument('--timeout', type=int, default=120)
    p.add_argument('--public-recipe', action='store_true', help='Neutral public CI, excludes historical register; not full-release evidence')
    p.add_argument('--runner', choices=('docker', 'native'), default='docker', help='Isolated PostgreSQL runner for postgres phase')
    a = p.parse_args()
    if a.report.exists() or a.report.resolve().is_relative_to(ROOT.resolve()):
        p.error('Choose a new report outside the source package')
    if (a.action == 'merge') != (a.reports is not None):
        p.error('--reports required for merge only')
    if a.action != 'postgres' and a.runner != 'docker':
        p.error('--runner native is for postgres only')
    try:
        manifest = identity(a.commit, public_recipe=a.public_recipe)
        if a.action == 'plan':
            report = {'build': RELEASE, 'manifest_sha256': manifest, 'source_commit': a.commit,
                      'package_scope': 'public_recipe' if a.public_recipe else 'full_release',
                      'local_scripts': expected('local', public_recipe=a.public_recipe), 'browser_scripts': expected('browser', public_recipe=a.public_recipe),
                      'postgresql_shards': pg.shards(), 'external_gates': external_requirements(public_recipe=a.public_recipe),
                      'status': 'plan_only', 'production_authorized': False}
            ok = True
        elif a.action == 'merge':
            report = evaluate(read_reports(a.reports), manifest, a.commit, public_recipe=a.public_recipe)
            ok = all(report['checks'].values())
        else:
            report = run_phase(a.action, a.commit, shard=a.shard, timeout=a.timeout, public_recipe=a.public_recipe, runner=a.runner)
            ok = report['returncode'] == 0
        write(a.report, report)
        print(report.get('status', a.action), '| production_authorized=false')
        return 0 if ok else 1
    except (OSError, ValueError, RuntimeError) as exc:
        write(a.report, {'build': RELEASE, 'status': 'blocked_precondition', 'error_type': type(exc).__name__, 'production_authorized': False})
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
