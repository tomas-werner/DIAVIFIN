"""Synthetic server-native transition evidence, private inventory and SQL rollback."""
import copy
import json
import os
import sqlite3
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from sqlalchemy import text
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from backend import review_migration as rm, collaboration as c, migration_preservation as mp
from backend import workflow_archive as workflow
from backend.backup import backup
from backend.recovery_drill import fingerprint
from tests.test_operational_bi_v4rc8 import populate
from tests.test_unified_projection_rc312 import local_transaction_adapter
from tests.test_records import row,H


def reject(fn,*args):
    try:fn(*args)
    except ValueError:return
    raise AssertionError('Expected rejection')


def catalogue(rid,uid,created,previous='draft',new='submitted',source_id='review-1'):
    return row(source_id,dict(entity_schema='operations',entity_table='invoice',record_id=rid,actor_id=uid,
        previous_status=previous,new_status=new,occurred_at=datetime.fromtimestamp(created,timezone.utc).isoformat()),'co','fy')


def binding(snap,wid,uid):
    return {'workspace_id':wid,'source_digest':rm.digest(snap,wid),'links':[{'pilot_user_id':uid,'external_subject':'rc22-synthetic-review'}]}


def synthetic_fixture(state,wid,rev):
    """Explicitly synthetic evidence for the physical PostgreSQL column fixture."""
    rid=state['rows']['operations.invoice'][0]['id'];uid='synthetic-review-actor';created=1770000000
    state['rows'][rm.FORM]=[catalogue(rid,uid,created)]
    proof=dict(workspace_id=wid,record_id=rid,revision=rev,form='operations.invoice',actor_id=uid,created=created,previous_status='draft',new_status='submitted',company='co',year='fy',before_sha256='0'*64,after_sha256='1'*64)
    snap={'workspaces':{wid:{'state':state,'revision':rev}},'tables':{'pilot_record_events':{'rows':1}},
          'identity':{'users':{uid:{'active':True,'admin':False}},'memberships':[(wid,uid,'editor')],'actor_counts':{}},
          'review_inventory':{'events':[proof],'record_events_total':1}}
    return rm.prepare(snap,wid,binding(snap,wid,uid))


def target_test(conn,plan):
    company,values=rm.target_values(conn,plan)
    assert len(values)==1 and values[0]['actor_id']==101 and values[0]['previous_status']=='draft' and values[0]['new_status']=='submitted'
    invoice=values[0]['record_id']
    status=lambda:conn.execute(text('SELECT validation_status FROM operations.invoice WHERE id=:id'),{'id':invoice}).scalar_one()
    assert status()=='draft'
    rm.verify_references(conn,company,values)
    for changes in (dict(entity_schema='pg_catalog',entity_table='pg_class'),
                    dict(entity_schema='core',entity_table='company'),
                    dict(entity_table='nonexistent'),dict(record_id=999999999),
                    dict(actor_id=999999999),dict(company_id=company+1)):
        reject(rm.verify_references,conn,company,[dict(values[0],**changes)])
    for sql in ("UPDATE core.app_user SET active=0 WHERE id=101", "DELETE FROM core.company_access", "UPDATE core.organization_member SET active=0", "UPDATE pilot_bridge.projection_manifest SET source_revision=source_revision+1", "UPDATE pilot_bridge.source_map SET row_sha256='wrong' WHERE target_table='operations.invoice'", "UPDATE operations.invoice SET validation_status='approved'"):
        with conn.begin_nested() as sp:
            conn.execute(text(sql));reject(rm.target_values,conn,plan);sp.rollback()
    expected=rm._insert_synthetic(conn,company,values)
    assert rm.verify(conn,company,expected)=={'rows_checked':1,'fields_checked':9}
    reject(rm._insert_synthetic,conn,company,values)
    with conn.begin_nested() as sp:
        conn.execute(text('UPDATE core.app_user SET active=0 WHERE id=101'))
        reject(rm.verify,conn,company,expected)
        sp.rollback()
    for sql in ("UPDATE workflow.review_event SET record_id=999", "UPDATE workflow.review_event SET entity_table='payment'", "UPDATE workflow.review_event SET actor_id=102", "UPDATE workflow.review_event SET previous_status='reviewed'", "UPDATE workflow.review_event SET new_status='approved'", "UPDATE workflow.review_event SET comment='Invented'", "UPDATE workflow.review_event SET occurred_at='2026-03-01T00:00:00+00:00'", "DELETE FROM workflow.review_event"):
        with conn.begin_nested() as sp:
            conn.execute(text(sql));reject(rm.verify,conn,company,expected);sp.rollback()
    assert status()=='draft' and rm.verify(conn,company,expected)['rows_checked']==1


