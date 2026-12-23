"""Synthetic ACL integration: scoped reads, atomic policy update, concurrency and legacy compatibility."""
import os,sys,tempfile,copy,json
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from sqlalchemy import select
from unittest.mock import patch
from fastapi import HTTPException
from backend import collaboration as c,read_access as ra,write_access as wa
from backend.deployment import settings
from backend.restore_copy import restore_copy
from tests.test_business_integration_rc7 import setup,H,B
from tests.test_records import row

def fixture(td):
    db,ids,clients,wid,url,adm,_=setup(td);a=clients['admin'];old=a.get(url).json();s=old['state']
    s['rows']['core.fiscal_year'].append(row('fy27',{'label':'2027','start_date':'2027-01-01','end_date':'2027-12-31'},'co',''))
    s['rows']['core.period'].append(row('p27',{'fiscal_year_id':'fy27','period_type':'year','label':'2027','start_date':'2027-01-01','end_date':'2027-12-31'},'co','fy27'))
    s['rows']['accounting.statement_snapshot'].append(row('s27',{'period_id':'p27','label':'Synthetic 2027','revision':1},'co','fy27'))
    v=copy.deepcopy(s['rows']['accounting.statement_line'][0]['values']);v.update(snapshot_id='s27',line_label='SECRET-2027',amount='987654.00')
    s['rows']['accounting.statement_line'].append(row('r27',v,'co','fy27'))
    a.put(url,headers=H,json={'revision':old['revision'],'state':s}).raise_for_status()
    return db,ids,clients,wid,url,adm

