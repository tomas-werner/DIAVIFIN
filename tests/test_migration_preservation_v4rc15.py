"""RC15: global pilot preservation, not a normalized migration or production switch."""
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import quote
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from backend import collaboration as c, migration_preservation as mp
from backend.archive_key import init_key
from backend.encrypted_backup import provision
from backend.backup import backup
from backend.cloud_backup import snapshot_to_sqlite
from tests.test_operational_bi_v4rc8 import populate
from tests.test_records import row, H


def rejects(fn,*args,**kw):
    try: fn(*args,**kw)
    except (ValueError, FileExistsError, OSError): return
    raise AssertionError('Unexpected acceptance')


def main():
    with tempfile.TemporaryDirectory() as td, patch.dict(os.environ,{},clear=True):
        root=Path(td); scratch=root/'scratch'; archives=root/'archives'; sources=root/'sources'
        for p in (scratch,archives,sources):p.mkdir(mode=0o700)
        os.environ.update(DIAVIFIN_DB_MODE='sqlite', DIAVIFIN_ARCHIVE_KEY_FILE=str(root/'archive.key'), DIAVIFIN_BACKUP_KEY_FILE=str(root/'backup.key'), DIAVIFIN_CLOUD_MIRROR='0')
        init_key();provision()
        try:
            db,ids,clients,wid,url,adm=populate(td);a,e=clients['admin'],clients['editor']
            # Same internal identifiers in another workspace must be counted separately.
            second=a.post('/api/collab/admin/workspaces',headers=H,json={'label':'Second synthetic dossier'}).raise_for_status().json()['id']
            other='/api/collab/workspaces/'+second
            state=c.empty_state()
            state['rows']['core.company']=[row('co',dict(code='SECOND',legal_name='Second synthetic company',country_code='MA',currency_code='MAD',accounting_standard='CGNC'))]
            a.put(other,headers=H,json={'revision':0,'state':state}).raise_for_status()
            state=a.get(other).raise_for_status().json()['state']
            state['rows']['core.company'][0]['values']['legal_name']='Updated synthetic company'
            a.put(other,headers=H,json={'revision':1,'state':state}).raise_for_status()
            # An empty dossier is valid in the pilot but not projectable to a company.
            blocked=a.post('/api/collab/admin/workspaces',headers=H,json={'label':'Uninitialized synthetic dossier'}).raise_for_status().json()['id']
            # Distinct persistent policy and encrypted document.
            a.put(adm+'/members/'+ids['viewer']+'/read-policy',headers=H,json={'mode':'filtered','approved_only':True,'forms':{'accounting.journal_line':['debit']}}).raise_for_status()
            doc=b'%PDF-1.7\nSynthetic private evidence\n%%EOF'
            e.post(url+'/vault',content=doc,headers={**H,'Content-Type':'application/octet-stream','X-DIAVIFIN-Metadata':quote(json.dumps({'name':'synthetic.pdf'}))}).raise_for_status()
            c._engine.dispose(); c._engine=None
            source=sources/'frozen.sqlite3';backup(db,source)
            before=mp.fingerprint(source); archive=archives/'preserved.dfb'
            original_seal=mp.seal
            def checked_seal(src,dest,**kwargs):
                assert mp.full_snapshot(src)['sessions']==0
                return original_seal(src,dest,**kwargs)
            with patch.object(mp,'seal',side_effect=checked_seal):
                result=mp.create(source,archive,scratch)
            assert result['sessions_excluded_before_encryption'] and result['source_sha256']==before
            assert result['build']==mp.RELEASE and result['source_parity_verified'] and result['source_unchanged']
            assert result['source_parity']['tables_compared']==18 and result['source_parity']['sessions_revoked']>=4
            assert result['restored_sessions']==0 and result['integrity']['documents_verified']==1 and result['integrity']['read_policies_verified']==1
            cv=result['coverage']; assert cv['workspace_count']==3 and cv['projection_plans_prepared']==2 and cv['projection_plans_blocked']==1,cv
            assert sum(cv['record_counts'].values())==result['integrity']['records']==45
            assert sum(sum(x.values()) for x in cv['rows_by_form'].values())==45
            assert cv['rows_by_form']['core.company']['projection_candidate']==2
            assert next(x for x in cv['workspaces'] if x['workspace_id']==blocked)['status']=='projection_plan_blocked'
            assert result['preserved_tables']['pilot_record_events']>45 and result['preserved_tables']['pilot_versions']>3
            assert not result['production_authorized'] and not result['production_cutover'] and not result['postgresql_executed'] and result['normalized_rows_written']==0
            assert doc not in archive.read_bytes() and mp.fingerprint(source)==before and not list(scratch.iterdir())
            again=mp.inspect_archive(archive,scratch,source);assert again['source_parity']==result['source_parity'] and again['coverage']==cv
            only=mp.inspect_archive(archive,scratch);assert only['archive_authenticated'] and not only['source_parity_verified'] and not only['freshness_against_frozen_source_verified']
            history=mp.inspect_archive(archive,scratch,source,journal_workspace=wid)['journal_history']
            assert history['archive_authenticated'] and history['freshness_against_frozen_source_verified']
            assert history['consecutive_interval_verified'] and history['event_actor_consistency_verified']
            assert history['versions_verified']==history['end_revision']+1
            assert history['current_journal_rows']==9 and history['journal_events_verified']>=9,history
            assert not history['historical_actor_signatures_verified'] and not history['history_persisted']
            chain=history['revision_manifest'];rows=chain['revisions']
            assert chain['workspace_id']==wid and len(rows)==history['versions_verified']
            assert chain['manifest_sha256']==mp.cut.bridge.state_digest(dict(workspace_id=wid,revisions=rows))
            assert rows[0]['previous_revision'] is None and rows[0]['previous_state_sha256'] is None
            assert all(y['previous_revision']==x['source_revision'] and y['previous_state_sha256']==x['source_state_sha256'] for x,y in zip(rows,rows[1:]))
            assert rows[-1]['source_state_sha256']==history['end_state_sha256']
            assert sum(x['journal_event_count'] for x in rows)==history['journal_events_verified']
            from backend import normalized_journal_rehearsal as j
            head=mp.full_snapshot(source)['workspaces'][wid]
            assert j.validate_history_manifest(chain,head['state'],wid,head['revision'])==rows
            # Reopen at head: all journal rows must match existing baseline events.
            later=mp.inspect_archive(archive,scratch,journal_workspace=wid,journal_start_revision=history['end_revision'])['journal_history']
            assert later['versions_verified']==1 and later['baseline_journal_rows_verified']==9
            assert later['journal_events_verified']==0 and not later['freshness_against_frozen_source_verified']
            rejects(mp.inspect_archive,archive,scratch,journal_workspace='missing')
            rejects(mp.inspect_archive,archive,scratch,journal_workspace=wid,journal_start_revision=history['end_revision']+1)
            # Even a validly encrypted but internally altered historical stream
            # must fail the requested history check. Operate on isolated copies.
            with sqlite3.connect(source) as src:
                first=src.execute("SELECT record_id,revision FROM pilot_record_events WHERE workspace_id=? AND form_code='accounting.journal_line' ORDER BY revision,record_id LIMIT 1",(wid,)).fetchone()
            for label,sql,params in (
                ('gap',"DELETE FROM pilot_versions WHERE workspace_id=? AND revision=0",(wid,)),
                ('event_action',"UPDATE pilot_record_events SET action='update' WHERE workspace_id=? AND record_id=? AND revision=?",(wid,*first)),
                ('event_payload',"UPDATE pilot_record_events SET payload='{}' WHERE workspace_id=? AND record_id=? AND revision=?",(wid,*first))):
                altered=sources/(label+'.sqlite3');backup(source,altered)
                with sqlite3.connect(altered) as conn:conn.execute(sql,params)
                # Isolate the verifier from other restore checks: its input is
                # an explicit frozen head, with no business rows exported.
                with sqlite3.connect(altered.as_uri()+'?mode=ro',uri=True) as conn:
                    conn.execute('PRAGMA query_only=ON');conn.execute('BEGIN')
                    head=conn.execute('SELECT revision,state FROM pilot_workspaces WHERE id=?',(wid,)).fetchone()
                    rejects(mp._verify_journal_history,conn,wid,dict(revision=head[0],state=json.loads(head[1])),0)
            assert not list(scratch.iterdir()) and mp.fingerprint(source)==before
            rejects(mp.create,source,archive,scratch)
            # Tamper authenticated bytes and test wrong backup key; no partial candidate remains.
            bad=archives/'damaged.dfb';raw=bytearray(archive.read_bytes());raw[-1]^=1;bad.write_bytes(raw);bad.chmod(0o600)
            rejects(mp.inspect_archive,bad,scratch)
            key=Path(os.environ['DIAVIFIN_BACKUP_KEY_FILE']);old=key.read_bytes();key.write_bytes(bytes(x^1 for x in old));rejects(mp.inspect_archive,archive,scratch);key.write_bytes(old)
            # Same row count, valid SQL, different user metadata: not the same source.
            changed=sources/'changed.sqlite3';backup(source,changed)
            with sqlite3.connect(changed) as conn:conn.execute("UPDATE pilot_users SET name='Altered synthetic user'")
            rejects(mp.inspect_archive,archive,scratch,changed)
            # Fail closed on malformed current-row projection and preserve original source.
            changed2=sources/'corrupt.sqlite3';backup(source,changed2)
            with sqlite3.connect(changed2) as conn:conn.execute("UPDATE pilot_records SET payload='{}'")
            rejects(mp.create,changed2,archives/'invalid.dfb',scratch);assert not (archives/'invalid.dfb').exists()
            # Validate an existing portable logical snapshot (the same format as cloud_backup).
            portable=sources/'portable.sqlite3'
            from sqlalchemy import create_engine
            engine=create_engine('sqlite:///'+str(source))
            try:
                with engine.connect() as conn:snapshot_to_sqlite(conn,portable)
            finally:engine.dispose()
            other_archive=archives/'portable.dfb';portable_result=mp.create(portable,other_archive,scratch)
            assert portable_result['coverage']==cv and portable_result['source_parity']['sessions_revoked']==0
            assert not list(scratch.iterdir()) and mp.fingerprint(source)==before
            # The operator command reports a blocked plan (exit 2), not a failed backup.
            report=root/'private-report.json'
            args=[sys.executable,'-m','backend.migration_preservation','inspect','--archive',str(archive),'--scratch',str(scratch),'--source',str(source),'--report',str(report),'--offline-recipe']
            env={**os.environ,'DIAVIFIN_RECIPE_NO_DOTENV':'1'}
            proc=subprocess.run(args,env=env,capture_output=True,text=True,timeout=30)
            assert proc.returncode==2,proc.stdout+proc.stderr
            assert json.loads(report.read_text())['source_sha256']==before
            assert subprocess.run(args,env=env,capture_output=True,timeout=30).returncode==1
            if os.name=='posix':assert report.stat().st_mode&0o077==0
            # Count nonempty blocked workspaces honestly even when planning rejects them.
            snap=mp.full_snapshot(source)
            with patch.object(mp.cut,'inventory',side_effect=ValueError('unsupported synthetic projection')):
                all_blocked=mp.coverage(snap)
                assert all_blocked['record_counts']=={'blocked_preserve':45} and all_blocked['projection_plans_blocked']==3
            print(json.dumps({'workspaces':cv['workspace_count'],'prepared':cv['projection_plans_prepared'],'blocked':cv['projection_plans_blocked'],'records':result['integrity']['records'],'record_counts':cv['record_counts'],'tables_compared':result['source_parity']['tables_compared'],'rows_compared':result['source_parity']['rows_compared'],'sessions_revoked':result['source_parity']['sessions_revoked'],'documents_verified':result['integrity']['documents_verified'],'versions':result['preserved_tables']['pilot_versions'],'record_events':result['preserved_tables']['pilot_record_events']},sort_keys=True))
            print('PASS RC15: all workspaces, exact non-session table parity, encrypted documents, policies, blocked projection coverage, portable backup, stale source and tamper rejection; no PostgreSQL or normalized writes.')
        finally:
            if c._engine is not None:c._engine.dispose();c._engine=None

if __name__=='__main__':main()
