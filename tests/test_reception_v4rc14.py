"""RC14 acceptance coverage gates, without claiming external execution."""
import sys
from pathlib import Path
from copy import deepcopy
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tools.reception_v3 import local_coverage, DEFERRED_POSTGRES, VERSION, RELEASE
from tools.recipe_postgres_rc301 import PROFILES, postgres_skip_check
from run_recipe import PY, JS, UI, PRIVATE_PY, PRIVATE_UI, V5_PY, V5_UI, V5_UNITTEST, V5_BROWSER_TESTS, V5_PYTEST, python_command

# Run once from the checkout and again from the unpacked public candidate.
root = Path(__file__).resolve().parents[1]
for component in (
    'backend/modules/accounting/application/balance_csv.py',
    'backend/modules/budgeting/application/monthly_coverage.py',
    'backend/review_exports.py',
    'tools/v51_object_acl.py',
    'README.md',
):
    path = root / component
    assert path.is_file() and not path.is_symlink() and path.stat().st_size, component

guide = (root / 'README.md').read_text(encoding='utf-8')
for section in ('## Contrôles mensuels', '## Rapprochement Sage', '## Clôture du projet'):
    assert section in guide.splitlines(), section

names=list(DEFERRED_POSTGRES)
assert set(names)<=set(PY) and all(profile in PROFILES for _,profile in DEFERRED_POSTGRES.values())
report={'version':VERSION,'build':RELEASE,'scope':'isolated_local_recipe','production_authorized':False,'manifest_sha256':'a'*64,'passed':len(names),'total':len(names),'explicit_skip_count':len(names),'results':[{'script':n,'status':'passed','explicit_skips':[DEFERRED_POSTGRES[n][0]]} for n in names]}
def check(r,pg=()):return local_coverage(r,names,'a'*64,pg)
a=check(report);assert a['local_scope_passed'] and not a['all_steps_covered'] and len(a['deferred_postgres'])==len(names)
assert set(a['uncovered_postgres'])=={profile for _,profile in DEFERRED_POSTGRES.values()}
assert not check(report,set(PROFILES)-{'v4-migration'})['all_steps_covered']
assert check(report,PROFILES)['all_steps_covered']
for key,value in [('explicit_skip_count',0),('build','wrong'),('scope','isolated_partial_recipe'),('manifest_sha256','b'*64)]:
 assert not check({**report,key:value},PROFILES)['local_scope_passed'],key
for bad in (None, 'SKIP missing', ['SKIP configured TLS launch: runtime prerequisites missing'], ['SKIP unrelated']):
 r=deepcopy(report);r['results'][0]['explicit_skips']=bad
 assert not check(r,PROFILES)['all_steps_covered']
# The public recipe replaces the private historical-register test; both
# scripts must remain in the inventory. Linux-only scripts also remain
# known on other platforms even though their execution is platform-gated.
public_alternatives={'test_public_recipe_rc072.py'}
linux_only={'test_backup_job_rc303.py','test_cloud6_deployment.py','test_private_host_v4rc13.py','test_b2_backup_recipe.py','test_prepare_private_recipe_v51.py','test_v51_private_recipe_runner.py','test_v51_host_preflight.py','test_registry_setup_v51.py'}
listed=set(JS+PY+UI+PRIVATE_PY+PRIVATE_UI+['smoke_shared_browser.py'])|public_alternatives|linux_only
actual={p.name for p in (Path(__file__).resolve().parents[1]/'tests').glob('test_*') if p.is_file()}
assert public_alternatives<=actual, 'Missing public recipe test'
assert linux_only<=actual, 'Missing Linux recipe test'
if sys.platform.startswith('linux'):
 assert linux_only<=set(PY), 'Linux recipe must actually execute'
