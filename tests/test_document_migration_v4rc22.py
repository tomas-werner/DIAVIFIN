"""Authenticated frozen vault inventory and rollback-only metadata recipe."""
import copy
import hashlib
import json
import os
import sqlite3
import sys
import tempfile
from pathlib import Path
from urllib.parse import quote
from unittest.mock import patch
from sqlalchemy import event, text
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from backend import document_migration as dm, collaboration as c, migration_preservation as mp
from backend.archive_key import init_key
from backend.backup import backup
from backend.recovery_drill import fingerprint
from tests.test_operational_bi_v4rc8 import populate
from tests.test_unified_projection_rc312 import local_transaction_adapter
from tests.test_records import row, H

DATA=b'%PDF-1.7\nSynthetic private evidence\n%%EOF'
NAME='synthetic-recipe.pdf'
SOURCE_KEY='private-source-locator-not-exported'


def reject(fn,*args):
    try:fn(*args)
    except ValueError:return
    raise AssertionError('Expected rejection')


def catalogue():
    return row('doc-test',dict(period_id='wrong-period',document_type='other',title='Synthetic evidence',file_name=NAME,storage_key=SOURCE_KEY,mime_type='application/pdf',size_bytes=len(DATA),sha256=hashlib.sha256(DATA).hexdigest(),issued_on='2026-02-01',received_on='2026-02-02',confidential=True),'co','fy')


def binding(snap,wid,did):
    return {'workspace_id':wid,'source_digest':dm.digest(snap,wid),'links':[{'source_id':'doc-test','vault_id':did}]}


def synthetic_fixture(state,wid,rev):
    """PG column/FK fixture only; real cryptographic source tested separately."""
    state['rows'][dm.FORM]=[catalogue()]
    did='synthetic-document-id';d=dict(workspace_id=wid,id=did,name=NAME,category='other',scope='team',reference='',record_id='doc-test',year_id='fy',sha256=hashlib.sha256(DATA).hexdigest(),size=len(DATA),media_type='application/pdf',created=1770000000,actor_id='synthetic-actor',withdrawn=False)
    snap={'workspaces':{wid:{'state':state,'revision':rev}},'tables':{'pilot_vault_documents':{'rows':1},'pilot_vault_events':{'rows':1}},'integrity':{'documents_verified':1},'document_inventory':{'documents':[d],'events':1}}
    return dm.prepare(snap,wid,binding(snap,wid,did))


def target_test(conn,plan):
    company,values=dm.target_values(conn,plan)
    assert len(values)==1 and values[0]['confidential'] is True and values[0]['uploaded_by'] is None
    assert values[0]['storage_key'].startswith('recipe-only:') and values[0]['storage_key']!=SOURCE_KEY
    assert values[0]['period_id']==conn.execute(text("SELECT target_id FROM pilot_bridge.source_map WHERE source_id='wrong-period'")).scalar_one()
    for sql in ("UPDATE pilot_bridge.projection_manifest SET source_revision=source_revision+1", "UPDATE pilot_bridge.source_map SET row_sha256='wrong' WHERE source_id='wrong-period'", "UPDATE core.period SET end_date='2026-02-27' WHERE id=:pid"):
        with conn.begin_nested() as sp:
            conn.execute(text(sql),{'pid':values[0]['period_id']});reject(dm.target_values,conn,plan);sp.rollback()
    expected=dm._insert_synthetic(conn,company,values)
    assert dm.verify(conn,company,expected)=={'rows_checked':1,'fields_checked':15}
    reject(dm._insert_synthetic,conn,company,values)
    for sql in ("UPDATE documents.document SET title='Altered'", "UPDATE documents.document SET sha256='"+'f'*64+"'", "UPDATE documents.document SET confidential=FALSE", "UPDATE documents.document SET storage_key='invalid'", "UPDATE documents.document SET period_id=NULL", "UPDATE documents.document SET size_bytes=size_bytes+1", "UPDATE documents.document SET received_on=NULL", "UPDATE documents.document SET created_at='2026-02-05T00:00:00+00:00'", "DELETE FROM documents.document"):
        with conn.begin_nested() as sp:
            conn.execute(text(sql));reject(dm.verify,conn,company,expected);sp.rollback()
    assert dm.verify(conn,company,expected)['rows_checked']==1


def sqlite_target(engine,plan):
    @event.listens_for(engine,'before_cursor_execute',retval=True)
    def translate(conn,cursor,statement,parameters,context,executemany):
        return statement.replace('documents.document','main.documents_document'),parameters
    with engine.begin() as conn:
        conn.execute(text('CREATE TABLE documents.document(id INTEGER PRIMARY KEY,company_id INTEGER,period_id INTEGER,document_type TEXT,title TEXT,file_name TEXT,storage_key TEXT,mime_type TEXT,size_bytes INTEGER,sha256 TEXT,issued_on TEXT,received_on TEXT,confidential BOOLEAN,uploaded_by INTEGER,created_at TEXT,deleted_at TEXT,UNIQUE(company_id,storage_key))'))
    with engine.connect() as conn:
        tx=conn.begin()
        try:target_test(conn,plan)
        finally:tx.rollback()
    with engine.connect() as conn:assert conn.execute(text('SELECT count(*) FROM documents.document')).scalar_one()==0
    print('PASS 3 target provenance conflicts and 9 document metadata corruptions; rollback verified')


