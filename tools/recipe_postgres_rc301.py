"""RC30.1: explicit, synthetic PostgreSQL 16 recipe in a private local Docker project.
No external DSN, no production data, no production permission. Plan is default.
"""
import argparse
import importlib.util
import json
import os
from pathlib import Path
import re
import secrets
import shlex
import signal
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend.release import RELEASE, RECIPE_VERSION
from tools.recipe_failure_diagnostic import parse_diagnostics
VERSION = RECIPE_VERSION
ADMIN_DB = 'diavifin_test_rc301_admin'
USER = 'diavifin_test'
# An explicit URL goes only to tests that expect a PG destination/runtime.
# The ledger bridge creates its source in SQLite. Giving it the normalized
# target via DIAVIFIN_TEST_DATABASE_URL would incorrectly use it as the pilot.
# Shared ordered migrations for normalized projection and journal profiles.
NORMALIZED_UPGRADES = (
        ('psql','database/migrations/019_ledger_bridge_RC26.sql'),
        ('psql','database/migrations/020_integrity_RC261.sql'),
        ('psql','database/migrations/021_business_relations_RC262.sql'),
        ('psql','database/migrations/022_legacy_normalization_RC311.sql'),
        ('psql','database/migrations/023_journal_analytic_RC321D.sql'),
        ('psql','database/migrations/024_budget_grain_RC321E.sql'),
)
PROFILES = {
    'normalized': (False, (('bash', 'database/recipe_sage_rc25.sh'),
        ('psql', 'database/migrations/019_ledger_bridge_RC26.sql'),
        ('psql', 'database/migrations/020_integrity_RC261.sql'),
        ('python', 'tests/test_ledger_bridge_rc26.py', '--postgres'),
        ('psql', 'database/RC261_integrity_test.sql'),
        ('python', 'tests/test_integrity_concurrency_rc261.py'),
        ('psql', 'database/migrations/021_business_relations_RC262.sql'),
        ('python', 'tests/test_business_relations_postgres_rc262.py'),
        ('psql', 'database/migrations/022_legacy_normalization_RC311.sql'), ('psql','database/migrations/023_journal_analytic_RC321D.sql'), ('psql','database/migrations/024_budget_grain_RC321E.sql'), ('psql','database/RC321E_budget_grain_test.sql'), ('catalog',))),
    'legacy': (True, (('bash', 'database/recipe_normalized.sh'),
        ('psql','database/migrations/019_ledger_bridge_RC26.sql'),
        ('psql','database/migrations/020_integrity_RC261.sql'),
        ('psql','database/migrations/021_business_relations_RC262.sql'),
        ('psql','database/migrations/022_legacy_normalization_RC311.sql'),
        ('python','tests/test_legacy_normalization_rc311.py'))),
    'unified': (False, (('bash', 'database/recipe_normalized.sh'),
        *NORMALIZED_UPGRADES, ('psql','database/RC321E_budget_grain_test.sql'),
        ('python','tests/test_unified_projection_rc312.py','--postgres'),
        ('psql','database/RC312_unified_audit.sql'),
        ('psql','database/RC321_reconciliation_audit.sql'),
        ('psql','database/RC321C_analytic_audit.sql'),('psql','database/RC321D_journal_analytic_audit.sql'))),
    'v4-migration': (False, (('bash','database/recipe_normalized.sh'),
        *NORMALIZED_UPGRADES,
        ('python','tests/test_migration_v4rc11.py','--postgres'),
        ('python','tests/test_reference_migration_v4rc22.py','--postgres'),
        ('python','tests/test_intercompany_migration_v4rc22.py','--postgres'),
        ('python','tests/test_report_snapshot_migration_v4rc22.py','--postgres'),
        ('python','tests/test_global_transaction_rehearsal_v4rc22.py','--postgres'),
        ('psql','database/RC22_analysis_basis_rehearsal.sql'),
        ('psql','database/RC312_unified_audit.sql'),
        ('psql','database/RC321_reconciliation_audit.sql'),
        ('psql','database/RC_V4_RC11_migration_audit.sql'))),
    'budget-unified': (False, (('bash','database/recipe_normalized.sh'),
        *NORMALIZED_UPGRADES,
        ('python','tests/test_budget_projection_rc321f.py','--postgres'),
        ('psql','database/RC312_unified_audit.sql'),
        ('psql','database/RC321_reconciliation_audit.sql'),
        ('psql','database/RC321F_budget_projection_audit.sql'),
        ('psql','database/RC_V5_normalized_budget_lock_rehearsal.sql'),
        ('python','tests/test_normalized_budget_lock_concurrency_v5.py'),
        ('python','tests/test_budget_readback_v51.py'))),
    'cloud-projection': (False, (('bash','database/recipe_normalized.sh'),
        *NORMALIZED_UPGRADES,
        ('psql','database/RC321E_budget_grain_test.sql'),
        ('python','tests/test_cloud_projection_rc325a.py','--postgres'),
        ('psql','database/RC312_unified_audit.sql'),
        ('psql','database/RC321_reconciliation_audit.sql'))),
    'cloud-journal': (False, (('bash','database/recipe_normalized.sh'),
        *NORMALIZED_UPGRADES,
        ('psql','database/migrations/025_cloud4_transaction_recipe.sql'),
        ('psql','database/migrations/026_cloud7_relation_indexes.sql'),
        ('psql','database/RC_CLOUD7_relation_test.sql'),
        ('psql','integrations/neutral/v5_preferences/01_INSTALL_RECETTE.sql'),
        ('psql','integrations/neutral/v5_references/01_INSTALL_RECETTE.sql'),
        ('psql','integrations/neutral/v5_commercial_references/01_INSTALL_RECETTE.sql'),
        ('psql','integrations/neutral/v5_accounting_setup/01_INSTALL_RECETTE.sql'),
        ('psql','integrations/neutral/v5_accounting_approval/01_INSTALL_RECETTE.sql'),
        ('psql','integrations/neutral/v5_numbered_journal/01_INSTALL_RECETTE.sql'),
        ('psql','integrations/neutral/v5_ledger_report/01_INSTALL_RECETTE.sql'),
        ('psql','integrations/neutral/v5_reversal/01_INSTALL_RECETTE.sql'),
        ('psql','integrations/neutral/v5_matching/01_INSTALL_RECETTE.sql'),
        ('psql','integrations/neutral/v5_bank_reconciliation/01_INSTALL_RECETTE.sql'),
        ('python','tests/test_cloud_journal_rc325a.py','--postgres'),
        ('python','tests/test_normalized_preferences_v5alpha.py','--postgres'),
        ('python','tests/test_normalized_references_v5alpha.py','--postgres'),
        ('python','tests/test_normalized_commercial_references_v5alpha.py','--postgres'),
        ('python','tests/test_normalized_accounting_setup_v5alpha.py','--postgres'),
        ('python','tests/test_normalized_accounting_approval_v5alpha.py','--postgres'),
        ('python','tests/test_normalized_numbered_journal_v5alpha.py','--postgres'),
        ('python','tests/test_normalized_ledger_report_v5alpha.py','--postgres'),
        ('python','tests/test_normalized_reversal_v5alpha.py','--postgres'),
        ('python','tests/test_normalized_matching_v5alpha.py','--postgres'),
        ('python','tests/test_normalized_bank_reconciliation_v5alpha.py','--postgres'),
        ('psql','integrations/neutral/v5_closure/01_INSTALL_RECETTE.sql'),
        ('python','tests/test_normalized_closing_v5alpha.py','--postgres'),
        ('psql','integrations/neutral/v5_opening/01_INSTALL_RECETTE.sql'),
        ('python','tests/test_normalized_opening_v5alpha.py','--postgres'),
        ('psql','integrations/neutral/v5_bank_continuity/01_INSTALL_RECETTE.sql'),
        ('python','tests/test_normalized_bank_continuity_v5alpha.py','--postgres'),
        ('psql','integrations/neutral/v5_statements/01_INSTALL_RECETTE.sql'),
        ('python','tests/test_normalized_statements_v5alpha.py','--postgres'),
        ('psql','integrations/neutral/v5_result/01_INSTALL_RECETTE.sql'),
        ('python','tests/test_normalized_result_v5alpha.py','--postgres'),
        ('psql','integrations/neutral/v5_funding/01_INSTALL_RECETTE.sql'),
        ('python','tests/test_normalized_funding_v5alpha.py','--postgres'),
        ('psql','integrations/neutral/v5_etic/01_INSTALL_RECETTE.sql'),
        ('python','tests/test_normalized_etic_v5alpha.py','--postgres'),
        ('psql','integrations/neutral/v5_rc054_adapter/01_ROLE_RECETTE.sql'),
        ('python','tests/test_normalized_pg_adapter_rc054.py','--postgres'),
        ('python','tests/test_market_source_postgres_rc073.py'))),
    'bridge': (True, (('bash', 'database/recipe_normalized.sh'), ('python', 'tests/test_normalized_bridge.py'))),
    'projection': (True, (('bash', 'database/recipe_projection_rc13.sh'),)),
    'commercial': (True, (('bash', 'database/recipe_commercial_rc21.sh'),)),
    'pilot': (True, (('bash', 'database/recipe_pilot_rc12.sh'), ('python', 'tests/test_records.py'))),
    'pilot-repository': (True, (('python', 'tests/test_pilot_repository_rc321b.py'), ('psql','database/RC321B_pilot_head_audit.sql'))),
    'access-matrix': (True, (('python','tests/test_access_matrix_rc325a.py'),)),
    'acl': (True, (('python', 'tests/test_read_access_rc6.py'),)),
    'team': (True, (('python', 'tests/test_team_work_rc8.py'),)),
    'transfer': (True, (('bash', 'database/recipe_pilot_transfer_rc14.sh'),)),
    'proposals': (True, (('python', 'tests/test_accounting_proposals_rc271.py'),)),
    'workflow': (True, (('python', 'tests/test_workflow_builder_rc302.py'),)),
    'workflow-cloud10': (True, (('python','tests/test_workflow_cloud10.py'),)),
    'reporting': (True, (('python', 'tests/test_management_reporting_rc294.py'),)),
    'annual': (True, (('python', 'tests/test_annual_close_rc313.py'),)),
    'etic-review': (True, (('python','tests/test_etic_review_rc322c.py'),)),
    'funding-table': (True, (('python', 'tests/test_funding_table_rc322b.py'),)),
    'annual-continuity': (True, (('python', 'tests/test_opening_continuity_rc322a.py'),)),
    'fiscal-reference': (True, (('python', 'tests/test_fiscal_reference_rc323a.py'),)),
    'framework-readiness': (True, (('python', 'tests/test_framework_readiness_rc322f.py'),)),
    'chart': (True, (('python', 'tests/test_chart_import_rc313.py'),)),
    'delegation': (True, (('python', 'tests/test_delegations_rc314.py'),)),
    'external-batches': (True, (('python', 'tests/test_external_batches_rc315.py'),)),
    'partial-disposal': (True, (('python', 'tests/test_partial_disposal_rc322d.py'),)),
    'adjustment-review': (True, (('python', 'tests/test_adjustment_review_rc322e.py'),)),
    'adjustment-lock': (True, (('python', 'tests/test_adjustment_lock_rc322e.py'),)),
    'year-end': (True, (('python', 'tests/test_year_end_operations_rc318.py'),)),
    'year-end-loss': (True, (('python', 'tests/test_year_end_operations_rc318.py', '--loss'),)),
    'income-tax-review': (True, (('python', 'tests/test_income_tax_review_rc323c.py'),)),
    'tax-calendar': (True, (('python', 'tests/test_tax_calendar_rc323e.py'),)),
    'fiscal-risk-calendar': (True, (('python', 'tests/test_fiscal_risk_rc323f.py', 'calendar'),)),
    'fiscal-risk-vat': (True, (('python', 'tests/test_fiscal_risk_rc323f.py', 'vat'),)),
    'fiscal-risk-is': (True, (('python', 'tests/test_fiscal_risk_rc323f.py', 'is'),)),
    'fiscal-risk-ras': (True, (('python', 'tests/test_fiscal_risk_rc323f.py', 'ras'),)),
    'withholding-review': (True, (('python', 'tests/test_withholding_review_rc323d.py'),)),
    'vat-declaration-review': (True, (('python', 'tests/test_vat_declaration_review_rc323b.py'),)),
    'vat-timing': (True, (('python', 'tests/test_vat_timing_rc319.py'),)),
    'financial-diagnostic': (True, (('python','tests/test_financial_diagnostic_rc324b.py'),)),
    'financial-scoring': (True, (('python','tests/test_financial_scoring_rc324c.py'),)),
    'direction-cockpit': (True, (('python','tests/test_direction_cockpit_rc324f.py'),)),
    'group-scope': (True, (('python','tests/test_group_scope_rc324e.py'),)),
    'valuation-review': (True, (('python','tests/test_valuation_review_rc324d.py'),)),
    'financial-quality': (True, (('python','tests/test_financial_quality_rc324a.py'),)),
    'advanced-finance': (True, (('python','tests/test_advanced_finance_rc320.py'),)),
    'vat-review': (True, (('python', 'tests/test_vat_reconciliation_rc317.py'),)),
    'db-runtime': (True, (('python', 'tests/test_db_runtime_v4rc10.py'),)),
    'security-admin': (True, (('python', 'tests/test_security_admin_v4rc19.py'),)),
    'group-budget-history': (True, (('python','tests/test_group_budget_schema_v5.py','--postgres'),)),
    'group-budget-api': (True, (('python','tests/test_group_budget_v5.py','--postgres'),)),
    'v5-sage-incremental': (True, (('python','tests/test_sage_incremental_commit_v5.py'),)),
    'v5-actual-allocation': (True, (('bash','database/recipe_v5_actual_allocation.sh'),)),
    'v51-load': (True, (('python','tests/test_load_rc303.py','--postgres'),)),
    'v51-sage': (True, (('python','tests/test_sage_ten_digit_roundtrip_v51.py','--postgres'),)),
    'v51-sage-projection': (True, (('bash','database/recipe_normalized.sh'),
        *NORMALIZED_UPGRADES,
        ('python','tests/test_sage_ten_digit_roundtrip_v51.py','--projection'))),
}


