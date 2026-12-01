import sys,os,tempfile,hashlib
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from backend.recovery_drill import drill
from backend.archive_key import init_key
from backend.encrypted_backup import provision
from tests.test_business_integration_rc7 import setup
from backend import collaboration as c
from sqlalchemy import select,func
with tempfile.TemporaryDirectory() as td:
 root=Path(td);scratch=root/'scratch';scratch.mkdir(mode=0o700)
 os.environ.update(DIAVIFIN_ARCHIVE_KEY_FILE=str(root/'archive.key'),DIAVIFIN_BACKUP_KEY_FILE=str(root/'backup.key'))
 init_key();provision();db,ids,clients,wid,url,adm,s=setup(td)
 with c.engine().connect() as conn:sessions=conn.execute(select(func.count()).select_from(c.sessions)).scalar_one()
 c.engine().dispose();before=hashlib.sha256(db.read_bytes()).hexdigest();r=drill(db,scratch)
 assert r['revoked_sessions']==sessions and r['tables_checked']==19 and r['source_unchanged'] and r['integrity_verified']
 assert not list(scratch.iterdir()) and hashlib.sha256(db.read_bytes()).hexdigest()==before
 # Never proceed with a nonempty WAL/journal or a publicly accessible scratch dir.
 side=Path(str(db)+'-journal');side.write_bytes(b'synthetic');
 try:drill(db,scratch);raise AssertionError('hot journal accepted')
 except ValueError:pass
 side.unlink()
 if os.name=='posix':
  scratch.chmod(0o755)
  try:drill(db,scratch);raise AssertionError('open scratch accepted')
  except ValueError:pass
 print('PASS RC20 isolated recovery',r)
