"""RC17 isolated synthetic integration checks, including actual API-generated ZIP."""
import csv
import io
import json
import sys
import tempfile
import zipfile
from hashlib import sha256
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from backend import collaboration as c, integration_readiness as ready, bi_bundle_verify as bv
from backend.cloudinary_storage import MAGIC
from backend.project_config import validate_runtime, ConfigError
from tests.test_operational_bi_v4rc8 import populate, BASE
from tests.test_sage_intake_rc11 import H

PG='postgresql+psycopg://user:private-sentinel@neon.example/diavifin_test_cloud?sslmode=verify-full'
ENV={'DIAVIFIN_DB_MODE':'postgresql','DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST':'1','DIAVIFIN_DATABASE_URL':PG,
     'DIAVIFIN_CLOUD_MIRROR':'1','DIAVIFIN_CLOUD_NAMESPACE':'r'*64,'CLOUDINARY_CLOUD_NAME':'fictional',
     'CLOUDINARY_API_KEY':'private-sentinel','CLOUDINARY_API_SECRET':'private-sentinel'}


def diagnostics():
    calls=[]
    class Mock:
        def __init__(self,cfg):self.ns=cfg[0];calls.append(('init',self.ns));assert len(self.ns)<=64
        def ping(self):calls.append(('ping',self.ns));return True
        def put_verified(self,data):
            calls.append(('upload',self.ns));assert self.ns.endswith('-rc17test') and data.startswith(MAGIC)
            assert b'synthetic connectivity probe' not in data and b'private-sentinel' not in data
            return 'verified'
    def pg(env):calls.append(('pg',None));return {'diagnostic_passed':True,'checks':{'read_only_transaction':True},'coverage':{'workspaces':2}}
    assert ready.assess(ENV,postgres_assessor=pg,mirror_factory=Mock)['postgresql']['status']=='configured_not_tested' and not calls
    r=ready.assess(ENV,network=True,postgres_assessor=pg,mirror_factory=Mock)
    assert r['cloudinary']['ping_verified'] and not r['cloudinary']['synthetic_upload_verified'] and not any(x[0]=='upload' for x in calls)
    r=ready.assess(ENV,network=True,canary=True,postgres_assessor=pg,mirror_factory=Mock)
    assert r['cloudinary']['synthetic_upload_verified'] and r['cloudinary']['remote_object_may_remain'] and not r['production_authorized']
    assert sum(x[0]=='upload' for x in calls)==1 and 'private-sentinel' not in json.dumps(r)
    class Bad(Mock):
        def put_verified(self,data):raise RuntimeError('private-sentinel')
    def badpg(env):raise RuntimeError('private-sentinel')
    r=ready.assess(ENV,network=True,canary=True,postgres_assessor=badpg,mirror_factory=Bad)
    assert r['postgresql']['status']=='failed' and r['cloudinary']['status']=='failed' and r['cloudinary']['remote_object_may_remain'] and not r['cloudinary']['synthetic_upload_verified'] and 'private-sentinel' not in json.dumps(r)
    for fn in (lambda:ready.assess(ENV,canary=True),lambda:validate_runtime({**ENV,'DIAVIFIN_DATABASE_URL':PG.replace('neon.example','neon-pooler.example')})):
        try:fn()
        except (ValueError,ConfigError):pass
        else:raise AssertionError('unsafe configuration accepted')
    print('PASS RC17 offline cloud diagnostics: no calls by default, read-only ping, isolated synthetic encrypted canary, independent errors and direct DSN guard; simulated services only.')


def invalid(data,expected=None):
    try:bv.verify(io.BytesIO(data),expected)
    except Exception:return
    raise AssertionError('Invalid BI archive accepted')


def repack(entries):
    f=io.BytesIO()
    with zipfile.ZipFile(f,'w',zipfile.ZIP_DEFLATED) as z:
        for name,value in entries.items():z.writestr(name,value)
    return f.getvalue()


def bi(td):
    db,ids,cl,wid,url,adm=populate(td);v=cl['viewer']
    q={'selections':[dict(workspace_id=wid,revision=cl['editor'].get(url).json()['revision'],year_id='fy')]}
    r=v.post(BASE+'/report',headers=H,json=q);r.raise_for_status();d=r.json()['digest']
    r=v.post(BASE+'/export',headers=H,json={**q,'expected_digest':d});r.raise_for_status()
    data=r.content;report=bv.verify(io.BytesIO(data),d)
    assert report['tables']==13 and report['rows']>0 and report['expected_digest_checked'] and not report['manifest_authenticated'] and not report['powerbi_execution_verified']
    invalid(data,'0'*64)
    with zipfile.ZipFile(io.BytesIO(data)) as z:entries={x:z.read(x) for x in z.namelist()}
    m=json.loads(entries['manifest.json']);assert len(m['csv_sha256'])==13
    invalid(repack({**entries,'Banque.csv':entries['Banque.csv'].replace(b'000012',b'000013')}))
    invalid(repack({**entries,'../escape.csv':b'unsafe'}))
    # Even recomputed checksums cannot bypass relation checks.
    raw=entries['TVA.csv'].decode('utf-8-sig');rows=list(csv.reader(io.StringIO(raw),delimiter=';'));rows[1][rows[0].index('invoice_key')]='unrelated-invoice'
    stream=io.StringIO(newline='');csv.writer(stream,delimiter=';',lineterminator='\r\n',quoting=csv.QUOTE_ALL).writerows(rows)
    bad=('\ufeff'+stream.getvalue()).encode();m['csv_sha256']['TVA.csv']=sha256(bad).hexdigest()
    invalid(repack({**entries,'TVA.csv':bad,'manifest.json':json.dumps(m).encode()}))
    print('PASS RC17 BI ZIP: 13 CSV files, '+str(report['rows'])+' rows, expected identity, SHA-256, schema, keys and relations; altered cheque, foreign key, wrong digest and unexpected member refused.')
    c._engine.dispose();c._engine=None

if __name__=='__main__':
    diagnostics()
    with tempfile.TemporaryDirectory() as td:bi(td)
