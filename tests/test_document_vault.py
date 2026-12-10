"""RC2 synthetic vault recipe; isolated temporary DB and key, no real data."""
import json, os, sys, tempfile, sqlite3
from hashlib import sha256
from pathlib import Path
from urllib.parse import quote
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
from fastapi.testclient import TestClient
from backend import collaboration as c
from backend.server import app
from backend.archive_key import init_key
from backend.backup import backup
from backend.restore_copy import restore_copy
from backend.document_limits import deposit_limit, DEFAULT_DOCUMENT_BYTES, MAX_DOCUMENT_BYTES
from tests.test_records import row
H={'X-DIAVIFIN-Request':'workspace'}

def run():
 with tempfile.TemporaryDirectory() as td:
    root=Path(td);src=root/'vault.sqlite3';key=root/'vault.key';os.environ['DIAVIFIN_DATABASE_URL']='sqlite:///'+str(src);os.environ['DIAVIFIN_ARCHIVE_KEY_FILE']=str(key)
    init_key();original_key=key.read_bytes()
    try:init_key();raise AssertionError('key overwritten')
    except FileExistsError:pass
    ids={}
    for i,role in enumerate(['reviewer','editor','viewer','other']):ids[role]=c.create_account('vault-'+role,role,'Vault-synthetic-'+str(i)+'!',role=='reviewer')
    clients={role:TestClient(app) for role in ids}
    for i,(role,t) in enumerate(clients.items()):t.post('/api/collab/login',headers=H,json={'login':'vault-'+role,'password':'Vault-synthetic-'+str(i)+'!'}).raise_for_status()
    reviewer,editor,viewer,other=map(clients.get,['reviewer','editor','viewer','other'])
    wid=reviewer.post('/api/collab/admin/workspaces',headers=H,json={'label':'Dossier fictif'}).json()['id'];w2=reviewer.post('/api/collab/admin/workspaces',headers=H,json={'label':'Dossier distinct'}).json()['id'];url='/api/collab/workspaces/'+wid;vault=url+'/vault'
    for role in ['editor','viewer']:reviewer.put(url.replace('/workspaces/','/admin/workspaces/')+'/members',headers=H,json={'user_id':ids[role],'role':role}).raise_for_status()
    state=c.empty_state();state['rows']={'core.company':[row('co',{'code':'F','legal_name':'Fictive','currency_code':'MAD'})],'core.fiscal_year':[row('fy',{'label':'2026','start_date':'2026-01-01','end_date':'2026-12-31'},'co','')], 'core.period':[row('item',{'fiscal_year_id':'fy','period_type':'year','label':'2026','start_date':'2026-01-01','end_date':'2026-12-31'},'co','fy')]};resp=editor.put(url,headers=H,json={'revision':0,'state':state});assert resp.status_code==200,resp.text
    # Simulate the RC1 schema on a populated candidate copy, then restart RC2.
    with sqlite3.connect(src) as db:
        db.execute('DROP TABLE pilot_vault_events');db.execute('DROP TABLE pilot_vault_documents');db.commit()
    c._engine.dispose();c._engine=None
    assert editor.get(url).json()['state']['rows']['core.company'][0]['values']['legal_name']=='Fictive'
    assert editor.get(vault).json()['total']==0
    data=b'%PDF-1.7\nSynthetic original fixture RC2\n%%EOF';data2=b'%PDF-1.7\nDifferent fixture\n%%EOF'
    def post(t,body=data,**fields):
        meta=dict(name='Facture-épreuve.pdf',category='invoice',scope='team',year_id='fy',record_id='item',reference='F-002');meta.update(fields)
        return t.post(vault,content=body,headers={**H,'Content-Type':'application/octet-stream','X-DIAVIFIN-Metadata':quote(json.dumps(meta,ensure_ascii=False),safe='')})
    assert TestClient(app).get(vault).status_code==401 and other.get(vault).status_code==404
    assert post(viewer).status_code==403 and post(other).status_code==404 and post(editor,scope='reviewers').status_code==403
    assert post(editor,record_id='unknown').status_code==422 and post(editor,year_id='foreign').status_code==422
    assert post(editor,name='evil.html').status_code==415 and post(editor,body=b'not pdf').status_code==415
    assert editor.get(vault).json()['max_document_bytes']==DEFAULT_DOCUMENT_BYTES
    assert post(editor,body=b'').status_code==422 and post(editor,body=b'x'*(DEFAULT_DOCUMENT_BYTES+1)).status_code==413
    assert editor.post(vault,content=data,headers={'Content-Type':'application/octet-stream'}).status_code==403
    key.unlink();assert post(editor).status_code==503;assert not editor.get(vault).json()['key_ready'];key.write_bytes(original_key);key.chmod(0o600)
    result=post(editor);assert result.status_code==201,result.text;doc=result.json();did=doc['id'];assert doc['sha256']==sha256(data).hexdigest() and doc['record_id']=='item';assert 'ciphertext' not in doc and 'nonce' not in doc
    assert post(editor).status_code==409
    restricted=post(reviewer,body=data2,scope='reviewers',name='Contrat.pdf');assert restricted.status_code==201,restricted.text;rid=restricted.json()['id'];
    # Scope-specific dedupe avoids disclosing the existence of restricted bytes.
    extra=post(editor,body=data2,name='Other.pdf');assert extra.status_code==201,extra.text
    assert len(editor.get(vault).json()['rows'])==2 and len(reviewer.get(vault).json()['rows'])==3
    assert viewer.get(vault+'/'+rid+'/download').status_code==404 and other.get(vault+'/'+did+'/download').status_code==404
    assert reviewer.get('/api/collab/workspaces/'+w2+'/vault/'+did+'/download').status_code==404
    res=viewer.get(vault+'/'+did+'/download');assert res.content==data and res.headers['content-type']=='application/octet-stream' and res.headers['content-disposition'].startswith('attachment;') and res.headers['cache-control']=='no-store'
    assert viewer.get(vault+'/'+did+'/history').status_code==403
    assert editor.post(vault+'/'+did+'/withdraw',headers=H,data={'reason':'wrong'}).status_code==403
    assert reviewer.post(vault+'/'+did+'/withdraw',headers=H,data={'reason':'  '}).status_code==422
    reviewer.post(vault+'/'+did+'/withdraw',headers=H,data={'reason':'Version remplacee'}).raise_for_status()
    assert viewer.get(vault+'/'+did+'/download').status_code==404 and len(viewer.get(vault+'?include_withdrawn=true').json()['rows'])==1
    assert len(reviewer.get(vault+'?include_withdrawn=true').json()['rows'])==3
    assert {e['action'] for e in reviewer.get(vault+'/'+did+'/history').json()}=={'deposit','download','withdraw'}
    with sqlite3.connect(src) as db:
        blob,nonce=db.execute('SELECT ciphertext,nonce FROM pilot_vault_documents WHERE id=?',(did,)).fetchone();assert data not in blob and len(nonce)==12 and len(blob)==len(data)+16
    bak=root/'backup.sqlite3';backup(src,bak);rep=restore_copy(bak,root/'restore.sqlite3');assert rep['documents_verified']==3 and rep['revoked_sessions']==4
    # Synthetic large document matching the real-world size requirement, not MPI data.
    # Default, opt-in and hard cap; read-back and restore after returning to 20 MiB.
    assert deposit_limit({})==DEFAULT_DOCUMENT_BYTES
    assert deposit_limit({'DIAVIFIN_VAULT_MAX_MIB':'24'})==MAX_DOCUMENT_BYTES
    for invalid in ('','0','25','32','24.0','-1',' 24'):
        try:deposit_limit({'DIAVIFIN_VAULT_MAX_MIB':invalid})
        except ValueError:pass
        else:raise AssertionError('Invalid upload limit accepted')
    big_vault='/api/collab/workspaces/'+w2+'/vault'
    meta={'name':'synthetic-large.pdf','category':'bank','scope':'team'}
    headers={**H,'Content-Type':'application/octet-stream','X-DIAVIFIN-Metadata':quote(json.dumps(meta))}
    marker=b'%PDF-1.7\nSynthetic storage fixture only\n'
    large=marker+b'X'*(22037583-len(marker))
    assert reviewer.post(big_vault,content=large,headers=headers).status_code==413
    with patch.dict(os.environ,{'DIAVIFIN_VAULT_MAX_MIB':'25'}):
        assert reviewer.post(big_vault,content=data,headers=headers).status_code==503
    with patch.dict(os.environ,{'DIAVIFIN_VAULT_MAX_MIB':'24'}):
        assert reviewer.get(big_vault).json()['max_document_bytes']==MAX_DOCUMENT_BYTES
        assert reviewer.post(big_vault,content=b'x'*(MAX_DOCUMENT_BYTES+1),headers=headers).status_code==413
        res=reviewer.post(big_vault,content=large,headers=headers)
        assert res.status_code==201,res.text
        large_id=res.json()['id']
        assert res.json()['size']==22037583 and res.json()['sha256']==sha256(large).hexdigest()
    assert reviewer.get(big_vault).json()['max_document_bytes']==DEFAULT_DOCUMENT_BYTES
    assert reviewer.get(big_vault+'/'+large_id+'/download').content==large
    with sqlite3.connect(src) as db:
        encrypted,=db.execute('SELECT ciphertext FROM pilot_vault_documents WHERE id=?',(large_id,)).fetchone()
        assert len(encrypted)==len(large)+16 and marker not in encrypted
    large_copy=root/'large-backup.sqlite3'
    backup(src,large_copy)
    assert restore_copy(large_copy,root/'large-restore.sqlite3')['documents_verified']==4
    key.write_bytes(b'0'*32);assert reviewer.get(vault+'/'+rid+'/download').status_code==409 and post(reviewer,b'%PDF-1.7\nother').status_code==503
    try:restore_copy(bak,root/'badkey.sqlite3');raise AssertionError('wrong key accepted')
    except ValueError:pass
    assert not (root/'badkey.sqlite3').exists();key.write_bytes(original_key)
    with sqlite3.connect(src) as db:db.execute('UPDATE pilot_vault_documents SET ciphertext=? WHERE id=?',(b'tampered',rid));db.commit()
    assert reviewer.get(vault+'/'+rid+'/download').status_code==409
    bad=root/'tampered.sqlite3';backup(src,bad)
    try:restore_copy(bad,root/'bad_restore.sqlite3');raise AssertionError('corruption accepted')
    except ValueError:pass
    assert not (root/'bad_restore.sqlite3').exists()
    print('PASS RC2 vault: scope, roles, saved record, bounded raw upload, key, AES-GCM, SHA-256, dedupe, withdrawal, audit, backup/restore and tamper rejection.')
if __name__=='__main__':run()
