"""One sealed source, six staged tables and atomic rollback; local toy SQL only."""
import copy
import hashlib
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch
from sqlalchemy import event,text
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from backend import (combined_transaction_rehearsal as combined, collaboration as c,
                     identity_migration as identity, document_migration as documents,
                     review_migration as reviews, normalized_journal_rehearsal as journal)
from tests.test_operational_bi_v4rc8 import populate
from tests.test_accounting_cutover_preflight_v4rc22 import fixture as preflight_fixture
from tests.test_mission_projection_v4rc22 import add_mission
from tests.test_document_migration_v4rc22 import catalogue as doc_catalogue, NAME, DATA
from tests.test_review_migration_v4rc22 import catalogue as review_catalogue
from tests.test_normalized_journal_rehearsal_v4rc22 import extend_fixture
from tests.test_unified_projection_rc312 import local_transaction_adapter
from tests.test_records import row,H


WORK_UID='synthetic-pilot-user'; REVIEW_UID='synthetic-review-actor'
WORK_SUBJECT='rc22-synthetic-worklog'; REVIEW_SUBJECT='rc22-synthetic-review'


def fixture(state,wid,rev):
    """Shared synthetic source and bindings for both local and physical PG tests."""
    s=copy.deepcopy(state)
    s['rows'][identity.FORM]=[row('pg-work-log',dict(task_id='task-test',collaborator_id='mission-collaborator',work_date='2026-02-05',summary='Recette documentaire',minutes=0),'co','fy')]
    s['rows'][documents.FORM]=[doc_catalogue()]
    did='synthetic-document-id';created=1770000000
    d=dict(workspace_id=wid,id=did,name=NAME,category='other',scope='team',reference='',record_id='doc-test',year_id='fy',sha256=hashlib.sha256(DATA).hexdigest(),size=len(DATA),media_type='application/pdf',created=created,actor_id='synthetic-actor',withdrawn=False)
    rid=s['rows']['operations.invoice'][0]['id']
    s['rows'][reviews.FORM]=[review_catalogue(rid,REVIEW_UID,created)]
    proof=dict(workspace_id=wid,record_id=rid,revision=rev,form='operations.invoice',actor_id=REVIEW_UID,created=created,previous_status='draft',new_status='submitted',company='co',year='fy',before_sha256='0'*64,after_sha256='1'*64)
    snap={'workspaces':{wid:{'state':s,'revision':rev}},'tables':{t:{'rows':1} for t in ('pilot_vault_documents','pilot_vault_events','pilot_record_events')},'integrity':{'documents_verified':1},'document_inventory':{'documents':[d],'events':1},'identity':{'users':{uid:{'active':True,'admin':False} for uid in (WORK_UID,REVIEW_UID)},'memberships':[(wid,uid,'editor') for uid in (WORK_UID,REVIEW_UID)],'actor_counts':{}},'review_inventory':{'events':[proof],'record_events_total':1}}
    snap['identity']['task_eligible']=[(wid,WORK_UID)]
    bindings={key:dict(workspace_id=wid,source_digest=module.digest(snap,wid),links=links) for key,module,links in (
        ('work_log',identity,[dict(directory_id='mission-collaborator',pilot_user_id=WORK_UID,external_subject=WORK_SUBJECT)]),
        ('document_metadata',documents,[dict(source_id='doc-test',vault_id=did)]),
        ('review_history',reviews,[dict(pilot_user_id=REVIEW_UID,external_subject=REVIEW_SUBJECT)]))}
    return snap,bindings


def reject(fn,*args):
    try:fn(*args)
    except ValueError:return
    raise AssertionError('Expected refusal')


