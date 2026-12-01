"""One-command isolated acceptance of a packaged DIAVIFIN release; never deploys.
Run from an extracted, manifest-verified ZIP with Python -m tools.reception_v3.
Default is a verified plan. --execute runs local tests and the synthetic PG runner.
Explicit --private-mpi opts into copying/testing the confidential fixture. No live DB.
"""
from pathlib import Path
from datetime import datetime, timezone
import argparse, json, shutil, subprocess, sys, tempfile, os
from tools.package_release import ROOT, safe_files, private_files
from tools.verify_release import verify_manifest
from tools.recipe_postgres_rc301 import VERSION, PROFILES, clean_environment, steps_complete
from backend.release import RELEASE
from run_recipe import PY, JS, UI, PRIVATE_PY, PRIVATE_UI


def expected_scripts(private=False,browser=True,network=False):
    return JS+PY+(PRIVATE_PY if private else [])+(UI if browser else [])+(PRIVATE_UI if browser and private else [])+(['smoke_shared_browser.py'] if network else [])


def local_complete(report, expected, manifest_sha256=None):
    rows=report.get('results',[])
    if not isinstance(rows,list) or any(not isinstance(x,dict) for x in rows):return False
    names=[r.get('script') for r in rows]
    return (report.get('version')==VERSION and report.get('build')==RELEASE
            and (manifest_sha256 is None or report.get('manifest_sha256')==manifest_sha256)
            and report.get('scope')=='isolated_local_recipe' and report.get('production_authorized') is False
            and len(names)==len(expected) and set(names)==set(expected) and len(names)==len(set(names))
            and report.get('passed')==report.get('total')==len(expected) and all(r.get('status')=='passed' for r in rows))


def postgres_complete(report):
    return (report.get('version')==VERSION and report.get('build')==RELEASE and report.get('scope')=='synthetic_disposable_postgresql'
            and report.get('profiles_requested')==list(PROFILES) and report.get('profiles_passed')==list(PROFILES)
            and report.get('postgresql_attempted') is True and report.get('postgresql_connected') is True and report.get('cleanup_passed') is True
            and report.get('all_profiles_passed') is True and report.get('status')=='passed' and report.get('production_authorized') is False
            and report.get('production_cutover') is False and steps_complete(report,list(PROFILES)))


def launch(cmd,root,env,report_path):
    try:
        proc=subprocess.run(cmd,cwd=root,env=env,check=False)
        result=json.loads(report_path.read_text(encoding='utf-8')) if report_path.is_file() else {}
        return {'returncode':proc.returncode,'report':result}
    except (OSError,ValueError,TypeError) as exc:
        return {'returncode':None,'error_type':type(exc).__name__,'report':{}}


def run(execute=False,private=False,browser=True,network=False,timeout=120):
    if not __debug__:raise RuntimeError('Assertions must be enabled')
    if network and not browser:raise ValueError('Network browser requires browser suite')
    # Reject a private archive without explicit consent; verify exact allowlist first.
    if (ROOT/'private').exists() and not private:raise ValueError('Private fixture present; use --private-mpi explicitly or public archive')
    assets=safe_files()+(private_files() if private else [])
    integrity=verify_manifest(ROOT,{p.as_posix() for p in assets})
    expected=expected_scripts(private,browser,network)
    out={'version':VERSION,'build':RELEASE,'scope':'isolated_acceptance_not_production','created_utc':datetime.now(timezone.utc).isoformat(),'integrity':integrity,'expected_local_scripts':expected,'expected_postgres_profiles':list(PROFILES),'private_mpi':private,'browser_requested':browser,'network_browser_requested':network,'status':'plan_only','production_authorized':False,'production_cutover':False,'external_acceptance_required':['complete_normalized_cutover','accounting_and_tax_validation','sage_and_avialux_native','security_audit','powerbi_desktop_validation','target_infrastructure_and_recovery','business_acceptance_and_written_authorization']}
    if not execute:return out
    # Tests write screenshot files; use a private temp copy, not the verified source.
    # Copy only the allowlisted assets and manifest, never databases, environment files or keys.
    with tempfile.TemporaryDirectory(prefix='diavifin-v3-acceptance-') as td:
        stage=Path(td)/'source';stage.mkdir(mode=0o700)
        for p in assets:
            dest=stage/p;dest.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(ROOT/p,dest)
        shutil.copyfile(ROOT/'SHA256SUMS.txt',stage/'SHA256SUMS.txt')
        verify_manifest(stage,{p.as_posix() for p in assets})
        env=clean_environment(os.environ);env['PYTHONDONTWRITEBYTECODE']='1'
        local_path=Path(td)/'local.json';pg_path=Path(td)/'postgres.json';audit_path=Path(td)/'audit.json'
        argv=[sys.executable,'run_recipe.py','--timeout',str(timeout),'--jobs','1' if browser else '2','--report',str(local_path)]
        if private:argv.append('--private-mpi')
        if browser:argv.append('--browser')
        if network:argv.append('--network-browser')
        local=launch(argv,stage,env,local_path)
        audit=launch([sys.executable,'tools/audit_cloud7.py','--output',str(audit_path)]+(['--private-mpi'] if private else []),stage,env,audit_path)
        pg=launch([sys.executable,'tools/recipe_postgres_rc301.py','--execute','--report',str(pg_path)],stage,env,pg_path)
        out.update(local=local,architecture=audit,postgresql=pg)
        checks={'local_complete':local['returncode']==0 and local_complete(local['report'],expected,integrity['manifest_sha256']),'architecture_static_passed':audit['returncode']==0 and audit['report'].get('static_checks_passed') is True and audit['report'].get('build')==RELEASE,'postgresql_complete':pg['returncode']==0 and postgres_complete(pg['report'])}
        out['checks']=checks;out['status']='technical_recipe_passed_external_acceptance_required' if all(checks.values()) else 'blocked_or_incomplete'
        out['explicit_local_skips']=local['report'].get('explicit_skip_count')
    # The original archive should still verify after tests.
    out['source_after_recipe']=verify_manifest(ROOT,{p.as_posix() for p in assets})
    return out


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--execute',action='store_true');p.add_argument('--private-mpi',action='store_true');p.add_argument('--no-browser',action='store_true');p.add_argument('--network-browser',action='store_true');p.add_argument('--timeout',type=int,default=120);p.add_argument('--report',type=Path,required=True);a=p.parse_args()
    if not 10<=a.timeout<=600 or (a.no_browser and a.network_browser):p.error('Invalid timeout or browser options')
    if a.report.exists() or a.report.resolve().is_relative_to(ROOT.resolve()):p.error('Choose a new report file outside the source directory')
    try:r=run(a.execute,a.private_mpi,not a.no_browser,a.network_browser,a.timeout)
    except Exception as exc:r={'version':VERSION,'status':'blocked_integrity_or_precondition','error_type':type(exc).__name__,'production_authorized':False,'production_cutover':False}
    with a.report.open('x',encoding='utf-8') as f:json.dump(r,f,ensure_ascii=False,indent=2);f.write('\n')
    print('Reception:',r['status'],'| production_authorized=false')
    return 0 if r['status'] in {'plan_only','technical_recipe_passed_external_acceptance_required'} else 1
if __name__=='__main__':raise SystemExit(main())
