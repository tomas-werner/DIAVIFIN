"""Read-only preflight for the cumulative, disposable PostgreSQL recovery drill."""
from hashlib import sha256
import re

DATABASE = 'diavifin_test_normalized_cloud4'
CATALOGUE = 'integrations/neutral/rc22_catalogue/02_INSTALLATION_CATALOGUE_RECETTE.sql'
CLOUD4 = frozenset('cloud4.' + name for name in (
    'bank_match_decision', 'bank_match_request', 'closing_decision',
    'closing_request', 'login_scope', 'match_decision', 'match_request',
    'opening_decision', 'opening_lineage', 'opening_request', 'period_closure',
    'result_decision', 'result_request', 'reversal_link', 'submission'))
ROLES = frozenset(('diavifin_cloud4_operator', 'diavifin_ledger_projection_reader',
                   'diavifin_sage_reader') + tuple('diavifin_v5_' + name for name in (
    'acctreview_operator', 'acctsetup_operator', 'bank_operator', 'close_operator',
    'comref_operator', 'etic_reader', 'funding_reader', 'ledger_reader',
    'matching_operator', 'number_operator', 'opening_operator', 'pref_operator',
    'rc054_reader', 'ref_operator', 'result_operator', 'reversal_operator',
    'statement_reader')))


def require(condition, message):
    if not condition:
        raise ValueError(message)


def validate(commit, payload, manifest, catalogue):
    require(isinstance(commit, str) and re.fullmatch(r'[0-9a-f]{40}', commit), 'Exact commit required')
    require(manifest.get('commit') == commit and manifest.get('source_count') == 33
            and manifest.get('historical_sections_reproduced') == 33
            and manifest.get('required_database') == DATABASE
            and manifest.get('required_session_opt_in') == 'diavifin.v51_isolated_recipe=1'
            and manifest.get('scope') == 'isolated_synthetic_recipe_only'
            and manifest.get('production_authorized') is False
            and manifest.get('sql_executed') is False
            and manifest.get('physical_postgresql_verified') is False
            and manifest.get('sql_bytes') == len(payload)
            and manifest.get('sql_sha256') == sha256(payload).hexdigest(), 'Cumulative manifest mismatch')
    text = payload.decode('utf-8')
    require(text.startswith('-- DIAVIFIN V5.1 - CUMULATIVE SYNTHETIC RECIPE ONLY, NEVER PRODUCTION.\n'
                            '-- Exact Git commit: ' + commit + '\n'), 'SQL commit mismatch')
    tables = re.findall(r'(?im)^CREATE TABLE (?:IF NOT EXISTS )?([a-z0-9_]+\.[a-z0-9_]+)\s*\(', text)
    require(len(tables) == len(set(tables)) == 162 and {t for t in tables if t.startswith('cloud4.')} == CLOUD4,
            'Unexpected table contract')
    roles = re.findall(r'(?im)^\s*CREATE ROLE ([a-z0-9_]+) NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;', text)
    require(len(roles) == len(set(roles)) == 20 and set(roles) == ROLES, 'Unexpected role contract')
    require(catalogue.startswith(b'-- DIAVIFIN RC22 - metadata only.') and len(catalogue) < 1_000_000,
            'Unexpected catalogue payload')
    return {'commit': commit, 'sql_sha256': sha256(payload).hexdigest(),
            'catalogue_sha256': sha256(catalogue).hexdigest(), 'tables': tuple(sorted(tables)),
            'roles': tuple(sorted(roles)), 'production_authorized': False}


def checked_plan(commit, payload, manifest, catalogue):
    """Exercise the acceptance path and seven fail-closed synthetic mutations."""
    plan = validate(commit, payload, manifest, catalogue)
    different_commit = ('b' if commit[0] != 'b' else 'a') + commit[1:]
    cases = [(different_commit, payload, manifest, catalogue),
             (commit, payload+b'\n', manifest, catalogue),
             (commit, payload, {**manifest, 'required_database': 'production'}, catalogue),
             (commit, payload, {**manifest, 'production_authorized': True}, catalogue),
             (commit, payload, manifest, b'bad')]
    for old, new in ((b'CREATE TABLE cloud4.login_scope (', b'CREATE TABLE cloud4.other_scope ('),
                     (b'CREATE ROLE diavifin_cloud4_operator NOLOGIN', b'CREATE ROLE diavifin_cloud4_operator LOGIN')):
        changed = payload.replace(old, new, 1)
        require(changed != payload, 'Missing negative fixture anchor')
        cases.append((commit, changed, {**manifest, 'sql_bytes': len(changed),
                                       'sql_sha256': sha256(changed).hexdigest()}, catalogue))
    for case in cases:
        try:
            validate(*case)
        except ValueError:
            continue
        raise AssertionError('Unsafe cumulative recovery plan accepted')
    return {**plan, 'preflight_checks': 1+len(cases)}


def build(root, commit):
    from tools.sql_cumulative_v51 import generate
    from tools.sql_kit_inventory_v51 import git
    require(isinstance(commit, str) and re.fullmatch(r'[0-9a-f]{40}', commit), 'Exact commit required')
    require(git(root, 'rev-parse', 'HEAD').decode().strip() == commit, 'Checkout mismatch')
    payload, manifest = generate(root, commit)
    catalogue = git(root, 'show', commit + ':' + CATALOGUE)
    return payload, catalogue, checked_plan(commit, payload, manifest, catalogue)
