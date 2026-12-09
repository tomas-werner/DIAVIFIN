"""Contract tests: strict physical evidence gate; never touches a real database."""
import copy,csv,io,os,sys,json
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tools import v5_rc064_recipe as r
from tools.v5_rc02_audit import inventory
from tools.v5_preflight import structural_sql
from tools.v5_rc02_audit import sql_header


def main():
    checks=[]
    def ck(n,x):assert x,n;checks.append(n)
    def reject(n,f):
        try:f()
        except ValueError:checks.append(n)
        else:raise AssertionError(n)
    ref=inventory()['reference']
    ck('162 tables / 778 FK reference',ref['tables']==162 and ref['foreign_keys']==778 and ref['columns']==2507)
    ck('frozen SQL matches reference', (r.ROOT/r.STRUCTURE_PATH).read_text()==sql_header(structural_sql(inventory())))
    rows=[['INFO','count',k,str(ref[k]),str(ref[k])] for k in ('tables','columns','foreign_keys','unique_key_shapes','views')]
    rows+= [['INFO','summary','blocking_differences','0','0'],['INFO','summary','review_differences','review each','0'],['INFO','summary','production_authorized','false','false'],['INFO','environment','database','authorized recipe','diavifin_test_normalized_cloud4'],['INFO','environment','server_version','PostgreSQL 15+','16.7']]
    def serial(a):
        s=io.StringIO();w=csv.writer(s);w.writerow(['severity','check_name','object_name','expected','actual']);w.writerows(a);return s.getvalue()
    ck('valid synthetic structural evidence parsed',r.validate_structure(serial(rows),ref)['counts']['foreign_keys']==778)
    reject('missing count',lambda:r.validate_structure(serial(rows[1:]),ref))
    reject('duplicate count',lambda:r.validate_structure(serial(rows+[rows[0]]),ref))
    reject('blocking issue',lambda:r.validate_structure(serial(rows+[['BLOCK','fk_missing','x','present','absent']]),ref))
    reject('review issue',lambda:r.validate_structure(serial(rows+[['REVIEW','extra_table','x','absent','present']]),ref))
    for index,value in ((0,'161'),(2,'777'),(5,'1'),(6,'1'),(7,'true'),(8,'production'),(9,'15.9')):
        bad=copy.deepcopy(rows);bad[index][4]=value;reject('refuse mismatching report '+str(index),lambda:r.validate_structure(serial(bad),ref))
    reject('invalid header',lambda:r.validate_structure('garbage\n',ref))
    with patch.dict(os.environ,{},clear=True):reject('structure target not approved',lambda:r.structure_check())
    with patch.dict(r.runner.PROFILES,r.additional_profiles()):
        env=r.runner.env_for({},'rc064-structure',54321,'a'*48,'/tmp/fake');ck('Cloud4 structural target exact',env['PGDATABASE']=='diavifin_test_normalized_cloud4')
        env=r.runner.env_for({},'rc064-transaction',54321,'a'*48,'/tmp/fake');ck('transaction target separate',env['PGDATABASE']=='diavifin_test_rc301_rc064_transaction')
        ck('new profiles include physical steps',all(r.runner.expected_steps([p])[-2].endswith(':physical-readback') for p in r.PROFILES))
    x=r.coordinate();ck('default plan only',x['status']=='plan_only' and not x['physical_profiles_passed'] and not x['production_authorized'])
    ck('all four isolated profiles listed',tuple(x['profiles'])==r.PROFILES)
    ck('historical profiles unchanged after coordinator',not set(r.additional_profiles()) & set(r.runner.PROFILES))
    with patch.object(r.runner,'prerequisites',return_value={'programs':{'docker':False},'modules':{'psycopg':False},'local_docker_socket':False}):
        x=r.coordinate(True);ck('missing physical dependencies blocked',x['status']=='blocked_or_incomplete' and not x['physical_profiles_passed'])
    with patch.object(r.runner,'run',side_effect=lambda p,*args:{'status':'passed','postgresql_connected':True,'cleanup_passed':True,'profiles_passed':p,'steps':[]}):
        x=r.coordinate(True);ck('fabricated green report without steps refused',not x['physical_profiles_passed'] and x['status']=='blocked_or_incomplete')
    print('RC064_RECIPE_CHECKS='+json.dumps(checks,ensure_ascii=False))
    print('PASS RC06.4 strict recipe contract, no physical execution')

if __name__=='__main__':main()
