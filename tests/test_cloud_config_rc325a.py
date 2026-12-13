"""Synthetic, offline coverage of explicit configuration, signed mirror contract and retry.
Does not claim to exercise Neon or the real Cloudinary service/SDK.
"""
import io,os,sys,tempfile,types,unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from backend.cloud_config import database_url,load_project_env,ConfigError
from backend.cloudinary_storage import MAGIC,CloudinaryMirror,MirrorError,asset_id,config,envelope,mirror_document,PART_BYTES,TEXT_LIMIT,MAX_PAYLOAD,digest
from backend.pg_recipe_url import recipe_url

PG='postgresql://user:encoded%40secret@neon.example/diavifin_test_cloud?sslmode=verify-full&channel_binding=require'
E={'DIAVIFIN_DB_MODE':'postgresql','DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST':'1'}
C={'DIAVIFIN_CLOUD_MIRROR':'1','DIAVIFIN_CLOUD_NAMESPACE':'recipe-test','CLOUDINARY_CLOUD_NAME':'fictional','CLOUDINARY_API_KEY':'test-key','CLOUDINARY_API_SECRET':'test-secret'}

class CloudTests(unittest.TestCase):
    def test_env(self):
        with tempfile.TemporaryDirectory() as td, patch.dict(os.environ,{'TEST_DFV_SECRET':'os-secret'},clear=True):
            p=Path(td)/'.env';p.write_text('TEST_DFV_SECRET=file-secret\nTEST_DFV_LITERAL="${TEST_DFV_SECRET}"\n')
            load_project_env(p)
            self.assertEqual(os.environ['TEST_DFV_SECRET'],'os-secret')
            self.assertEqual(os.environ['TEST_DFV_LITERAL'],'${TEST_DFV_SECRET}')
    def test_database(self):
        self.assertIsNone(database_url({}))
        self.assertEqual(database_url({**E,'DATABASE_URL':PG}),PG.replace('postgresql://','postgresql+psycopg://'))
        self.assertEqual(database_url({'DIAVIFIN_DATABASE_URL':'sqlite:///test.sqlite3'}),'sqlite:///test.sqlite3')
        for env in [E,{'DATABASE_URL':PG},{**E,'DIAVIFIN_DATABASE_URL':PG.replace('verify-full','require')},{**E,'DIAVIFIN_DATABASE_URL':PG.replace('diavifin_test_cloud','neondb')},{**E,'DIAVIFIN_DATABASE_URL':PG.replace('channel_binding=require','channel_binding=disable')},{**E,'DIAVIFIN_DATABASE_URL':'sqlite:///test.sqlite3'},{**E,'DIAVIFIN_DATABASE_URL':PG,'DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST':'0'}]:
            with self.assertRaises(ConfigError):database_url(env)
        with self.assertRaises(ValueError):recipe_url(PG.replace('postgresql://','postgresql+psycopg://')+'&options=-csearch_path=evil')
    def test_remote_existing_pilot_guard(self):
        from backend.schema_guard import verify_existing_remote_pilot
        from types import SimpleNamespace
        from unittest.mock import Mock
        conn=Mock()
        conn.dialect.name='postgresql'
        conn.connection.driver_connection.pgconn.ssl_in_use=False
        url=PG.replace('postgresql://','postgresql+psycopg://')
        metadata=SimpleNamespace(tables={'pilot_'+str(n):None for n in range(19)})
        with patch.dict(os.environ,E,clear=True), patch('backend.postgres_readiness.inspect_runtime') as ready:
            with self.assertRaises(RuntimeError):
                verify_existing_remote_pilot(conn,url,metadata)
            ready.assert_not_called()
            conn.connection.driver_connection.pgconn.ssl_in_use=True
            ready.return_value={'recipe_runtime_ready':False,'server_version_num':180007}
            with self.assertRaises(RuntimeError):
                verify_existing_remote_pilot(conn,url,metadata)
            ready.return_value={'recipe_runtime_ready':True,'server_version_num':180007}
            with patch('backend.schema_guard.inspect') as inspect_db, patch('backend.schema_guard.reject_legacy_group_history'):
                inspect_db.return_value.get_schema_names.return_value=['public','information_schema','core']
                with self.assertRaises(RuntimeError):
                    verify_existing_remote_pilot(conn,url,metadata)
                inspect_db.return_value.get_schema_names.return_value=['public','information_schema']
                inspect_db.return_value.get_table_names.return_value=[]
                with self.assertRaises(RuntimeError):
                    verify_existing_remote_pilot(conn,url,metadata)
                inspect_db.return_value.get_table_names.return_value=list(metadata.tables)
                self.assertTrue(verify_existing_remote_pilot(conn,url,metadata)['remote_tls_verified'])

    def test_cloud_configuration(self):
        self.assertIsNone(config({}))
        self.assertEqual(config(C),('recipe-test','fictional','test-key','test-secret'))
        with self.assertRaises(MirrorError):config({**C,'CLOUDINARY_API_SECRET':''})
        with self.assertRaises(MirrorError):config({**C,'DIAVIFIN_CLOUD_TRANSPORT':'unknown'})
        self.assertEqual(config({**C,'DIAVIFIN_CLOUD_TRANSPORT':'base64-parts-v1'}),
                         (*config(C),'base64-parts-v1'))
        self.assertEqual(config({'DIAVIFIN_CLOUD_MIRROR':'1','DIAVIFIN_CLOUD_NAMESPACE':'recipe-test','CLOUDINARY_URL':'cloudinary://test-key:test-secret@fictional'}),config(C))
    def test_cloud_ping(self):
        sdk=types.ModuleType('cloudinary');sdk.config=lambda **kw:None
        sdk.uploader=types.SimpleNamespace();sdk.utils=types.SimpleNamespace()
        sdk.api=types.SimpleNamespace(ping=lambda **kw:{'status':'ok'})
        with patch.dict(sys.modules,{'cloudinary':sdk}):
            mirror=CloudinaryMirror(config(C));self.assertTrue(mirror.ping())
            sdk.api.ping=lambda **kw:{'status':'error'}
            with self.assertRaises(MirrorError):mirror.ping()
            def failed(**kw):raise RuntimeError('test-secret')
            sdk.api.ping=failed
            with self.assertRaises(MirrorError) as err:mirror.ping()
            self.assertNotIn('test-secret',str(err.exception))
    def test_cloud_mirror_contract(self):
        # Simulate SDK and signed HTTPS delivery; no external calls or credentials.
        data=envelope(b'N'*12,b'C'*48);pid=asset_id('recipe-test',data);calls=[]
        def upload(file,**kw):
            calls.append(kw);self.assertEqual(file.read(),data)
            return {'public_id':pid,'resource_type':'raw','type':'authenticated','bytes':len(data),'version':1}
        def signed(public_id,**kw):
            self.assertEqual(public_id,pid);self.assertTrue(kw['sign_url']);self.assertEqual(kw['type'],'authenticated');return 'https://example.invalid/signed',{}
        sdk=types.ModuleType('cloudinary');sdk.config=lambda **kw:None;sdk.uploader=types.SimpleNamespace(upload=upload);sdk.utils=types.SimpleNamespace(cloudinary_url=signed)
        with patch.dict(sys.modules,{'cloudinary':sdk}),patch('backend.cloudinary_storage.urlopen',return_value=io.BytesIO(data)):
            mirror=CloudinaryMirror(config(C));self.assertEqual(mirror.put_verified(data),'verified')
            self.assertEqual(calls[0]['public_id'],pid);self.assertFalse(calls[0]['overwrite']);self.assertEqual(calls[0]['resource_type'],'raw');self.assertEqual(calls[0]['type'],'authenticated')
        with patch('backend.cloudinary_storage.urlopen',return_value=io.BytesIO(b'corrupt')):
            with self.assertRaises(MirrorError):mirror.put_verified(data)
        with patch.dict(os.environ,{},clear=True):self.assertEqual(mirror_document(b'N'*12,b'C'*48),'disabled')
        with patch.dict(os.environ,C,clear=True),patch('backend.cloudinary_storage.CloudinaryMirror',side_effect=MirrorError('offline')):
            self.assertEqual(mirror_document(b'N'*12,b'C'*48),'pending')

    def test_base64_parts_transport(self):
        # Real AES-GCM synthetic ciphertext; mock only Cloudinary and HTTPS.
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        key=b'K'*32; nonce=b'N'*12; plain=(b'Synthetic only' * (22037583//14+1))[:22037583]
        data=envelope(nonce,AESGCM(key).encrypt(nonce,plain,None))
        self.assertEqual(len(plain),22037583)
        self.assertEqual((len(data)+PART_BYTES-1)//PART_BYTES,4)
        store={}; uploads=[]; reads=[]; failure={'manifest':True}
        def upload(file,**kw):
            pid=kw['public_id']; payload=file.read()
            self.assertTrue(pid.endswith('.txt'))
            self.assertLessEqual(len(payload),10*1024*1024)
            self.assertFalse(kw['overwrite'])
            self.assertEqual((kw['resource_type'],kw['type']),('raw','authenticated'))
            if failure['manifest'] and pid.endswith('/manifest.txt'):
                raise RuntimeError('private-sentinel')
            if pid in store:self.assertEqual(store[pid],payload)
            else:store[pid]=payload
            uploads.append(pid)
            return {'public_id':pid,'resource_type':'raw','type':'authenticated','bytes':len(payload),'version':1}
        def signed(pid,**kw):
            self.assertTrue(kw['sign_url']);self.assertTrue(kw['secure'])
            self.assertEqual(kw['type'],'authenticated')
            return 'https://example.invalid/'+pid,{}
        def read(url,**kw):
            pid=url.removeprefix('https://example.invalid/');reads.append(pid)
            if pid not in store:raise FileNotFoundError('private-sentinel')
            return io.BytesIO(store[pid])
        sdk=types.ModuleType('cloudinary');sdk.config=lambda **kw:None
        sdk.uploader=types.SimpleNamespace(upload=upload)
        sdk.utils=types.SimpleNamespace(cloudinary_url=signed)
        cfg=config({**C,'DIAVIFIN_CLOUD_TRANSPORT':'base64-parts-v1'})
        with patch.dict(sys.modules,{'cloudinary':sdk}),patch('backend.cloudinary_storage.urlopen',side_effect=read):
            mirror=CloudinaryMirror(cfg)
            root='recipe-test/vault/'+digest(data)+'/b64-v1'
            manifest=root+'/manifest.txt';first=root+'/part-0000.txt';second=root+'/part-0001.txt'
            with self.assertRaises(MirrorError) as err:mirror.put_verified(data)
            self.assertNotIn('private-sentinel',str(err.exception))
            self.assertNotIn(manifest,store)
            self.assertEqual(set(store),{root+'/part-%04d.txt'%i for i in range(4)})
            failure['manifest']=False
            self.assertEqual(mirror.put_verified(data),'verified')
            self.assertEqual(uploads[-1],manifest)
            self.assertLessEqual(len(store[first]),TEXT_LIMIT)
            restored=mirror.read_verified(data)
            self.assertEqual(restored,data)
            self.assertEqual(AESGCM(key).decrypt(restored[len(MAGIC):len(MAGIC)+12],restored[len(MAGIC)+12:],None),plain)
            self.assertNotIn(plain[:100],b''.join(store.values()))
            old=store[first];store[first]=old[:-2]+b'!\n'
            with self.assertRaises(MirrorError):mirror.read_verified(data)
            store[first]=old
            missing=store.pop(second)
            with self.assertRaises(MirrorError):mirror.read_verified(data)
            store[second]=missing
            original=store[manifest];store[manifest]=b'{}'
            with self.assertRaises(MirrorError):mirror.read_verified(data)
            store[manifest]=original
            self.assertEqual(mirror.put_verified(data),'verified')
            n=len(uploads)
            for prefix,blob in [('invalid',b'a'),('vault',b''),('vault',b'x'*(MAX_PAYLOAD+1))]:
                with self.assertRaises(MirrorError):mirror.put_blob(prefix,blob)
            self.assertEqual(len(uploads),n)
            # Same transport is used for encrypted backup parts and authenticated
            # backup manifests; their historical logical hashes do not change.
            for kind,blob in [('part',data[:8*1024*1024]),('manifest',b'{"synthetic":true}')]:
                identifier=mirror.put_blob('backup_rc065/'+kind,blob)
                self.assertEqual(identifier,digest(blob))
                self.assertEqual(mirror.read_blob('backup_rc065/'+kind,identifier,len(blob)),blob)
                with self.assertRaises(MirrorError):mirror.read_blob('backup_rc065/'+kind,identifier,len(blob)-1)
        self.assertTrue(reads)

if __name__=='__main__':unittest.main()