def exercise(conn,snap,wid,bindings,*,faults=True):
    baseline=copy.deepcopy(snap)
    assigned=any(t.get('pilot_assignee') for t in snap['workspaces'][wid]['state']['rows']['workflow.task'])
    before=combined._acl(conn)
    result=combined.rehearse(conn,snap,wid,bindings)
    assert result['rollback_verified'] and not result['production_authorized'] and result['staged_tables']==6
    assert result['components']['work_log']['assignments_verified']==int(assigned)
    if assigned:
        assert conn.scalar(text('SELECT count(*) FROM workflow.task WHERE assigned_to IS NOT NULL'))==0
        revoked=copy.deepcopy(snap);revoked['identity']['task_eligible']=[]
        changed=copy.deepcopy(bindings)
        for key,(module,_) in combined.COMPONENTS.items():
            changed[key]['source_digest']=module.digest(revoked,wid)
        reject(combined.rehearse,conn,revoked,wid,changed)
        verify_bank=journal.verify_bank
        def lose_assignment(connection,expected):
            assert connection.execute(text('UPDATE workflow.task SET assigned_to=NULL WHERE assigned_to IS NOT NULL')).rowcount==1
            return verify_bank(connection,expected)
        with patch.object(journal,'verify_bank',side_effect=lose_assignment):
            try:combined.rehearse(conn,snap,wid,bindings)
            except ValueError as exc:assert 'Task assignment readback mismatch' in str(exc)
            else:raise AssertionError('Lost assignment accepted')
        combined._empty(conn);assert combined._acl(conn)==before
        assert conn.scalar(text('SELECT count(*) FROM workflow.task WHERE assigned_to IS NOT NULL'))==0
    assert result['normalized_rows_persisted']==0 and not result['historical_approval_transferred']
    assert all(result['components'][k]['rows_checked']==1 for k in combined.COMPONENTS)
    assert result['components']['journal']['entries_verified']==3 and result['components']['journal']['lines_verified']==6 and result['components']['journal']['bank_rows_verified']==1,result
    combined._empty(conn);assert combined._acl(conn)==before
    # Exercise all six component tables and all four registry tables in one
    # savepoint on both the local adapter and the physical PostgreSQL profile.
    state=snap['workspaces'][wid]['state'];rev=snap['workspaces'][wid]['revision']
    n=sum(len(state['rows'].get(form,[])) for form in (journal.ENTRY,journal.LINE))
    assert rev>=1
    revisions=[dict(source_revision=rev-1,source_state_sha256='a'*64,previous_revision=None,
        previous_state_sha256=None,journal_row_count=n,journal_event_count=0),
        dict(source_revision=rev,source_state_sha256=journal.b.state_digest(state),previous_revision=rev-1,
        previous_state_sha256='a'*64,journal_row_count=n,journal_event_count=0)]
    manifest=dict(workspace_id=wid,revisions=revisions)
    manifest['manifest_sha256']=journal.b.state_digest(manifest)
    selection=dict(revision=rev,year_id='fy',start_date='2026-01-01',end_date='2026-12-31')
    linked=combined.rehearse(conn,snap,wid,bindings,history_manifest=manifest,matching_selection=selection)
    jp=linked['components']['journal']
    assert linked['history_registry_included'] and linked['matching_handoff_included'] and linked['staged_registry_tables']==4
    assert jp['history_revisions_verified']==2 and jp['history_seal_verified'] and jp['history_mapping_head_bound']
    assert jp['mapped_current_entry_count']==3 and jp['mapped_current_line_count']==6
    assert jp['matching_handoff']['source_mapping_verified'] and jp['matching_handoff']['executable_requests']==0
    assert linked['rollback_verified'] and linked['normalized_rows_persisted']==0 and not linked['production_authorized']
    assert jp['history_mapping_fk_verified']==(conn.dialect.name=='postgresql')
    assert all(linked['components'][k]['rows_checked']==1 for k in combined.COMPONENTS)
    combined._empty(conn);journal._mapping_registry_absent(conn);journal._history_registry_absent(conn)
    assert combined._acl(conn)==before
    if faults:
        # Late failure must roll back every component, including both seals.
        def fail_after_seals(connection,*args):
            assert all(connection.execute(text('SELECT count(*) FROM '+table)).scalar_one()>0
                for table in (*combined.TABLES,journal.HISTORY_TABLE,journal.ENTRY_MAP,journal.LINE_MAP,journal.MAP_SEAL))
            raise ValueError('Injected final handoff failure')
        with patch.object(journal,'_verify_matching_handoff',side_effect=fail_after_seals):
            try:combined.rehearse(conn,snap,wid,bindings,history_manifest=manifest,matching_selection=selection)
            except ValueError as exc:assert 'Injected final handoff failure' in str(exc)
            else:raise AssertionError('Expected late handoff failure')
        combined._empty(conn);journal._mapping_registry_absent(conn);journal._history_registry_absent(conn)
        assert combined._acl(conn)==before
        for bad_history,bad_selection in ((None,selection),(manifest,dict(selection,revision=rev-1))):
            try:combined.rehearse(conn,snap,wid,bindings,history_manifest=bad_history,matching_selection=bad_selection)
            except ValueError:pass
            else:raise AssertionError('Expected history/selection refusal')
            combined._empty(conn);journal._mapping_registry_absent(conn);journal._history_registry_absent(conn)
        assert combined._acl(conn)==before
        # Mixed identities must fail even though each separate binding is valid.
        bad=copy.deepcopy(bindings);bad['review_history']['links'][0]['external_subject']=WORK_SUBJECT
        reject(combined.rehearse,conn,snap,wid,bad)
        bad=copy.deepcopy(bindings);bad['document_metadata']['source_digest']='0'*64
        reject(combined.rehearse,conn,snap,wid,bad)
        # Inject a late corruption after every table was populated. Assert six
        # tables really coexisted before readback rejected the changed row.
        verify=journal.verify_bank
        def corrupt(connection,expected):
            assert all(connection.execute(text('SELECT count(*) FROM '+t)).scalar_one()>0 for t in combined.TABLES)
            connection.execute(text('UPDATE treasury.reconciliation SET matched_amount_base=0.01'))
            return verify(connection,expected)
        with patch.object(journal,'verify_bank',side_effect=corrupt):reject(combined.rehearse,conn,snap,wid,bindings)
        combined._empty(conn);assert combined._acl(conn)==before
        # A mid-stage exception must also erase the previous staged components.
        insert=reviews._insert_synthetic
        def fail(connection,company,values):
            insert(connection,company,values);raise ValueError('Injected staging failure')
        with patch.object(reviews,'_insert_synthetic',side_effect=fail):reject(combined.rehearse,conn,snap,wid,bindings)
        combined._empty(conn);assert combined._acl(conn)==before
        assert combined.rehearse(conn,snap,wid,bindings)==result
    assert snap==baseline
    return result