def main():
  with tempfile.TemporaryDirectory() as td:
    db,ids,clients,wid,url,adm=fixture(td);a,e,v,o=[clients[n] for n in ('admin','editor','viewer','outside')]
    path=adm+'/access-matrix';target=adm+'/members/'+ids['editor']+'/access-matrix';family=wa.catalog()[0]['accounting.statement_line'];forms={'accounting.statement_line':sorted(ra.EDIT_FIELDS),'accounting.account':['name']}
    def member(uid=ids['editor']):
        q=a.get(path);q.raise_for_status();return next(m for m in q.json()['members'] if m['id']==uid)
    def result(body,expected=200,t=a,endpoint=target,headers=H):
        q=t.put(endpoint,headers=headers,json=body);assert q.status_code==expected,(q.status_code,q.text,expected);return q.json()
    def payload(m,years=['fy'],snapshot=None):return {'expected_digest':m['digest'],'confirm':True,'read':{'mode':'filtered','forms':forms,'approved_only':False,'edit_snapshot':snapshot,'years':years},'write':{'families':{family:['edit']},'special':[]}}
    assert e.get(path).status_code==403 and o.get(path).status_code==403
    data=a.get(path).json()
    assert len({f['code'] for f in data['standard_forms']})==115 and not data['budget_path']
    assert sum(f['protected'] for f in data['standard_forms'])==8
    assert set(f['code'] for f in data['standard_forms'] if f['grid_edit'])=={
        'core.establishment','core.cost_center','core.project','operations.warehouse','operations.party','operations.item'}
    assert 'SECRET-2027' not in json.dumps(data)
    base=a.get(url).json();m=member();assert m['role']=='editor' and 'WRITE_UNRESTRICTED' in m['warnings'] and 'review' not in m['effective_row_ceiling'][family]
    b=payload(m);result(b,403,t=e);result(b,403,headers={});assert member()['digest']==m['digest']
    invalid=copy.deepcopy(b);invalid['read']['years']=['other-dossier'];result(invalid,422);assert member()['digest']==m['digest']
    invalid=copy.deepcopy(b);invalid['read']['mode']='full';invalid['read']['forms']={};result(invalid,422)
    invalid=copy.deepcopy(b);invalid['write']['families']={'bad':['edit']};result(invalid,422)
    invalid=copy.deepcopy(b);invalid['confirm']=False;result(invalid,422)
    assert member()['digest']==m['digest']
    # Simulate a failure after the first policy insert, during the second audit event.
    original_event=c.admin_event
    def fail_second(conn,actor,action,target):
        if action=='write_policy_set':raise HTTPException(503,'Synthetic rollback')
        return original_event(conn,actor,action,target)
    with patch.object(c,'admin_event',fail_second):result(b,503)
    assert member()['digest']==m['digest'] and not member()['read_explicit'] and not member()['write_explicit']
    saved=result(b);assert saved['read_explicit'] and saved['write_explicit'] and saved['read']['years']==['fy'] and not saved['effective_row_ceiling'] and not saved['partial_amount_edit'];assert a.get(url).json()==base
    result(b,409)
    def rows(t=e,code='accounting.statement_line',**kwargs):
        q=t.get(url+'/filtered/records',params={'form_code':code,**kwargs});q.raise_for_status();return q.json()
    rr=rows(limit=1);assert rr['total']==3 and len(rr['rows'])==1 and 'SECRET-2027' not in json.dumps(rr)
    assert rows(offset=2,limit=1)['total']==3 and rows(offset=3,limit=1)['rows']==[]
    assert rows(code='accounting.account')['total']==0
    assert e.get(url).status_code==403 and e.get(url+'/history').status_code==403 and e.get(url+'/vault').status_code==403
    assert e.get(url+'/direction-cockpit').status_code in (403,404)
    # Old UI cannot accidentally remove the year restriction.
    legacy=adm+'/members/'+ids['editor']+'/read-policy'
    q=a.put(legacy,headers=H,json={'mode':'full'});assert q.status_code==409,q.text
    assert member()['digest']==saved['digest']
    # One invalid half of a joint update cannot modify either policy.
    bad=payload(saved,['fy27'],'target');result(bad,422);assert member()['digest']==saved['digest']
    # Grant existing RC7 partial editor on the selected year and snapshot.
    saved=result(payload(saved,['fy'],'target'));assert saved['partial_amount_edit']
    rr=rows();assert rr['total']==2 and all(rr['edit_tokens']);tok=rr['edit_tokens'][0]
    original_lock=c.lock_accounts
    def expire(conn,*uids):
        original_lock(conn,*uids)
        conn.execute(c.sessions.update().where(c.sessions.c.user_id.in_(uids)).values(expires=1))
    with patch.object(c,'lock_accounts',expire):
        for endpoint in (B+'/admin/read-policies',B+'/admin/write-policies',url+'/write-policy',url+'/workflow-policy'):
            assert a.get(endpoint).status_code==401,endpoint
        assert e.get(url+'/filtered').status_code==401
        assert e.get(url+'/filtered/records',params={'form_code':'accounting.statement_line'}).status_code==401
        assert e.patch(url+'/filtered/amount',headers=H,json={'token':tok,'amount':'12'}).status_code==401
    from backend.workflow_builder import admin_lock
    def expire_admin(conn,wid,user):
        space=admin_lock(conn,wid,user)
        conn.execute(c.sessions.update().where(c.sessions.c.user_id==user['id']).values(expires=1))
        return space
    with patch('backend.access_matrix.admin_lock',expire_admin),patch('backend.workflow_builder.admin_lock',expire_admin):
        assert a.get(path).status_code==401 and a.get(adm+'/workflow-policy').status_code==401
    assert rows()['rows']==rr['rows'] and member()['digest']==saved['digest']
    # An administrator changes the year and target atomically; previous token fails.
    new=result(payload(saved,['fy27'],'s27'));assert new['partial_amount_edit'];assert rows()['total']==1 and rows()['rows'][0]['line_label']=='SECRET-2027'
    q=e.patch(url+'/filtered/amount',headers=H,json={'token':tok,'amount':'12'});assert q.status_code==409,q.text
    token=rows()['edit_tokens'][0];e.patch(url+'/filtered/amount',headers=H,json={'token':token,'amount':'11.25'}).raise_for_status();assert rows()['rows'][0]['amount']=='11.25'
    result(payload(new,['fy27'],'s27'),409) # financial revision changed
    current=member();a.put(adm+'/members',headers=H,json={'user_id':ids['editor'],'role':'viewer'}).raise_for_status();result(payload(current,['fy27']),409)
    assert not member()['partial_amount_edit']
    assert e.patch(url+'/filtered/amount',headers=H,json={'token':token,'amount':'99'}).status_code==403
    # Viewer gets no generic writes, even if configured. Explicit scope still reads one year.
    vm=member();vbody=payload(vm,['fy27']);vbody['write']['families']={family:list(wa.ACTIONS)};vm=result(vbody);assert not vm['effective_row_ceiling'] and not vm['partial_amount_edit']
    assert rows()['total']==1
    # Out-of-band legacy write change invalidates concurrent matrix configuration.
    stale=member();a.put(adm+'/members/'+ids['editor']+'/write-policy',headers=H,json={'restricted':True,'families':{}}).raise_for_status();result(payload(stale,['fy27']),409)
    # Account status change also invalidates the digest.
    stale=member();a.put(B+'/admin/users/'+ids['editor']+'/active',headers=H,json={'active':False}).raise_for_status();result(payload(stale,['fy27']),409);assert e.get(url+'/filtered').status_code==401
    assert 'INACTIVE' in member()['warnings']
    # Preserve both policies through the existing verified restore workflow.
    with c.engine().connect() as conn:
        rp=ra.get_policy(conn,wid,ids['editor']);assert rp['years']==['fy27']
        names=list(conn.execute(select(c.actions.c.action)).scalars());assert names.count('access_matrix_set')==4
    if not os.environ.get('DIAVIFIN_TEST_DATABASE_URL'):
        from backend.archive_key import init_key
        os.environ['DIAVIFIN_ARCHIVE_KEY_FILE']=str(Path(td)/'archive.key');init_key()
        report=restore_copy(db,Path(td)/'restored.sqlite3');assert report['read_policies_verified']==1 and report['write_policies_verified']==1
    # Separate explicit grants and a live route are required for budgeting.
    from backend.production_check import account_checks
    budget=wa.catalog()[0]['planning.scenario']
    a.put(adm+'/members',headers=H,json=dict(user_id=ids['viewer'],role='reviewer')).raise_for_status()
    for who,actions in [('other',['create','edit','submit']),('admin',['review']),('viewer',['approve'])]:
        p=adm+'/members/'+ids[who]
        a.put(p+'/read-policy',headers=H,json={'mode':'full'}).raise_for_status()
        a.put(p+'/write-policy',headers=H,json={'restricted':True,'families':{budget:actions}}).raise_for_status()
    assert not a.get(path).json()['budget_path']
    policy=dict(expected_version=0,reason='Synthetic roles',rules={
        'planning.scenario':dict(reviewers=[ids['admin']],approvers=[ids['viewer']])})
    a.put(adm+'/workflow-policy',headers=H,json=policy).raise_for_status()
    assert a.get(path).json()['budget_path']
    with c.engine().connect() as conn:
        checks=account_checks(conn)
        assert checks['separate_budget_actors'] and not checks['mfa_registered']
    a.put(p+'/write-policy',headers=H,json={'restricted':True,'families':{}}).raise_for_status()
    assert not a.get(path).json()['budget_path']
    with c.engine().connect() as conn:assert not account_checks(conn)['separate_budget_actors']
    print('PASS RC32.5A: atomic ACL, year-scoped pagination, expired sessions, partial edit, restore, 115 forms, budget roles and revocation.')
if __name__=='__main__':main()
