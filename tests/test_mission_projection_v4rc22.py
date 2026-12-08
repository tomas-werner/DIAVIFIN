"""RC22: mission/task documentary projection; identity and review history stay private."""
import copy
import sys
import tempfile
from pathlib import Path
from sqlalchemy import text
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from backend import collaboration as c, unified_projection as u, unified_read as reader
from backend import cutover_readiness as cut
from tests.test_operational_bi_v4rc8 import populate
from tests.test_unified_projection_rc312 import local_transaction_adapter
from tests.test_records import row, H

MISSION='workflow.mission'
TASK='workflow.task'

def add_mission(state):
    rows=state['rows']
    rows.setdefault('local.collaborator',[]).append(row('mission-collaborator',dict(code='000009',name='Synthetic coordinator',email='mission@example.invalid',active=True)))
    rows.setdefault(MISSION,[]).append(row('mission-test',dict(code='000012',label='Controle de recette',description='Livrables documentaires',start_on='2026-02-01',due_on='2026-12-31',status='in_progress'),'co','fy'))
    rows.setdefault(TASK,[]).append(row('task-test',dict(mission_id='mission-test',collaborator_id='mission-collaborator',period_id='wrong-period',module_code='accounting',label='Controle des comptes',description='Controle documentaire',start_on='2026-02-03',due_on='2026-02-28',priority=4,status='done'),'co','fy'))
    return state

def rejects(state,wid,rev,mutate):
    invalid=copy.deepcopy(state);mutate(invalid['rows'])
    try:u.prepare(invalid,wid,rev)
    except ValueError:return
    raise AssertionError('Invalid mission/task accepted')