def install_local_components(engine):
    # The journal fixture must already be installed. This helper also lets
    # the authenticated-archive test reuse the very same isolated projection.
    @event.listens_for(engine,'before_cursor_execute',retval=True)
    def translate(conn,cursor,statement,parameters,context,executemany):
        return statement.replace('documents.document','main.documents_document'),parameters
    with engine.begin() as conn:
        for ddl in ('CREATE TABLE core.app_user(id INTEGER PRIMARY KEY,external_subject TEXT NOT NULL UNIQUE,active INTEGER NOT NULL)', 'CREATE TABLE core.organization_member(organization_id INTEGER,user_id INTEGER,role_code TEXT,active INTEGER,PRIMARY KEY(organization_id,user_id,role_code))','CREATE TABLE core.company_access(organization_id INTEGER,company_id INTEGER,user_id INTEGER,role_code TEXT,PRIMARY KEY(company_id,user_id,role_code))'):
            conn.execute(text(ddl))
        for key,(mod,table) in combined.COMPONENTS.items():
            ints={'company_id','period_id','fiscal_year_id','task_id','collaborator_id','minutes','size_bytes','uploaded_by','actor_id','record_id','source_document_id','created_by','updated_by','row_version','confidential'}
            conn.execute(text('CREATE TABLE '+table+'(id INTEGER PRIMARY KEY,'+','.join(k+(' INTEGER' if k in ints else ' TEXT') for k in mod.COLS)+')'))
        co=conn.execute(text('SELECT id FROM core.company')).scalar_one()
        for uid,subject in ((101,WORK_SUBJECT),(102,REVIEW_SUBJECT)):
            conn.execute(text('INSERT INTO core.app_user VALUES(:u,:s,1)'),{'u':uid,'s':subject})
            conn.execute(text("INSERT INTO core.organization_member VALUES(1,:u,'analyst',1)"),{'u':uid})
            conn.execute(text("INSERT INTO core.company_access VALUES(1,:c,:u,'analyst')"),{'u':uid,'c':co})
def local_target(engine,snap,wid,bindings,*,additional_test=None):
    extend_fixture(engine)
    install_local_components(engine)
    with engine.begin() as conn:
        result=exercise(conn,snap,wid,bindings)
        assert not result['postgresql_executed']
    with engine.begin() as conn:combined._empty(conn)
    if additional_test is not None:additional_test(engine)


def main():
    with tempfile.TemporaryDirectory() as td:
        _,_,cl,wid,url,_=populate(td);a,e=cl['admin'],cl['editor'];current=lambda:a.get(url).raise_for_status().json()
        for ent in current()['state']['rows'][journal.ENTRY]:
            for who,action in ((e,'submit'),(a,'review'),(a,'approve')):
                who.post(url+'/accounting-ledger/entries/'+ent['id']+'/action',headers=H,json={'revision':current()['revision'],'action':action}).raise_for_status()
        raw=current();rev=raw['revision'];state=preflight_fixture(add_mission(copy.deepcopy(raw['state'])),wid,rev)
        next(t for t in state['rows']['workflow.task'] if t['id']=='task-test')['pilot_assignee']=WORK_UID
        snap,bindings=fixture(state,wid,rev);s=snap['workspaces'][wid]['state']
        local_transaction_adapter(s,wid,rev,lambda eng:local_target(eng,snap,wid,bindings))
        assert current()['revision']==rev
        c._engine.dispose();c._engine=None
    print('PASS common savepoint: six populated tables, exact readback, four refusals, late and mid-stage rollback, unchanged ACL and source.')
    print('SKIP PostgreSQL combined transaction: run isolated v4-migration profile')

if __name__=='__main__':main()