def runner_major(runner):
    if runner in ('docker','native'):return 16
    if runner=='native18':return 18
    raise ValueError('Unknown PostgreSQL recipe runner')


def expected_steps(profiles, runner='docker'):
    """Exact steps of a successful isolated recipe, shared by evidence gates."""
    if runner=='docker':
        result=['compose-version','start-isolated-postgres','confirm-server-identity']
    elif runner in ('native','native18'):
        result=['native-postgres-version','init-isolated-postgres','start-isolated-postgres','create-isolated-admin-db','confirm-server-identity']
    else:raise ValueError('Unknown PostgreSQL recipe runner')
    for name in profiles:
        result.extend([name + ':create-empty-db', name + ':verify-db'])
        result.extend(name + ':' + ('runtime-catalog' if cmd == ('catalog',) else cmd[1])
                      for cmd in PROFILES[name][1])
        result.append(name + ':physical-readback')
    result.append('remove-own-project-and-volume' if runner=='docker' else 'stop-and-remove-own-native-cluster')
    return result


def steps_complete(report, profiles):
    steps = report.get('steps')
    runner=report.get('runner','docker')
    try:major=runner_major(runner)
    except ValueError:return False
    if report.get('postgresql_major',16)!=major:return False
    version=report.get('server_version_num')
    if (major==18 or version is not None) and (type(version) is not int or not major*10000<=version<(major+1)*10000):return False
    return (isinstance(steps, list)
            and all(isinstance(s, dict) and s.get('status') == 'passed'
                    and type(s.get('returncode')) is int and s['returncode'] == 0
                    and s.get('unexpected_skip', False) is False for s in steps)
            and [s.get('step') for s in steps] == expected_steps(profiles,runner))


