"""RC22: explicit identity bindings and independent work-log rollback recipe."""
import copy
import json
import sys
import tempfile
from pathlib import Path
from sqlalchemy import text
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from backend import identity_migration as im, collaboration as c, migration_preservation as mp
from backend.backup import backup
from backend.recovery_drill import fingerprint
from tests.test_operational_bi_v4rc8 import populate
from tests.test_mission_projection_v4rc22 import add_mission
from tests.test_unified_projection_rc312 import local_transaction_adapter
from tests.test_records import row, H


def reject(fn,*args):
    try:fn(*args)
    except ValueError:return
    raise AssertionError('Expected rejection')


def binding(snap,wid,uid):
    return {'workspace_id':wid,'source_digest':im.digest(snap,wid),'links':[{'directory_id':'mission-collaborator','pilot_user_id':uid,'external_subject':'synthetic-subject-01'}]}


def test_sql(engine,plan):
    with engine.begin() as conn:
        conn.execute(text('CREATE TABLE core.app_user(id INTEGER PRIMARY KEY,external_subject TEXT NOT NULL UNIQUE,active INTEGER NOT NULL)'))
        conn.execute(text('CREATE TABLE core.organization_member(organization_id INTEGER,user_id INTEGER,role_code TEXT,active INTEGER,PRIMARY KEY(organization_id,user_id,role_code))'))
        conn.execute(text('CREATE TABLE core.company_access(organization_id INTEGER,company_id INTEGER,user_id INTEGER,role_code TEXT,PRIMARY KEY(company_id,user_id,role_code))'))
        conn.execute(text('CREATE TABLE workflow.work_log(id INTEGER PRIMARY KEY,company_id INTEGER NOT NULL,fiscal_year_id INTEGER NOT NULL,task_id INTEGER NOT NULL,collaborator_id INTEGER NOT NULL,work_date TEXT NOT NULL,summary TEXT NOT NULL,minutes INTEGER CHECK(minutes BETWEEN 0 AND 1440),next_step TEXT,source_document_id INTEGER,validation_status TEXT NOT NULL,created_by INTEGER,updated_by INTEGER,deleted_at TEXT,row_version INTEGER NOT NULL)'))
        conn.execute(text("INSERT INTO core.app_user VALUES(101,'synthetic-subject-01',1),(102,'synthetic-subject-02',1)"))
        conn.execute(text("INSERT INTO core.organization_member VALUES(1,101,'analyst',1),(1,102,'analyst',1)"))
        co=conn.execute(text('SELECT id FROM core.company')).scalar_one()
        conn.execute(text("INSERT INTO core.company_access VALUES(1,:c,101,'analyst')"),{'c':co})
    with engine.connect() as conn:
        tx=conn.begin()
        try:
            company,values=im.target_values(conn,plan)
            assert company==co and len(values)==2
            assert values[0]['collaborator_id']==101 and values[0]['minutes']==0 and values[1]['minutes'] is None
            assert values[0]['validation_status']=='draft' and values[0]['created_by'] is None
            bad_target=("UPDATE core.app_user SET active=0 WHERE id=101", "UPDATE core.organization_member SET active=0 WHERE user_id=101", "DELETE FROM core.company_access", "UPDATE core.company_access SET organization_id=99", "UPDATE pilot_bridge.projection_manifest SET source_revision=source_revision+1", "UPDATE pilot_bridge.source_map SET row_sha256='wrong' WHERE target_table='workflow.task'", "UPDATE workflow.task SET label='Altered'", "UPDATE core.fiscal_year SET end_date='2026-01-01'")
            for sql in bad_target:
                with conn.begin_nested() as sp:
                    conn.execute(text(sql));reject(im.target_values,conn,plan);sp.rollback()
            with conn.begin_nested() as sp:
                assert im._assign_synthetic(conn,plan)==1
                assert conn.execute(text('SELECT assigned_to FROM workflow.task WHERE assigned_to IS NOT NULL')).scalar_one()==101
                reject(im._assign_synthetic,conn,plan)
                sp.rollback()
            expected=im._insert_synthetic(conn,company,values)
            assert im.verify(conn,company,expected)=={'rows_checked':2,'fields_checked':28}
            reject(im._insert_synthetic,conn,company,values)
            for sql in ("UPDATE workflow.work_log SET collaborator_id=102", "UPDATE workflow.work_log SET minutes=1 WHERE minutes=0", "UPDATE workflow.work_log SET validation_status='approved'", "UPDATE workflow.work_log SET summary='Altered'", "UPDATE workflow.work_log SET task_id=999", "UPDATE workflow.work_log SET fiscal_year_id=999", "UPDATE workflow.work_log SET source_document_id=999", "DELETE FROM workflow.work_log WHERE id=(SELECT min(id) FROM workflow.work_log)"):
                with conn.begin_nested() as sp:
                    conn.execute(text(sql));reject(im.verify,conn,company,expected);sp.rollback()
            assert im.verify(conn,company,expected)['rows_checked']==2
        finally:tx.rollback()
    with engine.connect() as conn:
        assert conn.execute(text('SELECT count(*) FROM workflow.work_log')).scalar_one()==0
        assert conn.execute(text('SELECT count(*) FROM core.company_access')).scalar_one()==1
        assert conn.execute(text('SELECT count(*) FROM core.app_user')).scalar_one()==2
    print('PASS 8 target identity/provenance conflicts, 8 work-log corruptions, rollback without ACL change')