def main():
    with tempfile.TemporaryDirectory() as td:
        _,_,cl,wid,url,_=populate(td)
        a,e=cl['admin'],cl['editor'];current=lambda:a.get(url).raise_for_status().json()
        for entry in current()['state']['rows']['accounting.journal_entry']:
            for who,action in ((e,'submit'),(a,'review'),(a,'approve')):
                who.post(url+'/accounting-ledger/entries/'+entry['id']+'/action',headers=H,json={'revision':current()['revision'],'action':action}).raise_for_status()
        raw=current();s=add_mission(copy.deepcopy(raw['state']));rev=raw['revision']
        e.put(url,headers=H,json={'revision':rev,'state':s}).raise_for_status()
        raw=current();s,rev=raw['state'],raw['revision'];p=u.prepare(s,wid,rev)
        report=p['report']['mission_projection'];assert report=={'projected':1,'preserved':{},'dependent_tasks_preserved':0,'user_identity_transferred':False,'approvals_transferred':False}
        m,t=[r for r in p['legacy']['extra'] if r['table'] in (MISSION,TASK)]
        assert m['values']['code']=='000012' and m['references']=={'fiscal_year_id':'fy'}
        assert t['references']['mission_id']=='mission-test' and t['references']['collaborator_id']=='mission-collaborator'
        assert m['values']['validation_status']==t['values']['validation_status']=='draft' and 'coordinator_id' not in m['values'] and 'assigned_to' not in t['values']
        assert a.get(url+'/unified-projection').raise_for_status().json()==p['report'] and e.get(url+'/unified-projection').status_code==403
        assert cut.inventory(s,wid,rev)['mission_projection']==report
        preserved=copy.deepcopy(s);preserved['rows'][MISSION][0]['values']['coordinator_id']='mission-collaborator'
        pp=u.prepare(preserved,wid,rev);r=pp['report']['mission_projection']
        assert r['projected']==0 and r['preserved']=={'coordinator_identity_unmapped':1} and r['dependent_tasks_preserved']==1
        assert all(pp['report']['coverage']['by_form'][f]['unmapped']==1 for f in (MISSION,TASK))
        approved=copy.deepcopy(s);approved['rows'][MISSION][0]['status']='approved';approved['rows'][TASK][0]['status']='approved'
        assert all(r['values']['validation_status']=='draft' and r['source_status']=='approved' for r in u.prepare(approved,wid,rev)['legacy']['extra'] if r['table'] in (MISSION,TASK))
        cases=(
            lambda r:r[MISSION][0]['values'].update(code=''),
            lambda r:r[MISSION][0]['values'].update(label=''),
            lambda r:r[MISSION][0]['values'].update(status='approved'),
            lambda r:r[MISSION][0]['values'].update(start_on='2026-02-30'),
            lambda r:r[MISSION][0]['values'].update(due_on='2026-01-31'),
            lambda r:r[MISSION][0]['values'].update(unknown='keep'),
            lambda r:r[MISSION][0].update(company='other'),
            lambda r:r[MISSION][0].update(year='outside'),
            lambda r:r[MISSION].append({**copy.deepcopy(r[MISSION][0]),'id':'duplicate'}),
            lambda r:r[MISSION][0].update(deleted=True),
            lambda r:r[TASK][0]['values'].update(mission_id='missing'),
            lambda r:r[TASK][0]['values'].update(mission_id='cash'),
            lambda r:r[TASK][0]['values'].update(assigned_to=123),
            lambda r:r[TASK][0]['values'].update(source_document_id='unmapped-doc'),
            lambda r:r[TASK][0]['values'].update(priority=6),
            lambda r:r[TASK][0]['values'].update(period_id='missing'),
            lambda r:r[TASK][0]['values'].update(collaborator_id='cash'),
            lambda r:r[TASK][0].update(company='other'),
            lambda r:r[TASK][0].update(year='outside'),
            lambda r:(r['core.fiscal_year'].append(row('fy-other',dict(label='2027',start_date='2027-01-01',end_date='2027-12-31',closed=False),'co')),r[MISSION][0].update(year='fy-other')),
        )
        for case in cases:rejects(s,wid,rev,case)
        def check(engine):
            with engine.begin() as conn:
                proof=reader.read_verified(conn,s,wid,rev)['evidence']['migration_readback']
                assert proof['tables_checked']==99 and all(proof['rows_by_table'][f]==1 for f in (MISSION,TASK))
                assert conn.execute(text('SELECT m.code,m.coordinator_id,m.validation_status,t.assigned_to,t.validation_status,t.priority FROM workflow.task t JOIN workflow.mission m ON (t.company_id,t.fiscal_year_id,t.mission_id)=(m.company_id,m.fiscal_year_id,m.id)')).one()==('000012',None,'draft',None,'draft',4)
                for sql in ('UPDATE workflow.mission SET code=\'12\'', 'UPDATE workflow.mission SET coordinator_id=999','UPDATE workflow.mission SET fiscal_year_id=999','UPDATE workflow.mission SET validation_status=\'approved\'','UPDATE workflow.mission SET due_on=\'2026-11-30\'','UPDATE workflow.task SET mission_id=999','UPDATE workflow.task SET collaborator_id=999','UPDATE workflow.task SET assigned_to=999','INSERT INTO workflow.mission(company_id,id) VALUES(1,999)'):
                    tx=conn.begin_nested()
                    try:
                        conn.execute(text(sql))
                        try:reader.read_verified(conn,s,wid,rev);raise AssertionError('Changed target accepted '+sql)
                        except ValueError:pass
                    finally:tx.rollback()
                assert conn.execute(text('SELECT count(*) FROM accounting.journal_entry')).scalar_one()==0
                print('PASS mission readback:',proof['tables_checked'],'tables;',proof['rows_checked'],'rows;',proof['fields_checked'],'fields')
        local_transaction_adapter(s,wid,rev,readback=check)
        assert current()['state']==raw['state'] and current()['revision']==rev
        c._engine.dispose();c._engine=None
        print('PASS mission/task: 20 invalid source cases, 9 target alterations; unresolved coordinator and dependent task preserved; no identity or approval transferred')
if __name__=='__main__':main()