def clean_environment(source):
    prefixes = ('DIAVIFIN_', 'PG', 'POSTGRES_', 'COMPOSE_', 'DOCKER_', 'CLOUDINARY_', 'NEON_')
    return {k: v for k, v in source.items() if not k.upper().startswith(prefixes) and k.upper() not in {'DATABASE_URL', 'SQLALCHEMY_DATABASE_URI', 'PYTHONOPTIMIZE', 'PYTHONPATH', 'PYTHONHOME', 'BASH_ENV', 'ENV'}}


def env_for(base, profile, port, password, tempdir):
    if profile != 'admin' and profile not in PROFILES:
        raise ValueError('Unknown profile')
    db = {'rc064-structure':'diavifin_test_normalized_cloud4','cloud-projection':'diavifin_test_normalized_cloud3','cloud-journal':'diavifin_test_normalized_cloud4','db-runtime':'diavifin_test_rc10_runtime','security-admin':'diavifin_test_rc19_security','v5-sage-incremental':'diavifin_test_sage_incremental','v5-actual-allocation':'diavifin_test_actual_allocation'}.get(profile,'diavifin_test_rc301_' + profile.replace('-', '_'))
    if not re.fullmatch(r'diavifin_test_[a-z0-9_]{1,40}', db):
        raise ValueError('Invalid generated database identifier')
    if not 1024 <= port <= 65535 or not re.fullmatch(r'[0-9a-f]{48}', password):
        raise ValueError('Invalid generated connection parameters')
    env = dict(base, PGHOST='127.0.0.1', PGPORT=str(port), PGUSER=USER,
               PGPASSWORD=password, PGDATABASE=db, PGCONNECT_TIMEOUT='5',
               DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST='1',
               DIAVIFIN_RECIPE_NO_DOTENV='1', DIAVIFIN_CLOUD_MIRROR='0',
               DIAVIFIN_DATABASE_URL='sqlite:///' + (Path(tempdir) / 'fallback.sqlite3').as_posix(),
               DIAVIFIN_ARCHIVE_KEY_FILE=str(Path(tempdir) / 'archive.key'),
               DIAVIFIN_BACKUP_KEY_FILE=str(Path(tempdir) / 'backup.key'))
    if profile in PROFILES and PROFILES[profile][0]:
        env['DIAVIFIN_TEST_DATABASE_URL'] = f'postgresql+psycopg://{USER}:{password}@127.0.0.1:{port}/{db}'
    if profile == 'v5-actual-allocation':
        prefix=f'postgresql+psycopg://{USER}:{password}@127.0.0.1:{port}/'
        env['DIAVIFIN_ALLOCATION_PROJECTION_TEST_URL']=prefix+'diavifin_test_allocation_projection'
        env['DIAVIFIN_ALLOCATION_NORMALIZED_TEST_URL']=prefix+'diavifin_test_allocation_normalized'
    return env


