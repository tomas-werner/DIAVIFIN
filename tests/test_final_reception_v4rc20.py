"""Synthetic report shape tests. Never claim actual PostgreSQL execution."""
from copy import deepcopy
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import final_reception as f
from tools import recipe_postgres_rc301 as p
from tools.reception_v3 import DEFERRED_POSTGRES

COMMIT = 'c'*40
MANIFEST = 'a'*64

def wrap(k, r, **extra):
    return dict(kind=k, build=f.RELEASE, version=f.RECIPE_VERSION, source_commit=COMMIT,
                manifest_sha256=MANIFEST, returncode=0, production_authorized=False, result=r, **extra)

def suite(k):
    names = f.expected(k)
    browser = k == 'browser'
    rows = [dict(script=n,status='passed',explicit_skips=[DEFERRED_POSTGRES[n][0]] if n in DEFERRED_POSTGRES else []) for n in names]
    return wrap(k, dict(build=f.RELEASE,version=f.RECIPE_VERSION,manifest_sha256=MANIFEST,
                scope='isolated_browser_recipe' if browser else 'isolated_local_recipe',
                private_mpi_included=False,browser_included=browser,network_browser_included=browser,
                linux_backup_recipe_included=True,postgresql_executed=False,production_authorized=False,
                passed=len(names),total=len(names),results=rows,explicit_skip_count=sum(len(r['explicit_skips']) for r in rows)))

def shard(i):
    names = f.pg.shards()[i]
    return wrap('postgres',dict(build=f.RELEASE,version=f.RECIPE_VERSION,scope='synthetic_disposable_postgresql',
                source_commit=COMMIT,shard_index=i,shard_count=f.pg.SHARD_COUNT,profiles_requested=names,
                profiles_passed=names,postgresql_attempted=True,postgresql_connected=True,cleanup_passed=True,
                status='passed',production_authorized=False,production_cutover=False,
                steps=[dict(step=s,status='passed',returncode=0) for s in p.expected_steps(names)]),shard_index=i)

def check(reports):
    return f.evaluate(reports,MANIFEST,COMMIT)

arch = wrap('architecture',dict(build=f.RELEASE,static_checks_passed=True,errors=[],postgresql_executed=False,production_authorized=False))
reports = [suite('local'),suite('browser'),arch]+[shard(i) for i in range(f.pg.SHARD_COUNT)]
assert len(p.PROFILES)==60
assert p.env_for({},'security-admin',55431,'a'*48,'/tmp')['PGDATABASE']=='diavifin_test_rc19_security'
assert p.env_for({},'db-runtime',55431,'a'*48,'/tmp')['PGDATABASE']=='diavifin_test_rc10_runtime'
result = check(reports)
assert set(result['budget_synthetic_evidence'])=={f'B{i:02d}' for i in range(1,19)}
assert all(not case['mpi_signoff'] for case in result['budget_synthetic_evidence'].values())
assert all(set(names)<=set(f.expected('local')+f.expected('browser')) for names in f.BUDGET_CASES.values())
assert result['budget_synthetic_evidence']['B02']['technical_scripts_passed']
assert {'test_sage_reconciliation_v51.py','smoke_sage_distribution_v4.py',
        'test_sage_incremental_browser_v5.py'} <= set(f.BUDGET_CASES['B02'])
assert not check([reports[0], *reports[2:]])['budget_synthetic_evidence']['B02']['technical_scripts_passed']
assert not check(reports[1:])['budget_synthetic_evidence']['B18']['technical_scripts_passed']
assert all(result['checks'].values()) and result['production_authorized'] is False
assert all(g['status']=='not_validated_by_this_tool' for g in result['external_gates'].values())
assert {'group_budget_history','budget_mpi','runtime','normalized_cutover','hosting','hosted_browser_ci','windows_distribution'} <= set(result['external_gates'])
assert set(result['external_gates']) == set(f.external_requirements())
assert 'historical_register' not in f.external_requirements()
assert 'historical_register' in f.external_requirements(public_recipe=True)
for i in range(len(reports)):
    assert not all(check(reports[:i]+reports[i+1:])['checks'].values())
    assert not all(check(reports+[reports[i]])['checks'].values())
    for key,value in [('manifest_sha256','b'*64),('source_commit','d'*40),('returncode',1),('build','old')]:
        bad=deepcopy(reports);bad[i][key]=value
        assert not all(check(bad)['checks'].values()), (i,key)
for i,key,value in [(0,'linux_backup_recipe_included',False),(1,'network_browser_included',False),(1,'browser_included',False),(2,'errors',['error']),(3,'steps',[])]:
    bad=deepcopy(reports);bad[i]['result'][key]=value
    assert not all(check(bad)['checks'].values()),(i,key)
bad=deepcopy(reports);bad[0]['result']['results'][0]['explicit_skips']=['SKIP unknown'];bad[0]['result']['explicit_skip_count']+=1
assert not check(bad)['checks']['local']
assert not check(reports+[None])['checks']['report_set']
print('PASS: 60 profile coverage, single manifest and commit, complete local/browser/PG evidence, missing/duplicate/stale/failed evidence blocked. Simulated reports only; external gates remain open.')

# Public package proof must not be substituted for the full historical release.
public_reports = deepcopy(reports)
for envelope in public_reports:
    envelope['package_scope'] = 'public_recipe'
for k, envelope in zip(('local', 'browser'), public_reports[:2]):
    r = envelope['result']
    r['scope'] = 'isolated_public_' + k + '_recipe'
    r['historical_register_verified'] = False
    r['excluded_full_release_checks'] = ['test_patrimoine_v5rc01.py']
    for row in r['results']:
        if row['script'] == 'test_patrimoine_v5rc01.py':
            row['script'] = 'test_public_recipe_rc072.py'
    assert [row['script'] for row in r['results']] == f.expected(k, public_recipe=True)
public = f.evaluate(public_reports, MANIFEST, COMMIT, public_recipe=True)
assert all(public['checks'].values()) and public['production_authorized'] is False
assert public['historical_register_verified'] is False and 'historical_register' in public['external_gates']
assert set(public['external_gates']) == set(f.external_requirements(public_recipe=True))
assert all(g['status']=='not_validated_by_this_tool' for g in public['external_gates'].values())
assert public['production_cutover'] is False
assert not all(f.evaluate(public_reports, MANIFEST, COMMIT)['checks'].values())
assert not all(f.evaluate(reports, MANIFEST, COMMIT, public_recipe=True)['checks'].values())
for i in range(len(public_reports)):
    mixed = deepcopy(public_reports); mixed[i].pop('package_scope')
    assert not all(f.evaluate(mixed, MANIFEST, COMMIT, public_recipe=True)['checks'].values())
bad = deepcopy(public_reports); bad[0]['result']['historical_register_verified'] = True
assert not f.evaluate(bad, MANIFEST, COMMIT, public_recipe=True)['checks']['local']
print('PASS: public package evidence isolated from full release; historical register and production gates remain open.')
