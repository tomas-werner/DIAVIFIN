"""Small reproducible synthetic concurrency benchmark, not production load capacity."""
import os,sys,tempfile,time,copy,concurrent.futures,threading,statistics,math,json
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
from backend.server import app
from backend import collaboration as c
from fastapi.testclient import TestClient
from tests.test_records import row
H={'X-DIAVIFIN-Request':'workspace'};N=8;ROUNDS=3;LINES=200
with tempfile.TemporaryDirectory() as td:
    os.environ['DIAVIFIN_DATABASE_URL']='sqlite:///'+str(Path(td)/'load.sqlite3')
    c.create_account('load-admin','Synthetic reviewer','Synthetic-test-1!',True)
    def login(n,p):
        t=TestClient(app);t.post('/api/collab/login',headers=H,json={'login':n,'password':p}).raise_for_status();return t
    a=login('load-admin','Synthetic-test-1!');wid=a.post('/api/collab/admin/workspaces',headers=H,json={'label':'Synthetic load RC4'}).json()['id'];url='/api/collab/workspaces/'+wid;clients=[]
    for i in range(N):
        name='load-user-'+str(i);pw='Synthetic-test-'+str(i+10)+'!';uid=c.create_account(name,'Editor '+str(i),pw);a.put('/api/collab/admin/workspaces/'+wid+'/members',headers=H,json={'user_id':uid,'role':'editor'}).raise_for_status();clients.append(login(name,pw))
    s=c.empty_state();s['rows']={'core.company':[row('co',dict(code='LOAD',legal_name='Synthetic'))],'core.establishment':[row('e'+str(i),dict(code='E'+str(i),name='Synthetic '+str(i)),'co') for i in range(LINES)]}
    a.put(url,headers=H,json={'revision':0,'state':s}).raise_for_status()
    lat=[];start=time.perf_counter()
    for rd in range(ROUNDS):
        base=a.get(url).json();rows={r['id']:r for r in base['state']['rows']['core.establishment']};bar=threading.Barrier(N)
        def write(i, conflict=False):
            rid='e'+str(0 if conflict else rd*N+i);r=copy.deepcopy(rows[rid]);r['values']['name']='Changed '+str(rd)+'-'+str(i);r['version']+=1
            body={'base_revision':base['revision'],'changes':[{'form_code':'core.establishment','record':r,'expected_revision':base['row_revisions'][rid]}]}
            bar.wait(timeout=10);t0=time.perf_counter();resp=clients[i].patch(url+'/records',headers=H,json=body);return resp.status_code,(time.perf_counter()-t0)*1000
        with concurrent.futures.ThreadPoolExecutor(max_workers=N) as pool:out=list(pool.map(write,range(N)))
        assert all(code==200 for code,_ in out),out;lat.extend(t for _,t in out)
    final=a.get(url).json();assert final['revision']==1+N*ROUNDS;actual={r['id']:r['values']['name'] for r in final['state']['rows']['core.establishment']};assert len(actual)==LINES
    for rd in range(ROUNDS):
        for i in range(N):assert actual['e'+str(rd*N+i)]=='Changed '+str(rd)+'-'+str(i)
    assert final['state']['rows']['core.company'][0]['values']['code']=='LOAD'
    # All clients now race on the same row at exactly the same revision.
    base=final
    bar=threading.Barrier(N)
    rows={r['id']:r for r in final['state']['rows']['core.establishment']}
    with concurrent.futures.ThreadPoolExecutor(max_workers=N) as pool:
        collisions=list(pool.map(lambda i:write(i,True),range(N)))
    assert sorted(status for status,_ in collisions)==[200]+[409]*(N-1),collisions
    assert a.get(url).json()['revision']==final['revision']+1
    data={'conflicts_rejected':N-1,'concurrent_editors':N,'rounds':ROUNDS,'source_records_excluding_company':LINES,'successful_writes':len(lat),'lost_updates':0,'median_ms':round(statistics.median(lat),1),'p95_ms':round(sorted(lat)[math.ceil(.95*len(lat))-1],1),'max_ms':round(max(lat),1),'elapsed_s':round(time.perf_counter()-start,2),'scope':'SQLite; in-process HTTP API; synthetic, no TLS network or actual business load'}
    print('PASS RC4 benchmark '+json.dumps(data,ensure_ascii=False),flush=True)