def prerequisites():
    programs = {x: bool(shutil.which(x)) for x in ('docker', 'psql', 'bash', 'node')}
    modules = {x: importlib.util.find_spec(x) is not None for x in ('psycopg', 'sqlalchemy', 'fastapi', 'httpx', 'openpyxl')}
    # Linux/WSL local daemon only. No inherited remote Docker context.
    return {'programs': programs, 'modules': modules, 'local_docker_socket': Path('/var/run/docker.sock').is_socket()}


def readiness(checks):
    return all(checks['programs'].values()) and all(checks['modules'].values()) and checks['local_docker_socket']


def catalog_ok(report, major=16):
    # Lower bounds match the previously inventoried normalized contract; do not
    # mistake counts for completeness. Index candidates are informational.
    zeros = ('unvalidated_constraints', 'unvalidated_domain_constraints', 'disabled_triggers', 'invalid_indexes', 'rls_missing', 'sage_views_missing_protection', 'pilot_tables_in_normalized')
    try:
        return (report['database_is_disposable'] is True and report['production_authorized'] is False
                and major in (16,18) and major*10000 <= report['server_version_num'] < (major+1)*10000 and report['encoding'] == 'UTF8'
                and report['schemas'] == 19 and report['tables'] >= 147 and report['foreign_keys'] >= 720
                and report['rls_expected'] == 12 and report['sage_views_expected'] == 6
                and all(report[x] == 0 for x in zeros))
    except (KeyError, TypeError):
        return False


def launch(cmd, env, timeout):
    # Linux/WSL: terminate the whole child process group, including shell descendants.
    with subprocess.Popen(cmd, cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True) as proc:
        try:
            stdout, stderr = proc.communicate(timeout=timeout)
        except (subprocess.TimeoutExpired, KeyboardInterrupt):
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            proc.communicate()
            raise
        return subprocess.CompletedProcess(cmd, proc.returncode, stdout, stderr)


# Known exclusions are SQLite-only assertions already covered by the local
# recipe. An unexpected SKIP in a PostgreSQL step is a failed profile.
LOCAL_ONLY_SKIPS = {
    'tests/test_annual_close_rc313.py': {'SKIP SQLite-only restoration in PostgreSQL profile'},
    'tests/test_chart_import_rc313.py': {'SKIP SQLite-only restoration in PostgreSQL profile'},
    'tests/test_external_batches_rc315.py': {'SKIP SQLite copy restore in PostgreSQL profile'},
    'tests/test_partial_disposal_rc322d.py': {'SKIP SQLite-only restoration in PostgreSQL profile', 'SKIP additional isolated SQLite fixture variants in PostgreSQL profile'},
    'tests/test_year_end_operations_rc318.py': {'SKIP SQLite-only restoration in PostgreSQL profile'},
}


