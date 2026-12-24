"""RC31.1 synthetic legacy mapping and optional real PostgreSQL transaction."""
import copy,json,os,sys,tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from backend import legacy_normalization as l,collaboration as c
from backend.server import app
from tests.test_records import row,H
from sqlalchemy import create_engine,text
from sqlalchemy.exc import IntegrityError
from fastapi.testclient import TestClient
from decimal import Decimal

def fixture():
 s=c.empty_state()
 s['rows']={
 'core.company':[row('co',dict(code='R311',legal_name='Synthetic RC311',country_code='MA',currency_code='MAD',accounting_standard='CGNC',active=True,group_id='g',sector_code='Secteur fictif'))],
 'core.fiscal_year':[row('fy',dict(label='2025',start_date='2025-01-01',end_date='2025-12-31',closed=False),'co')],
 'core.period':[row('p',dict(fiscal_year_id='fy',label='2025',period_type='year',start_date='2025-01-01',end_date='2025-12-31'),'co','fy')],
 'local.group':[row('g',dict(name='Groupe fictif',code='G1'))],
 'local.sector':[row('s',dict(name='Secteur fictif',description='Libellé conservé'))],
 'local.collaborator':[row('c',dict(code='C1',name='Collaborateur fictif',email='test@example.invalid',function='Contrôle',active=True))],
 'workflow.task':[row('t',dict(period_id='p',collaborator_id='c',module_code='accounting',label='Tâche fictive',status='open',priority=3,start_on='2025-01-01',due_on='2025-12-31'),'co','fy')],
 'local.group_package':[], 'local.group_elimination':[],
 'core.establishment':[row('unmapped',dict(code='E1',name='Non projeté'),'co')]
 }
 for k in ('A','B'):
  s['rows']['local.group_package'].append(row('pack'+k,dict(period_id='p',group_code='G1',entity_code=k,entity_label='Fictive '+k,currency_code='MAD',source_reference='Ref '+k,assets='100.0000',liabilities='50.0000',equity='50.0000',revenue='30.0000',expenses='20.0000',internal_receivables='10.0000',internal_payables='10.0000',internal_revenue='5.0000',internal_expenses='5.0000'),'co','fy'))
 s['rows']['local.group_elimination']=[row('elim',dict(period_id='p',group_code='G1',reference='Test A/B',entity_a='A',entity_b='B',kind='balance',amount='10.0000'),'co','fy')]
 archived=row('archive',dict(name='Archivé',code='ARCH'));archived['deleted']=True;s['rows']['local.group'].append(archived)
 return s

def bad(s,change):
 b=copy.deepcopy(s);change(b)
 try:l.prepare(b,'test',4)
 except ValueError:return
 raise AssertionError('Invalid data accepted')