def sqlite_target(engine,plan):
    with engine.begin() as conn:
        for ddl in ('CREATE TABLE core.app_user(id INTEGER PRIMARY KEY,external_subject TEXT NOT NULL UNIQUE,active INTEGER NOT NULL)', 'CREATE TABLE core.organization_member(organization_id INTEGER,user_id INTEGER,role_code TEXT,active INTEGER,PRIMARY KEY(organization_id,user_id,role_code))','CREATE TABLE core.company_access(organization_id INTEGER,company_id INTEGER,user_id INTEGER,role_code TEXT,PRIMARY KEY(company_id,user_id,role_code))','CREATE TABLE workflow.review_event(id INTEGER PRIMARY KEY,company_id INTEGER,entity_schema TEXT,entity_table TEXT,record_id INTEGER,actor_id INTEGER,previous_status TEXT,new_status TEXT,comment TEXT,occurred_at TEXT)'):
            conn.execute(text(ddl))
        co=conn.execute(text('SELECT id FROM core.company')).scalar_one()
        conn.execute(text("INSERT INTO core.app_user VALUES(101,'rc22-synthetic-review',1)"))
        conn.execute(text("INSERT INTO core.organization_member VALUES(1,101,'analyst',1)"))
        conn.execute(text("INSERT INTO core.company_access VALUES(1,:c,101,'analyst')"),{'c':co})
    with engine.connect() as conn:
        tx=conn.begin()
        try:target_test(conn,plan)
        finally:tx.rollback()
    with engine.connect() as conn:assert conn.execute(text('SELECT count(*) FROM workflow.review_event')).scalar_one()==0
    print('PASS 6 SQL identity/provenance conflicts, 8 altered histories, rollback without status or ACL change')


def workflow_bindings(snap, wid, uid):
    from backend import identity_migration as logs
    review = binding(snap,wid,uid)
    link = dict(review['links'][0], directory_id='mission-collaborator')
    return {'review_history': review,
            'work_log': dict(workspace_id=wid, source_digest=logs.digest(snap,wid), links=[link])}