def postgres_skip_check(label, stdout, stderr):
    skips = [line.strip() for line in (stdout+'\n'+stderr).splitlines() if line.strip().startswith('SKIP')]
    allowed = LOCAL_ONLY_SKIPS.get(label.partition(':')[2], set())
    return len(skips), all(s in allowed for s in skips) and len(skips)==len(set(skips))


def failure_frames(stderr):
    """Expose repository-relative traceback positions, not messages or DSNs."""
    frames = []
    for name, line in re.findall(r'(?m)^  File "([^"\r\n]+)", line ([0-9]+), in ', stderr):
        try:
            path = Path(name).resolve().relative_to(ROOT).as_posix()
        except (ValueError, OSError):
            continue
        if re.fullmatch(r'(?:tests|backend|tools)/[A-Za-z0-9_./-]+\.py', path):
            frames.append({'file': path, 'line': int(line)})
    return frames[-8:]


def task(report, label, cmd, env, timeout, check=None):
    start = time.monotonic()
    entry = {'step': label}
    try:
        r = launch(cmd, env, timeout)
        entry['returncode'] = r.returncode
        entry['explicit_skip_count'], skips_ok = postgres_skip_check(label, r.stdout, r.stderr)
        entry['unexpected_skip'] = not skips_ok
        entry['status'] = 'passed' if r.returncode == 0 and skips_ok and (check is None or check(r.stdout)) else 'failed'
        if entry['status'] == 'failed':
            entry['failure_frames'] = failure_frames(r.stderr)
            entry['failure_diagnostics'] = parse_diagnostics(r.stderr)
    except subprocess.TimeoutExpired:
        entry['status'] = 'timeout'
    except (OSError, ValueError, TypeError, KeyError):
        entry['status'] = 'failed'
    entry['seconds'] = round(time.monotonic() - start, 2)
    report['steps'].append(entry)
    # Never echo child stdout/stderr (may include DSNs even on synthetic tests).
    print(entry['status'].upper(), label, flush=True)
    return entry['status'] == 'passed'


def free_loopback_port():
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


def execute(report, profiles, timeout):
    base = clean_environment(os.environ)
    port = free_loopback_port()
    password = secrets.token_hex(24)
    project = 'diavifinrc301' + secrets.token_hex(8)
    report['docker_project'] = project
    report['loopback_port'] = port
    docker_env = dict(base, DIAVIFIN_RC301_PASSWORD=password, DIAVIFIN_RC301_PORT=str(port))
    compose = ['docker', '--host', 'unix:///var/run/docker.sock', 'compose', '--project-name', project,
               '--project-directory', str(ROOT), '--env-file', '/dev/null', '-f', str(ROOT / 'compose.rc301.yaml')]
    # Explicit -p and -f, unique project, no bind mount, never use arbitrary DSNs.
    if not task(report, 'compose-version', compose + ['version'], docker_env, 20):
        return
    report['postgresql_attempted'] = True
    try:
        if not task(report, 'start-isolated-postgres', compose + ['up', '-d', '--wait', '--wait-timeout', '90'], docker_env, 240):
            return
        with tempfile.TemporaryDirectory(prefix='diavifin-rc301-') as td:
            execute_profiles(report,profiles,timeout,base,port,password,td)
    finally:
        # Only the project created with the unpredictable local name above.
        report['cleanup_passed'] = task(report, 'remove-own-project-and-volume', compose + ['down', '--volumes', '--remove-orphans'], docker_env, 120)


