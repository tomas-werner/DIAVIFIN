"""Fail-closed acceptance aggregation; simulated reports are not PostgreSQL proof."""
import sys,copy
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tools import reception_v3 as r
from tools.recipe_postgres_rc301 import expected_steps
expected=r.expected_scripts(True,True,True)
assert len(expected)==len(set(expected)) and 'test_vat_timing_rc319.py' in expected and 'smoke_shared_browser.py' in expected
local={'version':r.VERSION,'build':r.RELEASE,'scope':'isolated_local_recipe','production_authorized':False,'passed':len(expected),'total':len(expected),'results':[{'script':x,'status':'passed'} for x in expected]}
assert r.local_complete(local,expected)
for change in ('missing','repeat','timeout','wrongversion','production'):
    q=copy.deepcopy(local)
    if change=='missing':q['results'].pop()
    elif change=='repeat':q['results'][0]=q['results'][1]
    elif change=='timeout':q['results'][0]['status']='timeout'
    elif change=='wrongversion':q['version']='old'
    else:q['production_authorized']=True
    assert not r.local_complete(q,expected),change
pg={'version':r.VERSION,'build':r.RELEASE,'scope':'synthetic_disposable_postgresql','profiles_requested':list(r.PROFILES),'profiles_passed':list(r.PROFILES),'postgresql_attempted':True,'postgresql_connected':True,'cleanup_passed':True,'all_profiles_passed':True,'status':'passed','production_authorized':False}
pg.update(production_cutover=False,steps=[{'step':s,'status':'passed','returncode':0} for s in expected_steps(list(r.PROFILES))])
assert r.postgres_complete(pg)
assert not r.postgres_complete({**pg,'steps':[]})
for key,value in [('profiles_passed',[]),('profiles_requested',[]),('postgresql_attempted',False),('postgresql_connected',False),('cleanup_passed',None),('status','plan_only'),('production_authorized',True)]:assert not r.postgres_complete({**pg,key:value}),key
print('PASS: expected script inventory, incomplete/duplicate/stale/failed evidence rejected, actual PG execution and cleanup required; no production authorization.')