def durable_recipe(root, source, snap, wid, ids, bindings):
    """Dedicated, previously empty local v4-migration profile only."""
    from unittest.mock import patch
    from sqlalchemy import create_engine
    from sqlalchemy.engine import URL
    from sqlalchemy.exc import DBAPIError
    from backend import archive_projection, combined_transaction_rehearsal as combined
    from backend import normalized_journal_rehearsal as journal, unified_projection
    from backend.archive_key import init_key
    from backend.encrypted_backup import provision

    if not __debug__ or os.getenv('PGHOST') != '127.0.0.1':
        raise ValueError('Dedicated local database required')
    target = URL.create('postgresql+psycopg', username=os.environ['PGUSER'],
        password=os.environ['PGPASSWORD'], host=os.environ['PGHOST'],
        port=int(os.environ['PGPORT']), database=os.environ['PGDATABASE'])
    engine = create_engine(target, hide_parameters=True)
    archive_projection._recipe_engine(engine)
    scratch, archives = root/'scratch', root/'archives'
    for folder in (scratch, archives):
        folder.mkdir(mode=0o700)
    archive = archives/'workflow.dfb'
    with patch.dict(os.environ, DIAVIFIN_BACKUP_KEY_FILE=str(root/'backup.key'),
                    DIAVIFIN_ARCHIVE_KEY_FILE=str(root/'vault.key')):
        init_key()
        provision()
        mp.create(source, archive, scratch)
        item = snap['workspaces'][wid]
        rev = item['revision']
        args = (engine, archive, scratch, source, wid, rev)
        def publish(links=bindings):
            return workflow.publish_from_archive(*args, links, confirm_disposable=True)
        try:
            with engine.begin() as conn:
                conn.execute(text('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY'))
                journal._guard(conn)
                assert conn.connection.driver_connection.info.hostaddr == '127.0.0.1'
                assert conn.execute(text('SELECT count(*) FROM core.organization')).scalar_one() == 0
            unified_projection.apply_synthetic(item['state'], wid, rev, target, org_code='WORKFLOW_DEMO')
            reject(workflow.publish_from_archive, *args, bindings)
            reject(lambda: workflow.publish_from_archive(*args[:-1], rev-1, bindings, confirm_disposable=True))
            reject(publish)  # No target user exists yet.
            with engine.begin() as conn:
                org, co = conn.execute(text('SELECT organization_id,id FROM core.company')).one()
                uid = conn.execute(text("INSERT INTO core.app_user(external_subject,email,display_name) "
                    "VALUES('rc22-synthetic-review','work@example.invalid','Synthetic') RETURNING id")).scalar_one()
                conn.execute(text("INSERT INTO core.organization_member VALUES(:o,:u,'analyst',true)"), {'o':org,'u':uid})
            reject(publish)  # Membership without company access.
            with engine.begin() as conn:
                conn.execute(text("INSERT INTO core.company_access VALUES(:o,:c,:u,'analyst')"), {'o':org,'c':co,'u':uid})
                before = combined._acl(conn)
            original_write = workflow._write
            def inject(connection, plans, values):
                original_write(connection, plans, values)
                assert connection.execute(text('SELECT count(*) FROM workflow.work_log')).scalar_one() == 2
                assert connection.execute(text('SELECT count(*) FROM workflow.review_event')).scalar_one() == 1
                connection.execute(text('DELETE FROM core.company_access'))
            with patch.object(workflow, '_write', side_effect=inject) as fail:
                reject(publish)
                fail.assert_called_once()
            def change_invoice(connection, plans, values):
                original_write(connection, plans, values)
                connection.execute(text("UPDATE operations.invoice SET validation_status='validated'"))
            with patch.object(workflow, '_write', side_effect=change_invoice) as fail:
                reject(publish)
                fail.assert_called_once()
            with engine.connect() as conn:
                assert combined._acl(conn) == before
                assert conn.execute(text('SELECT to_regclass(:t)'), {'t':workflow.REGISTRY}).scalar_one() is None
                for table in ('workflow.work_log','workflow.review_event'):
                    assert conn.execute(text('SELECT count(*) FROM '+table)).scalar_one() == 0
            proof = publish()
            assert proof['components'] == {'work_log':{'rows_checked':2,'fields_checked':28},
                                           'review_history':{'rows_checked':1,'fields_checked':9}}
            assert proof['publication_committed'] and proof['fresh_connection_verified']
            assert not any(proof[k] for k in ('permissions_transferred','credentials_exported',
                       'approval_replayed','production_authorized','historical_authorization_verified'))
            reject(publish)
            with engine.begin() as conn:
                conn.execute(text('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ'))
                journal._guard(conn)
                assert combined._acl(conn) == before
                assert set(conn.execute(text('SELECT validation_status FROM operations.invoice')).scalars()) == {'draft'}
                rows = conn.execute(text('SELECT * FROM '+workflow.REGISTRY)).all()
                assert len(rows)==3
                for token in (ids['editor'], 'rc22-synthetic-review', 'mission-collaborator', 'log-test-1'):
                    assert token not in repr(rows) and token not in json.dumps(proof)
                assert conn.execute(text('SELECT minutes FROM workflow.work_log ORDER BY minutes NULLS LAST')).scalars().all() == [0,None]
                for statement in ('INSERT INTO {t} SELECT * FROM {t}', 'UPDATE {t} SET source_revision=0',
                                  'DELETE FROM {t}', 'TRUNCATE TABLE {t}'):
                    sp = conn.begin_nested()
                    try:
                        conn.execute(text(statement.format(t=workflow.REGISTRY)))
                    except DBAPIError as exc:
                        assert exc.orig.sqlstate == '55000'
                    else:
                        raise AssertionError('Workflow identity mutation accepted')
                    finally:
                        sp.rollback()
                for change in ('UPDATE core.app_user SET active=false', 'DELETE FROM core.company_access',
                               'UPDATE workflow.work_log SET minutes=10',
                               "UPDATE workflow.review_event SET comment='Invented'",
                               'ALTER TABLE '+workflow.REGISTRY+' DISABLE TRIGGER workflow_identity_immutable',
                               'GRANT SELECT (source_token) ON '+workflow.REGISTRY+' TO PUBLIC'):
                    with conn.begin_nested() as sp:
                        conn.execute(text(change))
                        reject(lambda: workflow._project(conn,snap,wid,False,bindings=bindings))
                        sp.rollback()
            engine.dispose()
            assert workflow.verify_from_archive(*args, bindings)['mapping_sha256'] == proof['mapping_sha256']
            assert not list(scratch.iterdir())
            print('PASS work logs and review history, 37 fields, independent readback, rollback after ACL change, no approval replay')
        finally:
            engine.dispose()