def execute_profiles(report,profiles,timeout,base,port,password,td):
    admin = env_for(base, 'admin', port, password, td)
    psql = ['psql', '-X', '-q', '-v', 'ON_ERROR_STOP=1', '-At']
    # Authentication with unique per-run credentials and exact server major.
    major=runner_major(report['runner'])
    def check_identity(stdout):
        match=re.fullmatch(r'diavifin_test_rc301_admin\|diavifin_test\|([0-9]{6})\|UTF8',stdout.strip())
        if not match or not major*10000<=int(match[1])<(major+1)*10000:return False
        report['server_version_num']=int(match[1]);return True
    if not task(report, 'confirm-server-identity', psql + ['-c', "SELECT current_database()||'|'||current_user||'|'||current_setting('server_version_num')||'|'||current_setting('server_encoding')"], admin, 20, check_identity):
        return
    report['postgresql_connected'] = True
    for profile in profiles:
        profile_dir = Path(td) / profile
        profile_dir.mkdir()
        env = env_for(base, profile, port, password, profile_dir)
        db = env['PGDATABASE']
        if not task(report, profile + ':create-empty-db', psql + ['-c', 'CREATE DATABASE ' + db], admin, 30):
            continue
        if not task(report, profile + ':verify-db', psql + ['-c', "SELECT current_database()"], env, 15, lambda s: s.strip() == db):
            continue
        for cmd in PROFILES[profile][1]:
            if cmd == ('catalog',):
                def check_catalog(stdout):
                    data = json.loads(stdout.strip())
                    report['catalog'] = data
                    return catalog_ok(data,major)
                passed = task(report, profile + ':runtime-catalog', psql + ['-f', 'database/RC301_catalog_audit.sql'], env, timeout, check_catalog)
            else:
                actual = psql + ['-f', cmd[1]] if cmd[0] == 'psql' else [sys.executable if cmd[0] == 'python' else cmd[0], *cmd[1:]]
                # Existing shell scripts invoke `python`; explicitly resolve to the
                # current interpreter's directory (venv invocation recommended).
                env['PATH'] = str(Path(sys.executable).parent) + os.pathsep + env.get('PATH', '')
                passed = task(report, profile + ':' + cmd[1], actual, env, timeout)
            if not passed:
                break
        else:
            # Confirm the target actually received rows, even if an old
            # test were to silently fall back to SQLite.
            if profile == 'rc064-structure':
                sql = "SELECT count(*) FROM pg_catalog.pg_class WHERE oid=to_regclass('cloud4.submission')"
            elif profile == 'rc064-transaction':
                sql = 'SELECT count(*) FROM pilot_bridge.projection_manifest m JOIN ledger_projection.snapshot s ON (m.workspace_id,m.company_id,m.source_revision,m.source_state_sha256)=(s.workspace_id,s.company_id,s.revision,s.source_sha256) JOIN ledger_projection.seal z ON (z.workspace_id,z.company_id,z.revision)=(s.workspace_id,s.company_id,s.revision)'
            elif profile == 'normalized':
                sql = 'SELECT count(*) FROM ledger_projection.snapshot'
            elif profile == 'budget-unified':
                sql = "SELECT count(*) FROM planning.budget_line b JOIN pilot_bridge.source_map m ON m.target_table='planning.budget_line' AND m.target_id=b.id JOIN pilot_bridge.projection_manifest p ON p.workspace_id=m.workspace_id AND p.company_id=b.company_id AND p.source_revision=m.source_revision"
            elif profile == 'v4-migration':
                sql = "SELECT count(*) FROM operations.asset_movement m JOIN operations.fixed_asset a ON (m.company_id,m.asset_id)=(a.company_id,a.id) JOIN pilot_bridge.source_map s ON s.target_table='operations.asset_movement' AND s.target_id=m.id JOIN pilot_bridge.projection_manifest p ON p.workspace_id=s.workspace_id AND p.company_id=m.company_id AND p.source_revision=s.source_revision"
            elif profile == 'cloud-journal':
                sql = "SELECT count(*) FROM configuration.form_preference p JOIN core.app_user u ON u.id=p.user_id WHERE u.external_subject='v5pref_bob' AND p.preferences->'grid_v1'->>'revision'='1' AND EXISTS(SELECT 1 FROM cloud4.submission s JOIN accounting.journal_entry e ON (e.company_id,e.id)=(s.company_id,s.entry_id) WHERE s.state='approved' AND e.posting_state='posted' AND e.validation_status='validated') AND EXISTS(SELECT 1 FROM core.project q JOIN core.establishment t ON (t.company_id,t.id)=(q.company_id,q.establishment_id) JOIN core.cost_center c ON (c.company_id,c.id)=(q.company_id,q.cost_center_id) JOIN core.app_user a ON a.id=q.created_by WHERE a.external_subject='v5ref_alice' AND q.code='PRJ-001' AND q.row_version=4 AND q.validation_status='validated') AND EXISTS(SELECT 1 FROM core.fiscal_year y JOIN core.company c ON c.id=y.company_id WHERE c.code='V5_REVIEW_A' AND y.label='Synthetic FY 2028' AND (SELECT count(*) FROM core.period p WHERE p.company_id=y.company_id AND p.fiscal_year_id=y.id)=12 AND EXISTS(SELECT 1 FROM accounting.account a WHERE a.company_id=y.company_id AND a.code='0514' AND a.active AND a.validation_status='validated')) AND EXISTS(SELECT 1 FROM cloud4.submission n JOIN accounting.journal_entry e ON (e.company_id,e.id)=(n.company_id,n.entry_id) JOIN core.company c ON c.id=e.company_id WHERE c.code='V5_NUMBER_A' AND n.request_id='v5auto_first' AND n.state='approved' AND e.entry_number='V5A-000000000006' AND e.posting_state='posted') AND EXISTS(SELECT 1 FROM cloud4.reversal_link r JOIN cloud4.submission s ON (s.company_id,s.request_id)=(r.company_id,r.request_id) JOIN accounting.journal_entry e ON (e.company_id,e.id)=(r.company_id,r.reversal_entry_id) JOIN accounting.journal_entry o ON (o.company_id,o.id)=(r.company_id,r.original_entry_id) JOIN core.company c ON c.id=r.company_id WHERE c.code='V5_REV_A' AND r.request_id='v5auto_rev_first' AND s.state='approved' AND e.posting_state='posted' AND o.posting_state='posted')"
            elif profile in {'unified','cloud-projection'}:
                sql = 'SELECT count(*) FROM pilot_bridge.projection_manifest m JOIN ledger_projection.snapshot s ON m.workspace_id=s.workspace_id AND m.company_id=s.company_id AND m.source_revision=s.revision AND m.source_state_sha256=s.source_sha256 JOIN ledger_projection.seal z ON (z.workspace_id,z.company_id,z.revision)=(s.workspace_id,s.company_id,s.revision)'
            elif profile in {'bridge', 'projection', 'commercial', 'legacy'}:
                sql = 'SELECT count(*) FROM pilot_bridge.source_map'
            elif profile == 'db-runtime':
                sql = 'SELECT count(*) FROM public.pilot_records'
            elif profile in ('group-budget-history','group-budget-api'):
                sql = "SELECT count(*) FROM public.pilot_group_budget_snapshots s JOIN public.pilot_admin_events a ON a.action='group_budget_snapshot_created' AND a.target=s.scope_key||':'||s.version_no::text||':'||s.receipt_digest AND a.actor_id=s.actor_id WHERE (SELECT count(*) FROM public.pilot_group_budget_snapshots)=2 AND (SELECT count(*) FROM public.pilot_admin_events WHERE action='group_budget_snapshot_created')=2 AND (SELECT count(*) FROM information_schema.tables WHERE table_schema='public' AND table_type='BASE TABLE')=20"
            elif profile in ('v5-sage-incremental','v5-actual-allocation'):
                sql = 'SELECT count(*) FROM public.pilot_records'
            elif profile == 'v51-load':
                sql = ("SELECT count(*) FROM public.pilot_workspaces w "
                       "JOIN public.pilot_record_checkpoints c ON c.workspace_id=w.id AND c.revision=w.revision "
                       "WHERE w.revision=18 AND (SELECT count(*) FROM public.pilot_records WHERE workspace_id=w.id)=501 "
                       "AND (SELECT count(*) FROM public.pilot_record_events WHERE workspace_id=w.id AND action='update')=17")
            elif profile == 'v51-sage':
                sql = ("SELECT count(*) FROM public.pilot_workspaces w WHERE "
                       "(SELECT count(*) FROM public.pilot_records WHERE workspace_id=w.id AND form_code='imports.batch')=2 "
                       "AND (SELECT count(*) FROM public.pilot_records WHERE workspace_id=w.id AND form_code='accounting.journal_entry' AND status='approved')=1 "
                       "AND (SELECT count(*) FROM public.pilot_records WHERE workspace_id=w.id AND form_code='accounting.journal_line')=2")
            elif profile == 'v51-sage-projection':
                sql = ("SELECT count(*) FROM ledger_projection.snapshot s "
                       "JOIN ledger_projection.seal z USING(workspace_id,company_id,revision) "
                       "JOIN pilot_bridge.projection_manifest m ON (m.workspace_id,m.company_id,m.source_revision,m.source_state_sha256)="
                       "(s.workspace_id,s.company_id,s.revision,s.source_sha256) "
                       "JOIN pilot_bridge.account_code_policy p ON (p.workspace_id,p.company_id,p.projected_revision)="
                       "(m.workspace_id,m.company_id,m.source_revision) "
                       "JOIN pilot_bridge.source_map sm ON sm.workspace_id=p.workspace_id AND sm.source_id=p.source_id "
                       "AND sm.source_revision=p.projected_revision AND sm.target_id=p.id "
                       "AND sm.target_table='pilot_bridge.account_code_policy' "
                       "WHERE p.general_length=10 AND p.party_length=10 AND p.source_revision<s.revision "
                       "AND EXISTS (SELECT 1 FROM imports.batch b WHERE b.company_id=p.company_id "
                       "AND b.target_code='integration.sage_package.rc281' "
                       "AND b.mapping->'auxiliary_mapping'->>'policy_digest'=p.receipt_digest) "
                       "AND s.entry_count=1 AND s.line_count=2 AND s.total_debit=1234.56 AND s.total_credit=1234.56 "
                       "AND (SELECT count(*) FROM imports.batch WHERE company_id=s.company_id)=2 "
                       "AND NOT EXISTS (SELECT 1 FROM accounting.journal_entry WHERE company_id=s.company_id)")
            elif profile == 'security-admin':
                sql = 'SELECT count(*) FROM public.pilot_admin_events'
            else:
                sql = 'SELECT count(*) FROM public.pilot_workspaces'
            if task(report, profile + ':physical-readback', psql + ['-c', sql], env, 20,
                    lambda v: v.strip().isdigit() and int(v.strip()) > 0):
                report['profiles_passed'].append(profile)