assert 'test_patrimoine_v5rc01.py' in PY, 'Missing full-release historical-register test'
postgres_only={'test_business_relations_postgres_rc262.py','test_cloud6_postgres.py','test_cloud_postgres_rc325a.py','test_integrity_concurrency_rc261.py','test_sage_security_rc25.py','test_market_postgres_rc073.py','test_market_source_postgres_rc073.py','test_market_draft_store_postgres_v5.py','test_normalized_budget_lock_concurrency_v5.py','test_budget_readback_v51.py'}
assert ('python','tests/test_market_source_postgres_rc073.py') in PROFILES['cloud-journal'][1]
# Physical-only budget tests must remain scheduled, not merely exempted from local inventory.
budget_steps=PROFILES['budget-unified'][1]
lock_step=('psql','database/RC_V5_normalized_budget_lock_rehearsal.sql')
race_step=('python','tests/test_normalized_budget_lock_concurrency_v5.py')
assert budget_steps.count(lock_step)==budget_steps.count(race_step)==1
assert budget_steps.index(lock_step)<budget_steps.index(race_step)
assert 'test_normalized_budget_lock_concurrency_v5.py' not in listed
read_step=('python','tests/test_budget_readback_v51.py')
assert budget_steps.count(read_step)==1 and budget_steps.index(race_step)<budget_steps.index(read_step)
assert 'test_budget_readback_v51.py' not in listed
assert 'python tests/test_market_postgres_rc073.py' in (Path(__file__).resolve().parents[1]/'.github/workflows/recipe.yml').read_text(encoding='utf-8')
assert 'python tests/test_market_draft_store_postgres_v5.py' in (Path(__file__).resolve().parents[1]/'.github/workflows/recipe.yml').read_text(encoding='utf-8')
assert set(V5_PYTEST)=={'test_budget_dossier_contract.py','test_budget_import_http_excel.py'}
assert set(V5_PYTEST)<=set(PY) and set(V5_PYTEST)<=actual and not(set(V5_PYTEST)&set(V5_UNITTEST))
for f in V5_PYTEST:assert python_command(f)[1:]==['-m','pytest','-q','-p','no:cacheprovider','tests/'+f]
assert set(V5_UNITTEST)<=set(PY)
for f in V5_UNITTEST:assert python_command(f)[1:]==['-m','unittest','discover','-s','tests','-p',f]
assert set(V5_BROWSER_TESTS)<=set(UI) and set(V5_BROWSER_TESTS)<=actual
assert actual-listed==postgres_only, ('Unexpected test inventory',sorted(actual-listed-postgres_only),sorted(postgres_only-(actual-listed)))
# Test presence alone is insufficient: every cumulative neutral script must be scheduled.
assert len(PY)==len(set(PY)) and len(UI)==len(set(UI)), 'Duplicate test registration'
assert set(V5_PY)<=set(PY) and set(V5_PY)<=actual
browser_files={p.name for p in (Path(__file__).resolve().parents[1]/'tests').glob('smoke_*.py') if p.is_file()}
assert set(V5_UI)<=set(UI) and set(V5_UI)<=browser_files
# Hosted browser runs in the dedicated Docker/TLS workflow, not the generic
# network browser runner: it requires the ephemeral container and CI fixture.
# Keep it mandatory and verify its actual invocation, rather than silently
# excluding a newly discovered browser script.
hosted_browser={'smoke_hosted_https_v51.py'}
assert hosted_browser<=browser_files and not hosted_browser&set(PY+UI+PRIVATE_UI)
cloud_workflow=(Path(__file__).resolve().parents[1]/'.github/workflows/cloud6-recipe.yml').read_text(encoding='utf-8')
assert cloud_workflow.count('python tests/smoke_hosted_https_v51.py --fixture ')==1
assert 'Verify the hosted web UI through trusted HTTPS' in cloud_workflow
unknown_browser=browser_files-set(PY+UI+PRIVATE_UI+['smoke_shared_browser.py'])-hosted_browser
assert not unknown_browser, ('Unregistered browser tests',sorted(unknown_browser))
assert postgres_skip_check('annual:tests/test_annual_close_rc313.py','SKIP SQLite-only restoration in PostgreSQL profile','')==(1,True)
assert postgres_skip_check('bridge:tests/test_normalized_bridge.py','SKIP PostgreSQL apply: no disposable server configured','')==(1,False)
assert postgres_skip_check('annual:tests/test_annual_close_rc313.py','','  SKIP unknown')==(1,False)
print('PASS RC14: partial reports, stale sources, unexpected skips and missing PostgreSQL coverage cannot satisfy acceptance; test inventory checked.')
