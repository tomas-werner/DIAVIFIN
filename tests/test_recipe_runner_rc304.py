"""RC30.4: verify local recipe env, statuses, skip reporting and timeout handling."""
import os,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from run_recipe import run_one,JS,PY,UI,PRIVATE_PY,PRIVATE_UI
assert len(set(JS+PY+UI+PRIVATE_PY+PRIVATE_UI))==len(JS+PY+UI+PRIVATE_PY+PRIVATE_UI)
old={k:os.environ.get(k) for k in ('DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST','PGDATABASE','DIAVIFIN_TEST_DATABASE_URL')}
try:
 os.environ.update(DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST='1',PGDATABASE='synthetic_unused',DIAVIFIN_TEST_DATABASE_URL='synthetic_unused')
 code="import os; assert 'PGDATABASE' not in os.environ; assert 'DIAVIFIN_TEST_DATABASE_URL' not in os.environ; assert 'DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST' not in os.environ; assert os.environ['DIAVIFIN_DATABASE_URL'].startswith('sqlite:///'); print('SKIP optional runtime proof')"
 r,_=run_one(([sys.executable,'-c',code],'environment'),5);assert r['status']=='passed' and len(r['explicit_skips'])==1
 r,_=run_one(([sys.executable,'-c','raise SystemExit(2)'],'nonzero'),5);assert r['status']=='failed'
 r,_=run_one(([sys.executable,'-c','import time;time.sleep(10)'],'timeout'),1);assert r['status']=='timeout'
 r,_=run_one((['__diavifin_missing_command_rc304__'],'missing'),5);assert r['status']=='unavailable'
finally:
 for k,v in old.items():
  if v is None:os.environ.pop(k,None)
  else:os.environ[k]=v
print('PASS RC30.4 recipe isolation, skip visibility, nonzero exit, timeout and missing dependency')