# The native mode is deliberately explicit, Linux non-root only, on a fresh
# cluster owned by this process. No system cluster or external DSN is used.
NATIVE_BIN=Path('/usr/lib/postgresql/16/bin')


def native_bin(major):
    if major==16:return NATIVE_BIN
    if major==18:return Path('/usr/lib/postgresql/18/bin')
    raise ValueError('Unsupported native PostgreSQL major')


def native_prerequisites(major=16):
    bin_dir=native_bin(major)
    programs={x:bool(shutil.which(x)) for x in ('bash','node')}
    programs.update({x:(bin_dir/x).is_file() and os.access(bin_dir/x,os.X_OK)
                     for x in ('initdb','pg_ctl','postgres','psql')})
    modules={x:importlib.util.find_spec(x) is not None for x in ('psycopg','sqlalchemy','fastapi','httpx','openpyxl')}
    return {'programs':programs,'modules':modules,
            'native_nonroot_linux':sys.platform.startswith('linux') and hasattr(os,'geteuid') and os.geteuid()!=0}

def native_ready(checks):
    return checks['native_nonroot_linux'] and all(checks['programs'].values()) and all(checks['modules'].values())

def cleanup_native(report,root,base):
    start=time.monotonic();entry={'step':'stop-and-remove-own-native-cluster','status':'failed','returncode':1}
    ctl=str(native_bin(runner_major(report['runner']))/'pg_ctl');data=root/'data'
    try:
        # pg_ctl status 3 means no server running for this data directory.
        # If identity/status is uncertain, retain the private directory rather
        # than deleting live database files or touching a system cluster.
        if (data/'PG_VERSION').is_file():
            status=launch([ctl,'-D',str(data),'status'],base,15)
            if status.returncode==0:
                stop=launch([ctl,'-D',str(data),'-m','fast','-w','-t','60','stop'],base,75)
                if stop.returncode!=0:raise ValueError('Native cluster stop failed')
                status=launch([ctl,'-D',str(data),'status'],base,15)
            if status.returncode!=3:raise ValueError('Native cluster status uncertain')
        elif (data/'postmaster.pid').exists():
            raise ValueError('Native cluster identity uncertain')
        shutil.rmtree(root)
        if root.exists():raise ValueError('Native cluster directory retained')
        entry.update(status='passed',returncode=0,unexpected_skip=False)
    except (OSError,ValueError,subprocess.TimeoutExpired):
        pass
    entry['seconds']=round(time.monotonic()-start,2);report['steps'].append(entry)
    print(entry['status'].upper(),entry['step'],flush=True)
    return entry['status']=='passed'

