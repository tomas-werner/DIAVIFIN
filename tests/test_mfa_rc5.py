"""Synthetic TOTP vectors, enrollment, session invalidation, replay and recovery."""
import os,sys,tempfile,time,secrets
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
from fastapi.testclient import TestClient
from backend.server import app
from backend import collaboration as c,mfa
from backend.archive_key import init_key
from backend.restore_copy import restore_copy
from backend.deployment import settings
from sqlalchemy import select
H={'X-DIAVIFIN-Request':'workspace'};BASE='/api/collab';PW='Synthetic-only-1!'
# RFC 6238 SHA-1 vector at Unix time 59: 94287082 truncated to six digits.
assert mfa.code_at(b'12345678901234567890',1)=='287082'
assert mfa.code_at(b'12345678901234567890',37037036)=='081804'
with tempfile.TemporaryDirectory() as td:
    root=Path(td);src=root/'mfa.sqlite3';master=root/'archive.key';os.environ['DIAVIFIN_DATABASE_URL']='sqlite:///'+str(src);os.environ['DIAVIFIN_ARCHIVE_KEY_FILE']=str(master);init_key()
    uid=c.create_account('mfa-admin','Synthetic admin',PW,True);other=c.create_account('mfa-editor','Synthetic editor',PW)
    def login(t,name='mfa-admin',otp='',pw=PW):return t.post(BASE+'/login',headers=H,json={'login':name,'password':pw,'otp':otp})
    a=TestClient(app);bad=a.post(BASE+'/login',headers=H,json={'login':'mfa-admin','password':'X'*257,'otp':'sensitive-code-too-long'});assert bad.status_code==422 and 'sensitive-code-too-long' not in bad.text and 'X'*50 not in bad.text;assert login(a).status_code==200
    e=TestClient(app);assert login(e,'mfa-editor').status_code==200
    now=int(time.time());secret=secrets.token_bytes(20);old=now-60
    wrong='000000' if mfa.code_at(secret,old//30)!='000000' else '999999'
    # Wrong proof or password cannot activate factor; neither touches sessions.
    try:mfa.enroll('mfa-admin',PW,secret,'invalid',old);raise AssertionError('bad proof accepted')
    except ValueError:pass
    try:mfa.enroll('mfa-admin','bad-password',secret,mfa.code_at(secret,old//30),old);raise AssertionError('bad password accepted')
    except ValueError:pass
    assert a.get(BASE+'/me').status_code==200
    mfa.enroll('mfa-admin',PW,secret,mfa.code_at(secret,old//30),old)
    assert a.get(BASE+'/me').status_code==401
    assert login(a).status_code==401
    current=mfa.code_at(secret,int(time.time())//30)
    # Two independent concurrent login requests with one code: exactly one success.
    def attempt(_):
        with TestClient(app) as t:return login(t,otp=current).status_code
    with ThreadPoolExecutor(max_workers=2) as pool:codes=list(pool.map(attempt,range(2)))
    assert sorted(codes)==[200,401],codes
    assert login(a,otp=current).status_code==401
    # Use next window, accepted within skew allowance; must not be replayable.
    nextcode=mfa.code_at(secret,int(time.time())//30+1)
    assert login(a,otp=nextcode).status_code==200
    assert a.get(BASE+'/me').json()['mfa_enabled'] is True
    admin=a.get(BASE+'/admin').json();assert next(x for x in admin['users'] if x['id']==uid)['mfa_enabled'];assert 'ciphertext' not in str(admin) and 'nonce' not in str(admin)
    with c.engine().connect() as conn:
        row=conn.execute(select(c.mfa_credentials).where(c.mfa_credentials.c.user_id==uid)).mappings().one()
        assert bytes(row['ciphertext'])!=secret and mfa.decrypt_secret(row)==secret and row['last_counter']>=now//30
    assert secret not in src.read_bytes()
    settings.require_mfa=True
    assert e.get(BASE+'/me').status_code==401 and login(e,'mfa-editor').status_code==403
    r=restore_copy(src,root/'candidate.sqlite3');assert r['mfa_credentials_verified']==1 and r['revoked_sessions']>=1
    badkey=root/'wrong.key';init_key(badkey);os.environ['DIAVIFIN_ARCHIVE_KEY_FILE']=str(badkey)
    try:restore_copy(src,root/'bad.sqlite3');raise AssertionError('wrong MFA key accepted')
    except ValueError:assert not (root/'bad.sqlite3').exists()
    assert login(TestClient(app),otp=current).status_code==503
    os.environ['DIAVIFIN_ARCHIVE_KEY_FILE']=str(master)
    mfa.reset('mfa-admin');assert a.get(BASE+'/me').status_code==401 and login(a).status_code==403
    settings.require_mfa=False
    assert login(a).status_code==200 # explicitly compatible local profile after privileged reset
    print('PASS RC5 MFA: RFC vector, possession and password checks, enrollment revokes sessions, concurrent replay rejected, encrypted credential, mandatory mode, restored key verification, local reset.')
