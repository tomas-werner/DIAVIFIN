"""Concurrent per-login rate limiting; temporary synthetic SQLite database."""
import os,sys,tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
from fastapi.testclient import TestClient
from backend.server import app
from backend import collaboration as c
from sqlalchemy import select
H={'X-DIAVIFIN-Request':'workspace'}
with tempfile.TemporaryDirectory() as td:
    os.environ['DIAVIFIN_DATABASE_URL']='sqlite:///'+str(Path(td)/'login.sqlite3')
    c.create_account('test-lock','Synthetic','Synthetic-long-1!')
    def wrong(_):
        with TestClient(app) as t:return t.post('/api/collab/login',headers=H,json={'login':'test-lock','password':'Incorrect!'}).status_code
    with ThreadPoolExecutor(max_workers=8) as pool:codes=list(pool.map(wrong,range(12)))
    assert codes.count(401)==8 and codes.count(429)==4,codes
    with c.engine().connect() as conn:assert conn.execute(select(c.attempts.c.count).where(c.attempts.c.login=='test-lock')).scalar_one()==8
    t=TestClient(app);assert t.post('/api/collab/login',headers=H,json={'login':'test-lock','password':'Synthetic-long-1!'}).status_code==429
    assert t.get('/api/health').headers['x-frame-options']=='DENY';assert t.get('/api/health',headers={'Origin':'https://example.invalid'}).status_code==403
    print('PASS RC2 login limits: 12 concurrent failures, exactly eight processed, four blocked; anti-framing and origin policy.')
