"""Run synthetic tests independently. No production DB; optional browser suite.
A timeout, nonzero exit, or missing dependency is a failure, not a pass.
"""
from pathlib import Path
import argparse, os, subprocess, sys, time
ROOT=Path(__file__).resolve().parent
JS=['test_financial_engine.js','test_bank_engine.js','test_planning_engine.js']
PY=['test_collaboration.py','test_records.py','test_entry_controls.py','test_bank_transactions.py','test_planning_transactions.py','test_reporting_transactions.py','test_review_transactions.py','test_restore_copy.py','test_document_vault.py','test_login_limits.py','test_financial_server.py','test_document_review.py','smoke_api.py','test_deployment_rc4.py','test_encrypted_backup.py','test_normalized_bridge.py','test_load_rc4.py','test_mfa_rc5.py','test_write_access_rc5.py','test_migration_rc5.py','test_read_access_rc6.py','test_business_integration_rc7.py','test_team_work_rc8.py','test_customization_rc9.py','test_io_rc10.py','test_sage_intake_rc11.py','test_schema_rc12.py','test_projection_rc13.py','test_pilot_transfer_rc14.py','test_statement_builder_rc15.py']
UI=['smoke_browser.py','smoke_missions.py','smoke_studio.py','smoke_studio_shared.py','smoke_shared_browser_inprocess.py','smoke_records_browser.py','smoke_financial.py','smoke_bank.py','smoke_planning.py','smoke_reporting.py','smoke_review.py','smoke_vault.py','smoke_financial_server.py','smoke_operations.py','smoke_permissions.py','smoke_read_access_rc6.py','smoke_business_integration_rc7.py','smoke_team_work_rc8.py','smoke_customization_rc9.py','smoke_sage_intake_rc11.py','smoke_statement_builder_rc15.py']
def main():
 p=argparse.ArgumentParser();p.add_argument('--browser',action='store_true');p.add_argument('--timeout',type=int,default=120);a=p.parse_args();env=os.environ.copy();env.pop('DIAVIFIN_DATABASE_URL',None);env.pop('DIAVIFIN_TEST_DATABASE_URL',None);env.pop('DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST',None);env.pop('DIAVIFIN_ARCHIVE_KEY_FILE',None)
 for k in ('DIAVIFIN_DEPLOYMENT_MODE','DIAVIFIN_PILOT_ORIGIN','DIAVIFIN_SYNTHETIC_PILOT','DIAVIFIN_BACKUP_KEY_FILE','DIAVIFIN_REQUIRE_MFA','DIAVIFIN_REQUIRE_WRITE_POLICY','DIAVIFIN_REQUIRE_READ_POLICY','DIAVIFIN_ENABLE_NORMALIZED_RECIPE','DIAVIFIN_NORMALIZED_READER_CONFIG','DIAVIFIN_MIGRATION_TARGET_URL'):env.pop(k,None)
 tests=[(['node','tests/'+f],f) for f in JS]+[([sys.executable,'tests/'+f],f) for f in PY+(UI if a.browser else [])];failed=[]
 for cmd,f in tests:
  print('\n--- '+f,flush=True);start=time.monotonic()
  try:r=subprocess.run(cmd,cwd=ROOT,env=env,timeout=a.timeout);ok=r.returncode==0
  except (subprocess.TimeoutExpired,OSError) as e:print(str(e),flush=True);ok=False
  print(('PASS' if ok else 'FAIL')+' '+f+' '+str(round(time.monotonic()-start,1))+' s',flush=True)
  if not ok:failed.append(f)
 print(f'\n{len(tests)-len(failed)}/{len(tests)} scripts completed successfully.');print('Failed:',failed)
 return bool(failed)
if __name__=='__main__':raise SystemExit(main())
