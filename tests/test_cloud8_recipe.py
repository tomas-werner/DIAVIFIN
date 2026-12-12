"""Local regression of release acceptance and sharded reports; no real PG."""
from copy import deepcopy
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend import cloud_config
from backend.release import RELEASE, RECIPE_VERSION
from tools import cloud8_recipe as shard, reception_v3 as reception
from tools.recipe_postgres_rc301 import PROFILES, clean_environment, expected_steps
from run_recipe import PY, UI, JS, run_one

COMMIT = 'a' * 40


def fake(index):
    profiles = shard.shards()[index]
    return dict(version=RECIPE_VERSION, build=RELEASE, source_commit=COMMIT,
                shard_index=index, shard_count=shard.SHARD_COUNT,
                scope='synthetic_disposable_postgresql', profiles_requested=profiles,
                profiles_passed=profiles, postgresql_attempted=True, postgresql_connected=True,
                cleanup_passed=True, status='passed', production_authorized=False,
                production_cutover=False, steps=[dict(step=s, status='passed', returncode=0)
                                                for s in expected_steps(profiles)])


def main():
    groups = shard.shards()
    assert len(groups) == 7 and all(groups)
    assert len([p for g in groups for p in g]) == len(PROFILES) == 57
    assert set(p for g in groups for p in g) == set(PROFILES)
    valid = [fake(i) for i in range(7)]
    assert shard.aggregate(valid, COMMIT)['all_profiles_passed']
    native=deepcopy(valid)
    for r in native:
        r['runner']='native'
        r['steps']=[dict(step=s,status='passed',returncode=0) for s in expected_steps(r['profiles_requested'],'native')]
    assert shard.aggregate(native,COMMIT)['all_profiles_passed']
    pg18=deepcopy(native)
    for r in pg18:r.update(runner='native18',postgresql_major=18,server_version_num=180007)
    assert shard.aggregate(pg18,COMMIT,major=18)['all_profiles_passed']
    assert not shard.aggregate(pg18,COMMIT)['all_profiles_passed']
    assert not shard.aggregate(native,COMMIT,major=18)['all_profiles_passed']
    mixed=deepcopy(pg18);mixed[0]=native[0]
    assert not shard.aggregate(mixed,COMMIT,major=18)['all_profiles_passed']
    wrong_major=deepcopy(pg18);wrong_major[0]['server_version_num']=160005
    assert not shard.aggregate(wrong_major,COMMIT,major=18)['all_profiles_passed']
    missing=deepcopy(pg18);del missing[0]['server_version_num']
    assert not shard.aggregate(missing,COMMIT,major=18)['all_profiles_passed']
    wrong=deepcopy(native);wrong[0]['runner']='docker'
    assert not shard.aggregate(wrong,COMMIT)['all_profiles_passed']
    wrong=deepcopy(native);wrong[0]['runner']='unknown'
    assert not shard.aggregate(wrong,COMMIT)['all_profiles_passed']
    assert not shard.aggregate(valid[:-1], COMMIT)['all_profiles_passed']
    assert not shard.aggregate(valid + [valid[0]], COMMIT)['all_profiles_passed']
    assert not shard.aggregate(valid + [None], COMMIT)['all_profiles_passed']
    for key, value in [('build', 'old'), ('source_commit', 'b'*40), ('postgresql_connected', False),
                       ('cleanup_passed', False), ('status', 'plan_only'), ('production_authorized', True),
                       ('profiles_passed', []), ('steps', [])]:
        changed = deepcopy(valid); changed[0][key] = value
        assert not shard.aggregate(changed, COMMIT)['all_profiles_passed'], key
    changed = deepcopy(valid); changed[0]['steps'] = [s for s in changed[0]['steps'] if not s['step'].endswith(':physical-readback')]
    assert not shard.aggregate(changed, COMMIT)['all_profiles_passed']
    with TemporaryDirectory() as td:
        path = Path(td)/'cloud8-shard-0.json'
        shard.write_report(path, valid[0]); assert shard.read_reports(td)==[valid[0]]
        try:shard.write_report(path, valid[0])
        except FileExistsError:pass
        else:raise AssertionError('Report overwrite')
        path.write_text('{broken');assert shard.read_reports(td)==[None]
    assert clean_environment({'CLOUDINARY_URL':'secret','CLOUDINARY_API_SECRET':'secret','NEON_API_KEY':'secret','PATH':'ok'})=={'PATH':'ok'}
    with patch.dict(os.environ,{'DIAVIFIN_RECIPE_NO_DOTENV':'1'},clear=True),patch('dotenv.load_dotenv',side_effect=AssertionError('real dotenv read')):
        assert not cloud_config.load_project_env()
        assert not cloud_config.load_project_env(cloud_config.ROOT/'.env')
    with patch.dict(os.environ,{'CLOUDINARY_URL':'secret','NEON_API_KEY':'secret','DIAVIFIN_CLOUD_MIRROR':'1'}):
        code="import os; assert 'CLOUDINARY_URL' not in os.environ; assert 'NEON_API_KEY' not in os.environ; assert os.environ['DIAVIFIN_CLOUD_MIRROR']=='0'; assert os.environ['DIAVIFIN_RECIPE_NO_DOTENV']=='1'"
        result,_=run_one(([sys.executable,'-c',code],'isolation'),10); assert result['status']=='passed'
    assert len(set(PY+UI+JS))==len(PY+UI+JS)
    for name in ['test_cloud7_architecture.py','test_cloud_backup_rc325a.py','test_access_matrix_rc325a.py','test_cloud8_recipe.py','test_workflow_cloud10.py']:
        assert name in PY
    assert 'smoke_sage_supervision_cloud5.py' in UI
    scripts=['test_cloud8_recipe.py']
    report=dict(version=RECIPE_VERSION,build=RELEASE,scope='isolated_local_recipe',production_authorized=False,manifest_sha256='a'*64,passed=1,total=1,results=[{'script':scripts[0],'status':'passed'}])
    assert reception.local_complete(report,scripts,'a'*64)
    assert not reception.local_complete(report,scripts,'b'*64)
    assert not reception.local_complete({**report,'build':'old'},scripts,'a'*64)
    print('PASS RC11: 57 profile partition, 7 report checks, missing/duplicate/stale evidence refused, secret isolation, current build and manifest gate; fake reports only.')


if __name__=='__main__':main()
