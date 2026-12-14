"""RC06.5: real local encrypted pilot recovery; remote and PG service substitutes."""
import hashlib, json, os, sqlite3, sys, tempfile, unittest
from contextlib import closing
from pathlib import Path
from urllib.parse import quote
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from fastapi.testclient import TestClient
from backend import collaboration as c, backup_job
from backend.server import app
from backend.archive_key import init_key
from backend.encrypted_backup import provision, read_key, open_backup
from tools import v5_rc065_remote as remote, v5_rc065_pg as pg, v5_rc065_freeze as freeze, v5_rc065_documents as docs
from tests.test_records import row

H={'X-DIAVIFIN-Request':'workspace'}
class MemoryRemote:
    def __init__(self): self.assets={};self.puts=0;self.new=0
    def put(self,kind,data):
        self.puts+=1;identifier=remote.sha(data);key=(kind,identifier)
        if key not in self.assets:self.new+=1;self.assets[key]=bytes(data)
        return identifier
    def get(self,kind,identifier,limit):return self.assets[kind,identifier]

class BackupTests(unittest.TestCase):
    def test_pilot_remote_recovery_and_freeze(self):
        with tempfile.TemporaryDirectory() as td:
            d=Path(td);repo=d/'repo';scratch=d/'scratch';out=d/'out';journal=d/'journal'
            for p in (repo,scratch,out,journal):p.mkdir(mode=0o700)
            db=d/'source.sqlite3';config={'DIAVIFIN_DATABASE_URL':'sqlite:///'+str(db),'DIAVIFIN_DB_MODE':'sqlite','DIAVIFIN_ARCHIVE_KEY_FILE':str(d/'archive.key'),'DIAVIFIN_BACKUP_KEY_FILE':str(d/'backup.key'),'DIAVIFIN_CLOUD_MIRROR':'0'}
            with patch.dict(os.environ,config,clear=False),patch.object(remote,'PART',64*1024):
                init_key();provision()
                try:
                    c.create_account('backup-rc065','Synthetic','Synthetic-backup1!',True)
                    t=TestClient(app);t.post('/api/collab/login',headers=H,json={'login':'backup-rc065','password':'Synthetic-backup1!'}).raise_for_status()
                    wid=t.post('/api/collab/admin/workspaces',headers=H,json={'label':'Synthetic workspace'}).json()['id'];base='/api/collab/workspaces/'+wid
                    state=c.empty_state();state['rows']={'core.company':[row('co',dict(code='CO',legal_name='Synthetic',currency_code='MAD'))]}
                    t.put(base,headers=H,json={'revision':0,'state':state}).raise_for_status()
                    document=b'%PDF-1.7\nSynthetic RC065 secret document\n%%EOF';r=t.post(base+'/vault',headers={**H,'Content-Type':'application/octet-stream','X-DIAVIFIN-Metadata':quote(json.dumps({'name':'fixture.pdf'}))},content=document);r.raise_for_status();docid=r.json()['id']
                    c.engine().dispose();db.chmod(0o600)
                    before=backup_job.digest(db);r=backup_job.create(db,repo,scratch);archive=repo/r['run_id']/'snapshot.dfb'
                    f=freeze.frozen_check(db,repo,scratch,r['run_id'],24)
                    self.assertEqual(f['status'],'matched_offline_copy');self.assertEqual(f['tables_checked'],18);self.assertFalse(f['production_authorized']);self.assertEqual(backup_job.digest(db),before)
                    self.assertEqual(f['source_sha256'],before)
                    self.assertIsNone(f['migration_preflight'])
                    preflight=freeze.frozen_check(db,repo,scratch,r['run_id'],24,include_migration=True)
                    m=preflight['migration_preflight']
                    self.assertEqual(preflight['status'],'matched_offline_copy')
                    self.assertEqual(m['source_sha256'],before)
                    self.assertEqual(preflight['archive_sha256'],r['sha256'])
                    self.assertEqual(m['workspaces'],1)
                    self.assertTrue(m['all_original_rows_retained'])
                    self.assertTrue(m['special_rows_are_subset_of_base_preserved'])
                    coverage=m['coverage']
                    self.assertEqual((coverage['catalogue_forms'],coverage['catalogue_fields']),(115,1645))
                    self.assertEqual(coverage['totals']['source_rows'],sum(m['base_row_counts'].values()))
                    self.assertFalse(coverage['full_migration_verified'])
                    self.assertEqual(coverage['totals']['special_rows'],m['special_rows'])
                    self.assertEqual(m['normalized_rows_written'],0)
                    self.assertFalse(m['postgresql_executed']);self.assertFalse(m['production_authorized'])
                    self.assertNotIn('Synthetic workspace',json.dumps(m));self.assertNotIn(docid,json.dumps(m))
                    self.assertEqual(backup_job.digest(db),before)
                    from tools import v5_rc063_special as special
                    with patch.object(special,'prepare',return_value={'source_sha256':'0'*64}):
                        with self.assertRaises(ValueError):
                            freeze.frozen_check(db,repo,scratch,r['run_id'],24,include_migration=True)
                    with patch.object(freeze,'compare_migration_plans') as planner:
                        stale=freeze.frozen_check(db,repo,scratch,r['run_id'],1e-12,include_migration=True)
                        self.assertEqual(stale['status'],'blocked');self.assertIsNone(stale['migration_preflight'])
                        planner.assert_not_called()
                    fake=MemoryRemote();a=remote.publish(archive,scratch,fake);self.assertGreater(a['parts'],1);self.assertTrue(a['pilot_restore_verified']);self.assertFalse(a['production_authorized']);self.assertNotIn(document,b''.join(fake.assets.values()))
                    again=remote.publish(archive,scratch,fake);self.assertEqual(again['archive_sha256'],a['archive_sha256']);self.assertEqual(fake.new,a['parts']+2)
                    dest=out/'recovered.dfb';b=remote.recover(a['recovery_id'],dest,scratch,fake);self.assertEqual(b['archive_sha256'],a['archive_sha256']);self.assertEqual(dest.read_bytes(),archive.read_bytes())
                    restored=scratch/'restored.sqlite3';proof=open_backup(dest,restored,scratch=scratch);self.assertEqual(proof['documents_verified'],1);self.assertGreater(proof['revoked_sessions'],0)
                    with closing(sqlite3.connect(restored)) as conn:self.assertEqual(conn.execute('SELECT count(*) FROM pilot_sessions').fetchone()[0],0)
                    restored.unlink()
                    remote.receipt(journal,b);self.assertEqual(len(list(journal.iterdir())),1)
                    with self.assertRaises(ValueError):remote.recover(a['recovery_id'],dest,scratch,fake)
                    raw=fake.assets['manifest',a['recovery_id']];body=json.loads(raw)['body'];part=body['parts'][0]['sha256'];saved=fake.assets['part',part]
                    fake.assets['part',part]=b'X'+saved[1:]
                    with self.assertRaises(ValueError):remote.recover(a['recovery_id'],out/'bad.dfb',scratch,fake)
                    self.assertFalse((out/'bad.dfb').exists());fake.assets['part',part]=saved
                    body['bytes']+=1;forged=remote.canonical({'body':body,'hmac':json.loads(raw)['hmac']});bad=remote.sha(forged);fake.assets['manifest',bad]=forged
                    with self.assertRaises(ValueError):remote.recover(bad,out/'bad.dfb',scratch,fake)
                    del fake.assets['part',part]
                    with self.assertRaises(KeyError):remote.recover(a['recovery_id'],out/'missing.dfb',scratch,fake)
                    fake.assets['part',part]=saved
                    wrong=provision(d/'wrong.key')
                    with patch.dict(os.environ,{'DIAVIFIN_BACKUP_KEY_FILE':str(wrong)}):
                        with self.assertRaises(ValueError):remote.recover(a['recovery_id'],out/'wrong.dfb',scratch,fake)
                    invalid=out/'plaintext.dfb';invalid.write_bytes(document);invalid.chmod(0o600);n=fake.puts
                    with self.assertRaises(ValueError):remote.publish(invalid,scratch,fake)
                    self.assertEqual(fake.puts,n)
                    self.assertEqual(backup_job.digest(db),before)
                    class DocRemote:
                        def __init__(self):self.asset=None;self.uploads=0
                        def read(self,payload):
                            if self.asset is None:raise FileNotFoundError
                            return self.asset
                        def put(self,payload):
                            self.uploads+=1
                            if self.asset is not None and self.asset!=payload:raise ValueError('No overwrite')
                            self.asset=payload;return 'verified'
                    dr=DocRemote();d1=docs.audit(db,scratch,journal,dr);self.assertEqual(d1['counts']['pending'],1);self.assertEqual(dr.uploads,0)
                    d2=docs.audit(db,scratch,journal,dr,True);self.assertEqual(d2['counts']['retried_verified'],1);self.assertEqual(dr.uploads,1);self.assertNotIn(document,dr.asset)
                    d3=docs.audit(db,scratch,journal,dr);self.assertEqual(d3['counts']['verified'],1)
                    dr.asset=b'corrupt';d4=docs.audit(db,scratch,journal,dr,True);self.assertEqual(d4['counts']['pending'],1);self.assertEqual(dr.asset,b'corrupt')
                    self.assertEqual(backup_job.digest(db),before)
                    # Real application mutation (new workspace), not an invented delta.
                    t.post('/api/collab/admin/workspaces',headers=H,json={'label':'After freeze'}).raise_for_status();c.engine().dispose()
                    with patch.object(freeze,'compare_migration_plans') as planner:
                        changed=freeze.frozen_check(db,repo,scratch,r['run_id'],24,include_migration=True)
                        self.assertEqual(changed['status'],'blocked');self.assertTrue(changed['differences']);self.assertTrue(changed['backup_fresh'])
                        self.assertIsNone(changed['migration_preflight']);planner.assert_not_called()
                    self.assertFalse(list(scratch.iterdir()));self.assertFalse((out/'wrong.dfb').exists())
                    print(json.dumps({'pilot_tables':f['tables_checked'],'pilot_source_rows':f['source_rows'],'remote_parts_test_64KiB':a['parts'],'archive_bytes':a['bytes'],'documents_restored':proof['documents_verified'],'sessions_revoked':proof['revoked_sessions'],'changed_tables_detected':len(changed['differences'])}))
                finally:
                    if c._engine is not None:c._engine.dispose();c._engine=None

    def test_pg_encryption_guards_and_native_command_contract(self):
        with tempfile.TemporaryDirectory() as td:
            d=Path(td);repo=d/'repo';scratch=d/'scratch';repo.mkdir(mode=0o700);scratch.mkdir(mode=0o700)
            with patch.dict(os.environ,{'DIAVIFIN_ARCHIVE_KEY_FILE':str(d/'archive.key'),'DIAVIFIN_BACKUP_KEY_FILE':str(d/'backup.key')}):
                init_key();provision();key=read_key();plain=scratch/'native.dump';plain.write_bytes(b'PGDMP'+os.urandom(2*1024*1024));enc=repo/'test.pgdfb';decoded=scratch/'decoded.dump'
                pg.encrypt_dump(plain,enc,key);pg.decrypt_dump(enc,decoded,key);self.assertEqual(plain.read_bytes(),decoded.read_bytes());self.assertNotIn(plain.read_bytes()[:100],enc.read_bytes())
                # Exclusive creation must never unlink a pre-existing destination.
                existing=scratch/'existing.dump';existing.write_bytes(b'preserve existing file')
                for operation,source_file in ((pg.encrypt_dump,plain),(pg.decrypt_dump,enc)):
                    with self.assertRaises(FileExistsError):operation(source_file,existing,key)
                    self.assertEqual(existing.read_bytes(),b'preserve existing file')
                tamper=repo/'tamper.pgdfb';raw=enc.read_bytes();tamper.write_bytes(raw[:-1]+bytes([raw[-1]^1]));tamper.chmod(0o600)
                for p,k in [(tamper,key),(enc,os.urandom(32))]:
                    with self.assertRaises(Exception):pg.decrypt_dump(p,scratch/'bad.dump',k)
                    self.assertFalse((scratch/'bad.dump').exists())
                source='postgresql+psycopg://user:secret@db.example/diavifin_test_normalized_cloud4?sslmode=verify-full';target=source.replace('diavifin_test_normalized_cloud4','diavifin_test_restore_rc065')
                for bad in (source.replace('diavifin_test_normalized_cloud4','production'),source.replace('verify-full','require'),source.replace('db.example','db-pooler.example')):
                    with self.assertRaises(ValueError):pg.url_for(bad)
                with self.assertRaises(ValueError):pg.url_for(source,True)
                calls=[];restored=False
                def fake_run(args,env=None):
                    nonlocal restored
                    calls.append(args[:]);self.assertFalse(any('secret' in a for a in args))
                    if args[0]=='psql':
                        database=env['PGDATABASE'];self.assertTrue(Path(env['PGPASSFILE']).is_file());self.assertNotIn('PGPASSWORD',env)
                        if database.startswith('diavifin_test_normalized_'):self.assertIn('default_transaction_read_only=on',env['PGOPTIONS'])
                        return (database+'|160000|UTF8|'+('0|0|0|0|0|0|0' if database.startswith('diavifin_test_restore_') and not restored else '20|0|0|0|1|0|1')).encode()
                    if args[0]=='pg_dump':Path(args[args.index('--file')+1]).write_bytes(b'PGDMPsynthetic-only')
                    if args[0]=='pg_restore' and '--dbname' in args:
                        self.assertIn('--single-transaction',args);self.assertIn('--exit-on-error',args);self.assertIn('--no-acl',args);self.assertNotIn('--clean',args);restored=True
                    return b''
                with patch.object(pg,'run',side_effect=fake_run):
                    a=pg.create(repo/'native.pgdfb',scratch,source);self.assertFalse(a['physical_restore_verified']);self.assertTrue(pg.verify_dump(repo/'native.pgdfb',scratch)['toc_readable']);b=pg.restore(repo/'native.pgdfb',scratch,target);self.assertTrue(b['native_restore_completed']);self.assertFalse(b['roles_acl_verified']);self.assertFalse(b['physical_restore_verified'])
                    with self.assertRaises(ValueError):pg.restore(repo/'native.pgdfb',scratch,target)
                    m=MemoryRemote();a=remote.publish(repo/'native.pgdfb',scratch,m);self.assertTrue(a['toc_readable']);b=remote.recover(a['recovery_id'],repo/'native-recovered.pgdfb',scratch,m);self.assertTrue(b['toc_readable'])
                print(json.dumps({'pg_command_calls_simulated':len(calls),'pg_physical_connections':0,'encrypted_dump_roundtrip_bytes':plain.stat().st_size}))

if __name__=='__main__':unittest.main(verbosity=2)