def main():
 s=fixture();p=l.prepare(s,'test',4);r=p['report'];assert r['active']==11 and r['projected']==10 and r['unmapped']==1 and r['archived']==1 and r['legacy_projected']==7,r
 assert p['company_links']=={'company_source_id':'co','group_source_id':'g','local_sector_source_id':'s'}
 assert p['base']['rows'][0]['values']['sector_code'] is None
 assert p['base']['source_state_sha256']==l.b.state_digest(s)
 try:l.b.apply_many_test([p['base']],'sqlite://','REFUSE');raise AssertionError('Extension dropped')
 except ValueError as ex:assert 'Extension RC31.1' in str(ex)
 extra={r['source_id']:r for r in p['extra']};assert extra['c']['values']['job_function']=='Contrôle' and extra['t']['references']['collaborator_id']=='c' and extra['t']['values']['validation_status']=='draft' and 'assigned_to' not in extra['t']['values']
 # The optional frontend status uses the same default and enum in the SQL projection.
 for value in (None, '', 'open', 'in_progress', 'done', 'cancelled'):
  sample=copy.deepcopy(s)
  values=sample['rows']['workflow.task'][0]['values']
  if value is None:del values['status']
  else:values['status']=value
  task=next(row for row in l.prepare(sample,'test',4)['extra'] if row['source_id']=='t')
  assert task['values']['status']==(value or 'open')
 for invalid in ('unknown', False, 0, [], {}):
  bad(s,lambda sample:sample['rows']['workflow.task'][0]['values'].update(status=invalid))
 assert extra['elim']['values']['amount']==Decimal('10.0000') and extra['c']['sha256']==l.sha(s['rows']['local.collaborator'][0]);assert not r['production_authorized'] and not r['full_migration']
 for change in (
  lambda x:x['rows']['core.company'][0]['values'].update(group_id='archive'),
  lambda x:x['rows']['core.company'][0]['values'].update(sector_code='unmapped sector'),
  lambda x:x['rows']['local.sector'].append(row('s2',dict(name='secteur fictif'))),
  lambda x:x['rows']['local.collaborator'][0].update(company='other'),
  lambda x:x['rows']['workflow.task'][0]['values'].update(collaborator_id='g'),
  lambda x:x['rows']['workflow.task'][0]['values'].update(assigned_to=12),
  lambda x:x['rows']['workflow.task'][0]['values'].update(mission_id='m'),
  lambda x:x['rows']['workflow.task'][0]['values'].update(source_document_id='doc'),
  lambda x:x['rows']['workflow.task'][0]['values'].update(priority=6),
  lambda x:x['rows']['local.group_elimination'][0]['values'].update(amount='10.0001'),
  lambda x:x['rows']['local.group_package'][0]['values'].update(assets='101'),
  lambda x:x['rows']['local.collaborator'][0]['values'].update(unmapped='not discarded'),
  lambda x:x['rows']['local.group'].append(row('co',dict(code='DUP',name='Duplicate'))),
  lambda x:x['rows']['workflow.task'][0].update(year='outside'),
 ):bad(s,change)
 # Test from a verified real SQLite snapshot using the server, no user data.
 with tempfile.TemporaryDirectory() as td:
  src=Path(td)/'source.sqlite3';os.environ['DIAVIFIN_DATABASE_URL']='sqlite:///'+str(src)
  c.create_account('rc311-admin','Synthetic','Synthetic-test-1!',True);t=TestClient(app);t.post('/api/collab/login',headers=H,json={'login':'rc311-admin','password':'Synthetic-test-1!'}).raise_for_status()
  wid=t.post('/api/collab/admin/workspaces',headers=H,json={'label':'RC311 synthetic'}).json()['id']
  # The pilot itself must accept all live data; archived row is not a new archive event.
  source=fixture();source['rows']['local.group']=source['rows']['local.group'][:1]
  q=t.put('/api/collab/workspaces/'+wid,headers=H,json={'revision':0,'state':source});assert q.status_code==200,q.text
  endpoint='/api/collab/workspaces/'+wid+'/migration-readiness'
  api=t.get(endpoint);assert api.status_code==200 and api.json()['projected']==10 and api.headers.get('cache-control')=='no-store',api.text
  assert TestClient(app).get(endpoint).status_code==401
  uid=c.create_account('rc311-editor','Editor','Synthetic-test-2!');t.put('/api/collab/admin/workspaces/'+wid+'/members',headers=H,json={'user_id':uid,'role':'editor'}).raise_for_status()
  editor=TestClient(app);editor.post('/api/collab/login',headers=H,json={'login':'rc311-editor','password':'Synthetic-test-2!'}).raise_for_status();assert editor.get(endpoint).status_code==403
  snap=l.from_snapshot(src,wid);assert snap['report']['source_revision']==1 and snap['report']['projected']==10
  # The report deliberately does not disclose collaborator names/emails or source row values.
  serialized=json.dumps(snap['report'],ensure_ascii=False);assert 'test@example.invalid' not in serialized and 'Collaborateur fictif' not in serialized
  if os.environ.get('DIAVIFIN_TEST_DATABASE_URL'):
   url=os.environ['DIAVIFIN_TEST_DATABASE_URL'];res=l.apply_synthetic(source,wid,1,url);assert res['mapped']==10
   e=create_engine(url)
   with e.connect() as conn:
    assert conn.execute(text('SELECT count(*) FROM pilot_bridge.source_map')).scalar_one()==10
    assert conn.execute(text('SELECT count(*) FROM core.app_user')).scalar_one()==0
    assert conn.execute(text('SELECT c.name,t.assigned_to,t.validation_status FROM workflow.task t JOIN core.collaborator_directory c ON c.id=t.collaborator_id AND c.company_id=t.company_id')).one()==('Collaborateur fictif',None,'draft')
    assert conn.execute(text('SELECT g.code,s.name,c.sector_code FROM core.company c JOIN core.company_group g ON g.id=c.group_id JOIN core.sector_directory s ON s.id=c.local_sector_id')).one()==('G1','Secteur fictif',None)
    assert conn.execute(text('SELECT amount FROM reporting.group_elimination')).scalar_one()==Decimal('10.0000')
   with e.begin() as conn:
    assert conn.execute(text("SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='core' AND c.relname IN ('sector_directory','collaborator_directory') AND c.relrowsecurity")).scalar_one()==2
    assert not conn.execute(text("SELECT has_table_privilege('diavifin_ledger_projection_reader','core.collaborator_directory','SELECT')")).scalar_one()
    other=conn.execute(text("INSERT INTO core.company(organization_id,code,legal_name) SELECT organization_id,'OTHER311','Other synthetic company' FROM core.company WHERE code='R311' RETURNING id")).scalar_one()
    foreign_sector=conn.execute(text("SELECT local_sector_id FROM core.company WHERE code='R311'")).scalar_one()
    foreign_collab=conn.execute(text('SELECT collaborator_id FROM workflow.task')).scalar_one()
    for query,params in (("UPDATE core.company SET local_sector_id=:s WHERE id=:c",{'s':foreign_sector,'c':other}),("INSERT INTO workflow.task(company_id,module_code,label,collaborator_id) VALUES (:c,'test','Outside',:r)",{'c':other,'r':foreign_collab})):
     try:
      with conn.begin_nested():conn.execute(text(query),params)
      raise AssertionError('Cross-company FK accepted')
     except IntegrityError:pass
   e.dispose();print('PASS actual isolated PostgreSQL legacy extension')
  else:print('SKIP PostgreSQL legacy extension: disposable target unavailable')
 print('PASS RC31.1 legacy crosswalk, exact references and decimals, fail-closed data and verified snapshot')
if __name__=='__main__':main()
