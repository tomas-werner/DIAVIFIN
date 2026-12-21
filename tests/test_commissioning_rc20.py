"""Synthetic RC20: prechecks, actual read-only inspection and route auth coverage."""
import os,sys,tempfile,hashlib,time,subprocess,json,sqlite3
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from collections import Counter
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from sqlalchemy import update,delete
from backend.server import app
from backend import collaboration as c,mfa
from backend.archive_key import init_key
from backend.encrypted_backup import provision
from backend.commissioning import assess,inspect_sqlite
from backend.deployment import settings
from tools.verify_release import verify_manifest
from tests.test_records import row

H={'X-DIAVIFIN-Request':'workspace'};B='/api/collab';PW='Synthetic-RC20-only!';ROOT=Path(__file__).resolve().parents[1]
routes=[r for r in app.routes if isinstance(r,APIRoute)]
assert all(n==1 for n in Counter((m,r.path) for r in routes for m in r.methods).values())
def dependency_names(d):return {getattr(d.call,'__name__','')} | set().union(*(dependency_names(x) for x in d.dependencies))
protected=[r for r in routes if r.path.startswith(('/api/collab/','/api/ops/')) and r.path not in (B+'/login',B+'/logout')]
assert all(dependency_names(r.dependant)&{'require_user','require_admin'} for r in protected)
import re
anon=TestClient(app)
# GET routes need no request body. A missing session must fail even on valid parameters.
for r in protected:
    if 'GET' in r.methods:
        path=re.sub(r'\{[^}]+\}','synthetic',r.path)
        response=anon.get(path)
        assert response.status_code==401,(path,response.status_code)
