"""Synthetic, offline coverage of explicit configuration, signed mirror contract and retry.
Does not claim to exercise Neon or the real Cloudinary service/SDK.
"""
import io,os,sys,tempfile,types,unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from backend.cloud_config import database_url,load_project_env,ConfigError
from backend.cloudinary_storage import MAGIC,CloudinaryMirror,MirrorError,asset_id,config,envelope,mirror_document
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
    def test_cloud_configuration(self):
        self.assertIsNone(config({}))
        self.assertEqual(config(C),('recipe-test','fictional','test-key','test-secret'))
        with self.assertRaises(MirrorError):config({**C,'CLOUDINARY_API_SECRET':''})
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

if __name__=='__main__':unittest.main()