def main():
    with tempfile.TemporaryDirectory() as td:
        db,ids,clients,wid,url,adm=populate(td);a,e=clients['admin'],clients['editor'];current=lambda:a.get(url).raise_for_status().json()
        for entry in current()['state']['rows']['accounting.journal_entry']:
            for who,action in ((e,'submit'),(a,'review'),(a,'approve')):
                who.post(url+'/accounting-ledger/entries/'+entry['id']+'/action',headers=H,json={'revision':current()['revision'],'action':action}).raise_for_status()
        raw=current();state=add_mission(raw['state'])
        state['rows']['workflow.task'][-1]['values']['status']='open'
        state['rows'][im.FORM]=[row('log-1',dict(task_id='task-test',collaborator_id='mission-collaborator',work_date='2026-02-05',summary='Controle des comptes',minutes=0,next_step='Verification'), 'co','fy'),row('log-2',dict(task_id='task-test',collaborator_id='mission-collaborator',work_date='2026-02-06',summary='Analyse documentaire'),'co','fy')]
        a.put(url,headers=H,json={'revision':raw['revision'],'state':state}).raise_for_status()
        a.post(url+'/team/workflow',headers=H,json=dict(action='assign',task_id='task-test',year_id='fy',
               revision=current()['revision'],assignee=ids['editor'])).raise_for_status()
        raw=a.get(url).raise_for_status().json();state=raw['state'];rev=raw['revision']
        c._engine.dispose();c._engine=None
        folder=Path(td)/'frozen';folder.mkdir(mode=0o700);source=folder/'source.sqlite3';backup(db,source);source.chmod(0o600)
        before=fingerprint(source);snap=mp.full_snapshot(source);report=im.inspect_frozen(source)
        assert report['users']==4 and report['active_users']==4 and report['counts']['work_log_records']==2
        assert report['counts']['memberships']==3 and report['historical_actor_references']['pilot_versions.actor_id']['references']>0
        assert not report['credentials_exported'] and not report['permissions_transferred'] and fingerprint(source)==before
        encoded=json.dumps(report);assert all(x not in encoded for x in ids.values()) and 'Synthetic editor' not in encoded and 'rc11-editor' not in encoded
        assert mp.report(snap,'0'*64)['identity_inventory']==im.inventory(snap)
        bound=binding(snap,wid,ids['editor']);p=im.prepare(snap,wid,bound);assert p['report']['counts']=={'source_rows':2,'candidate_rows':2}
        none={**bound,'links':[]};assert im.prepare(snap,wid,none)['report']['counts']['identity_preserve']==2
        assert im.prepare(snap,wid,none)['report']['deferred_assignments']==1
        assert p['report']['assignment_candidates']==1
        # A policy change after assignment must not silently reinstate it.
        import sqlite3
        from backend import write_access
        from contextlib import closing
        family=write_access.catalog()[0]['workflow.task']
        with closing(sqlite3.connect(':memory:')) as dbcopy, closing(sqlite3.connect(source.as_uri()+'?mode=ro',uri=True)) as frozen:
            frozen.backup(dbcopy)
            for table,policy in (
                ('pilot_read_policies',json.dumps(dict(mode='filtered',forms={},approved_only=True))),
                ('pilot_write_policies',json.dumps(dict(families={family:['edit']},special=[]))),
                ('pilot_write_policies',json.dumps(dict(families={family:['submit']},special=[]))),
                ('pilot_write_policies','invalid')):
                dbcopy.execute('INSERT OR REPLACE INTO '+table+' VALUES (?,?,?)',(wid,ids['editor'],policy))
                bad=copy.deepcopy(snap);bad['identity']=im.capture(dbcopy)
                reject(im.prepare,bad,wid,bound)
                changed=im.prepare(bad,wid,binding(bad,wid,ids['editor']))
                assert changed['report']['deferred_assignments']==1 and not changed['assignments']
                assert len(changed['rows'])==2
                dbcopy.rollback()
        for rights in ([],[('other',ids['editor'])]):
            bad=copy.deepcopy(snap);bad['identity']['task_eligible']=rights
            assert not im.prepare(bad,wid,binding(bad,wid,ids['editor']))['assignments']
        for mutate in (lambda x:x.update(source_digest='0'*64),lambda x:x.update(workspace_id='other'),lambda x:x['links'][0].update(pilot_user_id=ids['outside']),lambda x:x['links'][0].update(directory_id='other'),lambda x:x['links'][0].update(external_subject=''),lambda x:x['links'].append(copy.deepcopy(x['links'][0])),lambda x:x['links'][0].update(extra='not allowed')):
            bad=copy.deepcopy(bound);mutate(bad);reject(im.prepare,snap,wid,bad)
        bad=copy.deepcopy(snap);bad['identity']['users'][ids['editor']]['active']=False;reject(im.prepare,bad,wid,bound);reject(im.prepare,bad,wid,binding(bad,wid,ids['editor']))
        bad=copy.deepcopy(snap);bad['identity']['memberships']=[x for x in bad['identity']['memberships'] if x[1]!=ids['editor']];reject(im.prepare,bad,wid,bound);reject(im.prepare,bad,wid,binding(bad,wid,ids['editor']))
        invalid_cases=[({'minutes':True},'invalid_preserve'),({'minutes':1441},'invalid_preserve'),({'minutes':'2.5'},'invalid_preserve'),({'work_date':'2027-01-01'},'invalid_preserve'),({'work_date':'2026-02-30'},'invalid_preserve'),({'summary':''},'invalid_preserve'),({'unknown':'value'},'invalid_preserve'),({'source_document_id':'missing'},'document_preserve'),({'task_id':'not-mapped'},'dependency_preserve'),({'collaborator_id':'not-mapped'},'identity_preserve')]
        for change,reason in invalid_cases:
            bad=copy.deepcopy(snap);bad['workspaces'][wid]['state']['rows'][im.FORM][0]['values'].update(change)
            result=im.prepare(bad,wid,binding(bad,wid,ids['editor']))['report']['counts'];assert result[reason]==1 and result['candidate_rows']==1,result
        bad=copy.deepcopy(snap);bad['workspaces'][wid]['state']['rows'][im.FORM][0]['deleted']=True;assert im.prepare(bad,wid,binding(bad,wid,ids['editor']))['report']['counts']['archived_preserve']==1
        bad=copy.deepcopy(snap);bad['workspaces'][wid]['state']['rows'][im.FORM][0]['status']='approved';assert im.prepare(bad,wid,binding(bad,wid,ids['editor']))['rows'][0]['values']['validation_status']=='draft'
        reject(im.postgres_synthetic,snap,wid,bound,'sqlite://')
        local_transaction_adapter(state,wid,rev,lambda engine:test_sql(engine,p))
        print('PASS RC22: source snapshot identity inventory, explicit bindings, 10 invalid work-log cases, inactive/out-of-scope identities, private report, exact SQL readback; no physical PostgreSQL test')

if __name__=='__main__':main()