print('PASS route audit:',len(routes),'routes,',len(protected),'protected route definitions; anonymous GET rejected')
with tempfile.TemporaryDirectory() as td:
    root=Path(td);db=root/'recipe.sqlite3';missing=root/'absent.sqlite3'
    os.environ.update(DIAVIFIN_DATABASE_URL='sqlite:///'+db.as_posix(),DIAVIFIN_ARCHIVE_KEY_FILE=str(root/'archive.key'),DIAVIFIN_BACKUP_KEY_FILE=str(root/'backup.key'))
    assert not assess(missing)['checks']['sqlite_schema_integrity'] and not missing.exists()
    init_key();provision();a_id=c.create_account('rc20-admin','Synthetic reviewer',PW,True);e_id=c.create_account('rc20-editor','Synthetic editor',PW)
    a=TestClient(app);a.post(B+'/login',headers=H,json={'login':'rc20-admin','password':PW}).raise_for_status()
    wid=a.post(B+'/admin/workspaces',headers=H,json={'label':'Synthetic commissioning'}).json()['id'];adm=B+'/admin/workspaces/'+wid
    a.put(adm+'/members',headers=H,json={'user_id':e_id,'role':'editor'}).raise_for_status()
    s=c.empty_state();s['rows']['core.company']=[row('co',{'code':'SYN','legal_name':'Synthetic'})]
    a.put(B+'/workspaces/'+wid,headers=H,json={'revision':0,'state':s}).raise_for_status()
    start=inspect_sqlite(db);assert start['schema']['tables_checked']==19 and start['coverage']['active_without_mfa']==2 and start['coverage']['missing_read_policies']==2 and start['coverage']['missing_write_policies']==2
    assert start['coverage']['workspaces_without_distinct_review_candidate']==1
    from backend.write_access import catalog
    family=catalog()[0]['core.company']
    for uid,actions in [(a_id,['review','approve']),(e_id,['create','edit','submit'])]:
        a.put(adm+'/members/'+uid+'/read-policy',headers=H,json={'mode':'full','forms':{},'approved_only':True}).raise_for_status()
        a.put(adm+'/members/'+uid+'/write-policy',headers=H,json={'restricted':True,'families':{family:actions}}).raise_for_status()
    # Valid policies but no enrolled MFA are not enough.
    assert not assess(db)['tls_recipe_precheck_passed']
    for login in ('rc20-admin','rc20-editor'):
        secret=os.urandom(20);now=int(time.time());mfa.enroll(login,PW,secret,mfa.code_at(secret,now//30),now)
    settings.tls=True;settings.require_mfa=True;settings.require_read_policy=True;settings.require_write_policy=True
    before=hashlib.sha256(db.read_bytes()).hexdigest();r=assess(db,require_configured=True);after=hashlib.sha256(db.read_bytes()).hexdigest()
    assert before==after and r['checks']['sqlite_schema_integrity'] and r['checks']['all_active_mfa'] and r['checks']['review_candidates']
    assert r['inspection']['coverage']['workspaces_without_distinct_budget_review_candidate']==1
    # Runtime installation is a separate gate; on a fully provisioned test machine expect success.
    assert r['tls_recipe_precheck_passed']==all(r['checks'].values()) and r['production_authorized'] is False
    assert all(x['status']=='external_validation_required' for x in r['external_gates'].values())
    assert a_id not in json.dumps(r) and e_id not in json.dumps(r) and str(db) not in json.dumps(r)
    # Mismatched DB and corrupt/wrong key must fail without modifying anything.
    other=root/'other.sqlite3';other.write_bytes(db.read_bytes());assert not assess(other,require_configured=True)['tls_recipe_precheck_passed']
    bad=root/'wrong.key';init_key(bad);os.environ['DIAVIFIN_ARCHIVE_KEY_FILE']=str(bad)
    assert not assess(db)['checks']['sqlite_schema_integrity'];os.environ['DIAVIFIN_ARCHIVE_KEY_FILE']=str(root/'archive.key')
    with sqlite3.connect(other) as raw:raw.execute('DROP TABLE pilot_read_policies')
    assert not assess(other)['checks']['sqlite_schema_integrity']
    with sqlite3.connect(other) as raw:assert not raw.execute("SELECT 1 FROM sqlite_master WHERE name='pilot_read_policies'").fetchone()
    # Start a configured TLS-profile server with real loopback HTTP and expected
    # proxy headers. Does not exercise a TLS certificate or external network.
    env=os.environ.copy();env.update(DIAVIFIN_DEPLOYMENT_MODE='tls-pilot',DIAVIFIN_SYNTHETIC_PILOT='1',DIAVIFIN_PILOT_ORIGIN='https://diavifin.recette.test',DIAVIFIN_REQUIRE_MFA='1',DIAVIFIN_REQUIRE_WRITE_POLICY='1',DIAVIFIN_REQUIRE_READ_POLICY='1')
    if r['tls_recipe_precheck_passed']:
        import socket,httpx
        with socket.socket() as sock:sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
        env['DIAVIFIN_PORT']=str(port)
        with open(root/'server.log','w+') as log:
            proc=subprocess.Popen([sys.executable,'-m','backend.server'],cwd=ROOT,env=env,stdout=log,stderr=subprocess.STDOUT)
            try:
                with httpx.Client(base_url=f'http://127.0.0.1:{port}',trust_env=False,timeout=2) as http:
                    for _ in range(80):
                        if proc.poll() is not None:raise AssertionError('Configured server exited')
                        try:
                            q=http.get('/api/health',headers={'Host':'diavifin.recette.test','X-Forwarded-Proto':'https'})
                            if q.status_code==200:break
                        except httpx.HTTPError:pass
                        time.sleep(.1)
                    else:raise AssertionError('Configured server unavailable')
                    assert q.json()['scope']=='tls-pilot' and q.json()['version']=='3.0-rc32.0'
                    assert http.get('/api/health',headers={'Host':'diavifin.recette.test'}).status_code==403
                    assert http.get(B+'/me',headers={'Host':'diavifin.recette.test','X-Forwarded-Proto':'https'}).status_code==401
                print('PASS configured TLS profile: real loopback HTTP with simulated trusted proxy headers')
            finally:
                proc.terminate()
                try:proc.wait(timeout=10)
                except subprocess.TimeoutExpired:proc.kill();proc.wait()
    else:print('SKIP configured TLS launch: runtime prerequisites missing')
    with c.engine().begin() as conn:
        conn.execute(delete(c.write_policies).where(c.write_policies.c.user_id==e_id))
    assert not assess(db)['checks']['explicit_writer_policies']
    # Direct standard TLS entrypoint refuses unconfigured or incomplete recipe.
    env=os.environ.copy();env.update(DIAVIFIN_DEPLOYMENT_MODE='tls-pilot',DIAVIFIN_SYNTHETIC_PILOT='1',DIAVIFIN_PILOT_ORIGIN='https://diavifin.recette.test',DIAVIFIN_REQUIRE_MFA='1',DIAVIFIN_REQUIRE_WRITE_POLICY='1',DIAVIFIN_REQUIRE_READ_POLICY='1')
    process=subprocess.run([sys.executable,'-m','backend.server'],cwd=ROOT,env=env,capture_output=True,text=True,timeout=20)
    assert process.returncode!=0 and 'Recette TLS refusee' in process.stderr,(process.returncode,process.stderr)
    # Manifest verifier on a tiny independent source tree.
    f=root/'synthetic.txt';f.write_bytes(b'synthetic');m=root/'SHA256SUMS.txt';line=hashlib.sha256(f.read_bytes()).hexdigest()+'  synthetic.txt\n';m.write_text(line)
    assert verify_manifest(root,{'synthetic.txt'})['verified_files']==1
    for contents in (line+line,line.replace('synthetic.txt','../synthetic.txt'),''):
        m.write_text(contents)
        try:verify_manifest(root,{'synthetic.txt'});raise AssertionError('invalid manifest accepted')
        except ValueError:pass
    m.write_text(line);f.write_bytes(b'tampered')
    try:verify_manifest(root,{'synthetic.txt'});raise AssertionError('corruption accepted')
    except ValueError:pass
    print('PASS RC20 commissioning: exact schema, read-only DB digest, MFA and explicit policies, independent reviewer candidate, wrong keys, source mismatch, missing table, blocked TLS start and manifest checks')