def execute_native(report,profiles,timeout):
    base=clean_environment(os.environ)
    major=runner_major(report['runner']);bin_dir=native_bin(major)
    base['PATH']=str(bin_dir)+os.pathsep+base.get('PATH','/usr/bin:/bin')
    port=free_loopback_port();password=secrets.token_hex(24)
    report['loopback_port']=port
    ctl=str(bin_dir/'pg_ctl');initdb=str(bin_dir/'initdb')
    if not task(report,'native-postgres-version',[ctl,'--version'],base,15,
                lambda s:bool(re.search(r'\b'+str(major)+r'(?:\.\d+)+(?:\s|$)',s))):
        return
    root=Path(tempfile.mkdtemp(prefix='diavifin-pg'+str(major)+'-'))
    data=root/'data';socket_dir=root/'socket';pw=root/'password'
    report['postgresql_attempted']=True
    try:
        socket_dir.mkdir(mode=0o700)
        fd=os.open(pw,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        with os.fdopen(fd,'w') as f:f.write(password+'\n')
        try:
            if not task(report,'init-isolated-postgres',
                        [initdb,'-D',str(data),'--username='+USER,'--pwfile='+str(pw),
                         '--auth-host=scram-sha-256','--auth-local=scram-sha-256',
                         '--encoding=UTF8','--locale=C.UTF-8'],base,120):
                return
        finally:pw.unlink(missing_ok=True)
        options='-h 127.0.0.1 -p '+str(port)+' -k '+shlex.quote(str(socket_dir))
        if not task(report,'start-isolated-postgres',
                    [ctl,'-D',str(data),'-l',str(root/'server.log'),'-o',options,
                     '-w','-t','90','start'],base,110):
            return
        admin=env_for(base,'admin',port,password,root);admin['PGDATABASE']='postgres'
        if not task(report,'create-isolated-admin-db',
                    ['psql','-X','-q','-v','ON_ERROR_STOP=1','-At','-c','CREATE DATABASE '+ADMIN_DB],admin,30):
            return
        with tempfile.TemporaryDirectory(prefix='diavifin-rc301-') as td:
            execute_profiles(report,profiles,timeout,base,port,password,td)
    finally:
        report['cleanup_passed']=cleanup_native(report,root,base)


def run(profiles, do_execute=False, timeout=600, *, runner='docker'):
    major=runner_major(runner)
    if not profiles or len(set(profiles)) != len(profiles) or not set(profiles) <= set(PROFILES):
        raise ValueError('Unknown or repeated profile')
    if do_execute and not __debug__:
        raise RuntimeError('Run without Python optimization: test assertions are required')
    report = {'version': VERSION, 'build': RELEASE, 'scope': 'synthetic_disposable_postgresql',
              'created_utc': datetime.now(timezone.utc).isoformat(), 'profiles_requested': list(profiles),
              'profiles_passed': [], 'steps': [], 'runner':runner, 'postgresql_major':major,
              'prerequisites': prerequisites() if runner=='docker' else native_prerequisites(major),
              'postgresql_attempted': False, 'postgresql_connected': False, 'cleanup_passed': None,
              'production_authorized': False, 'production_cutover': False}
    if not do_execute:
        report['status'] = 'plan_only'
    elif not (readiness(report['prerequisites']) if runner=='docker' else native_ready(report['prerequisites'])):
        report['status'] = 'blocked_missing_prerequisites'
    else:
        (execute if runner=='docker' else execute_native)(report, profiles, timeout)
        report['status'] = 'passed' if report['profiles_passed'] == list(profiles) and report['cleanup_passed'] is True and steps_complete(report,profiles) else 'incomplete_or_failed'
    report['all_profiles_passed'] = report['status'] == 'passed' and list(profiles) == list(PROFILES)
    return report


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--execute', action='store_true', help='Create and remove an isolated synthetic local cluster')
    p.add_argument('--runner',choices=('docker','native','native18'),default='docker')
    p.add_argument('--profile', action='append', choices=tuple(PROFILES), help='Repeat for a subset; default all')
    p.add_argument('--timeout', type=int, default=600, help='Per test/script, seconds (60..1800)')
    p.add_argument('--report', type=Path, help='New JSON file only; never overwrite')
    a = p.parse_args()
    profiles = a.profile or list(PROFILES)
    if len(set(profiles)) != len(profiles) or not 60 <= a.timeout <= 1800:
        p.error('Unique profiles and a timeout of 60..1800 seconds required')
    if a.report and a.report.exists():
        p.error('Report already exists')
    report = run(profiles, a.execute, a.timeout,runner=a.runner)
    text = json.dumps(report, indent=2, ensure_ascii=False)
    if a.report:
        with a.report.open('x', encoding='utf-8') as f:
            f.write(text + '\n')
    print(text)
    return 0 if report['status'] in {'passed', 'plan_only'} else 1


if __name__ == '__main__':
    raise SystemExit(main())