def main():
    with tempfile.TemporaryDirectory() as td, patch.dict(os.environ,{},clear=True):
        root=Path(td);os.environ.update(DIAVIFIN_DB_MODE='sqlite',DIAVIFIN_CLOUD_MIRROR='0',DIAVIFIN_ARCHIVE_KEY_FILE=str(root/'archive.key'));init_key()
        db,_,clients,wid,url,_=populate(td);a,e=clients['admin'],clients['editor'];current=lambda:a.get(url).raise_for_status().json()
        for entry in current()['state']['rows']['accounting.journal_entry']:
            for who,action in ((e,'submit'),(a,'review'),(a,'approve')):
                who.post(url+'/accounting-ledger/entries/'+entry['id']+'/action',headers=H,json={'revision':current()['revision'],'action':action}).raise_for_status()
        old=current();state=old['state'];state['rows'][dm.FORM]=[catalogue()]
        a.put(url,headers=H,json={'revision':old['revision'],'state':state}).raise_for_status()
        raw=current();state=raw['state'];rev=raw['revision']
        def upload(who,data,fields):return who.post(url+'/vault',content=data,headers={**H,'Content-Type':'application/octet-stream','X-DIAVIFIN-Metadata':quote(json.dumps(fields))}).raise_for_status().json()
        doc=upload(e,DATA,{'name':NAME,'category':'other','year_id':'fy','record_id':'doc-test'})
        upload(a,b'%PDF-1.7\nRestricted evidence\n%%EOF',{'name':'restricted.pdf','scope':'reviewers'})
        unlinked=upload(e,b'%PDF-1.7\nUnlinked evidence\n%%EOF',{'name':'unlinked.pdf'})
        a.post(url+'/vault/'+unlinked['id']+'/withdraw',headers=H,data={'reason':'Synthetic withdrawal'}).raise_for_status()
        c._engine.dispose();c._engine=None
        folder=root/'frozen';folder.mkdir(mode=0o700);source=folder/'source.sqlite3';backup(db,source);source.chmod(0o600)
        before=fingerprint(source);snap=mp.full_snapshot(source);report=dm.inspect_frozen(source)
        assert report['counts']=={'vault_documents':3,'withdrawn_documents':1,'reviewer_only_documents':1,'catalogue_rows':1,'archived_catalogue_rows':0},report
        assert report['vault_events_preserved']==4 and report['source_unchanged'] and fingerprint(source)==before
        assert mp.report(snap,'0'*64)['document_inventory']==dm.inventory(snap)
        assert all(x not in json.dumps(report) for x in (doc['id'],NAME,SOURCE_KEY,doc['sha256']))
        bound=binding(snap,wid,doc['id']);plan=dm.prepare(snap,wid,bound);assert plan['report']['counts']=={'source_rows':1,'candidate_rows':1},plan['report']
        assert plan['report']['unbound_vault_documents']==2
        assert dm.prepare(snap,wid,{**bound,'links':[]})['report']['counts']['unbound_preserve']==1
        for change in (lambda x:x.update(source_digest='0'*64),lambda x:x.update(workspace_id='other'),lambda x:x['links'][0].update(vault_id='other'),lambda x:x['links'][0].update(source_id='other'),lambda x:x['links'].append(copy.deepcopy(x['links'][0]))):
            bad=copy.deepcopy(bound);change(bad);reject(dm.prepare,snap,wid,bad)
        cases=[({'size_bytes':True},'invalid_preserve'),({'size_bytes':0},'invalid_preserve'),({'sha256':'f'*64},'invalid_preserve'),({'file_name':'other.pdf'},'invalid_preserve'),({'mime_type':'image/png'},'invalid_preserve'),({'document_type':'bank'},'invalid_preserve'),({'confidential':False},'invalid_preserve'),({'issued_on':'2026-02-30'},'invalid_preserve'),({'received_on':'2026-01-31'},'invalid_preserve'),({'unknown':'value'},'invalid_preserve'),({'period_id':'missing'},'dependency_preserve'),({'period_id':None},'dependency_preserve'),({'uploaded_by':101},'historical_actor_or_date_preserve'),({'created_at':'2026-02-01T12:00:00Z'},'historical_actor_or_date_preserve')]
        for change,reason in cases:
            bad=copy.deepcopy(snap);bad['workspaces'][wid]['state']['rows'][dm.FORM][0]['values'].update(change)
            result=dm.prepare(bad,wid,binding(bad,wid,doc['id']))['report']['counts'];assert result[reason]==1 and not result.get('candidate_rows'),result
        for d in snap['document_inventory']['documents']:
            if d['withdrawn'] or d['scope']=='reviewers':
                result=dm.prepare(snap,wid,binding(snap,wid,d['id']))['report']['counts'];assert result['withdrawn_preserve' if d['withdrawn'] else 'restricted_preserve']==1
        bad=copy.deepcopy(snap);bad['workspaces'][wid]['state']['rows'][dm.FORM][0]['deleted']=True;assert dm.prepare(bad,wid,binding(bad,wid,doc['id']))['report']['counts']['archived_preserve']==1
        bad=copy.deepcopy(snap);bad['document_inventory']['documents'][0]['reference']='changed';reject(dm.prepare,bad,wid,bound)
        bad=copy.deepcopy(snap);bad['document_inventory']['documents'].pop();reject(dm.inventory,bad)
        damaged=folder/'tampered.sqlite3';backup(source,damaged);damaged.chmod(0o600)
        with sqlite3.connect(damaged) as conn:conn.execute('UPDATE pilot_vault_documents SET ciphertext=zeroblob(length(ciphertext)) WHERE id=?',(doc['id'],))
        reject(dm.inspect_frozen,damaged)
        local_transaction_adapter(state,wid,rev,lambda engine:sqlite_target(engine,plan))
        print('PASS frozen vault authentication, private inventory, explicit bindings, 14 invalid source cases, restricted/withdrawn preservation and SQL metadata rehearsal; no file/ACL migration')

if __name__=='__main__':main()