def main():
    with tempfile.TemporaryDirectory() as td:
        db,ids,clients,wid,url,_=populate(td);a,e=clients['admin'],clients['editor'];current=lambda:a.get(url).raise_for_status().json()
        for entry in current()['state']['rows']['accounting.journal_entry']:
            for who,action in ((e,'submit'),(a,'review'),(a,'approve')):
                who.post(url+'/accounting-ledger/entries/'+entry['id']+'/action',headers=H,json={'revision':current()['revision'],'action':action}).raise_for_status()
        raw=current();invoice=raw['state']['rows']['operations.invoice'][0];rid=invoice['id'];invoice['status']='submitted'
        e.patch(url+'/records',headers=H,json={'base_revision':raw['revision'],'changes':[dict(form_code='operations.invoice',record=invoice,expected_revision=raw['row_revisions'][rid])]}).raise_for_status()
        with sqlite3.connect(db) as conn:created,rev=conn.execute("SELECT created,revision FROM pilot_record_events WHERE workspace_id=? AND record_id=? AND action='submitted'",(wid,rid)).fetchone()
        from tests.test_mission_projection_v4rc22 import add_mission
        raw=current();state=add_mission(raw['state']);state['rows'][rm.FORM]=[catalogue(rid,ids['editor'],created)]
        work = dict(task_id='task-test',collaborator_id='mission-collaborator',
                    work_date='2026-02-05',summary='Synthetic work')
        state['rows']['workflow.work_log']=[row('log-test-1',dict(work, minutes=0),'co','fy'),
                                            row('log-test-2',work,'co','fy')]
        a.put(url,headers=H,json={'revision':raw['revision'],'state':state}).raise_for_status()
        raw=current();state=raw['state'];head=raw['revision'];c._engine.dispose();c._engine=None
        folder=Path(td)/'frozen';folder.mkdir(mode=0o700);source=folder/'source.sqlite3';backup(db,source);source.chmod(0o600)
        before=fingerprint(source);snap=mp.full_snapshot(source);report=rm.inventory(snap)
        assert report['counts']=={'native_transitions_matched_to_versions':1,'catalogue_rows':1,'archived_catalogue_rows':0},report
        assert not report['historical_authorization_verified'] and not report['approval_replayed'] and fingerprint(source)==before
        assert mp.report(snap,'0'*64)['review_inventory']==report
        inspected=rm.inspect_frozen(source);assert inspected['source_unchanged'] and inspected['counts']==report['counts'] and not inspected['postgresql_executed']
        assert ids['editor'] not in json.dumps(report) and rid not in json.dumps(report)
        bound=binding(snap,wid,ids['editor']);plan=rm.prepare(snap,wid,bound);assert plan['report']['counts']=={'source_rows':1,'candidate_rows':1},plan['report']
        assert plan['rows'][0]['native_revision']==rev
        for change in (lambda x:x.update(source_digest='0'*64),lambda x:x.update(workspace_id='other'),lambda x:x['links'][0].update(pilot_user_id=ids['outside']),lambda x:x['links'].append(copy.deepcopy(x['links'][0])),lambda x:x['links'][0].update(external_subject='')):
            bad=copy.deepcopy(bound);change(bad);reject(rm.prepare,snap,wid,bad)
        bad=copy.deepcopy(snap);bad['identity']['users'][ids['editor']]['active']=False;reject(rm.prepare,bad,wid,binding(bad,wid,ids['editor']))
        cases=[({'entity_schema':'treasury'},'dependency_preserve'),({'entity_table':'payment'},'dependency_preserve'),({'record_id':'missing'},'dependency_preserve'),({'actor_id':ids['outside']},'identity_preserve'),({'previous_status':'reviewed'},'invalid_preserve'),({'new_status':'approved'},'invalid_preserve'),({'occurred_at':'2026-01-01'},'invalid_preserve'),({'occurred_at':'2026-01-01T00:00:00Z'},'unproven_or_ambiguous_preserve'),({'comment':'Unsupported comment'},'comment_preserve'),({'unknown':'value'},'invalid_preserve')]
        for change,reason in cases:
            bad=copy.deepcopy(snap);bad['workspaces'][wid]['state']['rows'][rm.FORM][0]['values'].update(change)
            result=rm.prepare(bad,wid,binding(bad,wid,ids['editor']))['report']['counts'];assert result[reason]==1 and not result.get('candidate_rows'),result
        bad=copy.deepcopy(snap);duplicate=copy.deepcopy(bad['workspaces'][wid]['state']['rows'][rm.FORM][0]);duplicate['id']='review-copy';bad['workspaces'][wid]['state']['rows'][rm.FORM].append(duplicate)
        assert rm.prepare(bad,wid,binding(bad,wid,ids['editor']))['report']['counts']['duplicate_preserve']==2
        bad=copy.deepcopy(snap);bad['workspaces'][wid]['state']['rows'][rm.FORM][0]['deleted']=True;assert rm.prepare(bad,wid,binding(bad,wid,ids['editor']))['report']['counts']['archived_preserve']==1
        bad=copy.deepcopy(snap);bad['review_inventory']['events'][0]['created']+=1;reject(rm.prepare,bad,wid,bound)
        bad=copy.deepcopy(snap);bad['review_inventory']['events'].append(copy.deepcopy(bad['review_inventory']['events'][0]));reject(rm.inventory,bad)
        damaged=folder/'tampered.sqlite3';backup(source,damaged);damaged.chmod(0o600)
        # Alter a native event actor (still valid FK) without changing the historical revision.
        with sqlite3.connect(damaged) as conn:conn.execute('UPDATE pilot_record_events SET actor_id=? WHERE workspace_id=? AND record_id=? AND revision=?',(ids['viewer'],wid,rid,rev))
        # The restore boundary now rejects this file before any inventory
        # can be used for migration. It must leave the evidence intact.
        tamper_hash=fingerprint(damaged)
        try:
            mp.full_snapshot(damaged)
        except ValueError as exc:
            assert 'auteur' in str(exc),str(exc)
        else:
            raise AssertionError('Corrupt historical evidence accepted')
        assert fingerprint(damaged)==tamper_hash and fingerprint(source)==before
        # Independently test the domain classifier on a read-only synthetic
        # fixture. No target is provisioned from this negative test.
        corrupt=copy.deepcopy(snap)
        with sqlite3.connect(damaged.as_uri()+'?mode=ro',uri=True) as conn:
            conn.row_factory=sqlite3.Row
            conn.execute('PRAGMA query_only=ON')
            corrupt['review_inventory']=rm.capture(conn,corrupt['workspaces'])
        assert fingerprint(damaged)==tamper_hash
        assert not corrupt['review_inventory']['events']
        assert rm.prepare(corrupt,wid,binding(corrupt,wid,ids['editor']))['report']['counts']['unproven_or_ambiguous_preserve']==1
        bindings=workflow_bindings(snap,wid,ids['editor'])
        plans=workflow._plans(snap,wid,bindings)
        assert len(plans['work_log']['rows'])==2 and len(plans['review_history']['rows'])==1
        reject(workflow._plans,snap,wid,{})
        for key in ('work_log','review_history'):
            bad=copy.deepcopy(bindings);bad[key]['links']=[]
            reject(workflow._plans,snap,wid,bad)
        for field,value in (('pilot_user_id',ids['viewer']),('external_subject','different')):
            bad=copy.deepcopy(bindings);bad['work_log']['links'][0][field]=value
            reject(workflow._plans,snap,wid,bad)
        if '--persist-workflow' in sys.argv:
            durable_recipe(Path(td).resolve(),source,snap,wid,ids,bindings)
            assert fingerprint(source)==before
        local_transaction_adapter(state,wid,head,lambda engine:sqlite_target(engine,plan))
        print('PASS verified server transition, 10 invalid catalogue cases, duplicate/archived preservation, stale binding, actor tampering, private inventory; no approval replay')

if __name__=='__main__':main()
