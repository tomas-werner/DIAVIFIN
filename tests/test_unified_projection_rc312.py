"""RC31.2: real pilot API on SQLite, exact joint plan, optional isolated PG."""
import copy,json,os,sys,tempfile,re
from pathlib import Path
from decimal import Decimal
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from fastapi.testclient import TestClient
from sqlalchemy import create_engine,text,event
from sqlalchemy.engine import URL
from backend.server import app
from backend import collaboration as c,unified_projection as u,accounting_ledger as l,normalized_bridge as b
from tests.test_commercial_projection_rc21 import fixture
from tests.test_records import H


def add_dimensions(s):
    from tests.test_records import row
    s['rows'].update({
        'core.establishment':[row('branch',dict(code='E1',name='Agence fictive',active=True),'co')],
        'core.cost_center':[row('child',dict(code='CC2',name='Atelier',parent_id='parent',active=True),'co'),row('parent',dict(code='CC1',name='Direction',active=True),'co')],
        'core.project':[row('project',dict(code='P1',name='Projet fictif',establishment_id='branch',cost_center_id='child',start_date='2026-01-01',end_date='2026-12-31',budget='1000.1234',status='planned'),'co')]
    })
    next(r for r in s['rows']['operations.invoice'] if r['id']=='inv-a')['values'].update(project_id='project',cost_center_id='parent')
    next(r for r in s['rows']['operations.invoice_line'] if r['id']=='la')['values'].update(cost_center_id='child')
    return s

def add_market_fixture(state):
    """Only for the synthetic projection; no production state mutation."""
    from tests.test_records import row
    state=copy.deepcopy(state)
    state['rows']['operations.contract']=[row('market',dict(party_id='supp',
        reference='M-SYNTHETIC',contract_type='purchase',start_date='2026-01-01',
        end_date='2026-12-31',amount='1000.1234',currency_code='MAD',
        project_id='project',terms='Synthetic terms'),'co','fy')]
    state['rows']['operations.contract'][0]['status']='approved'
    invoice=next(r for r in state['rows']['operations.invoice'] if r['id']=='inv-c')
    invoice['values'].update(project_id='project',contract_id='market')
    return state


def with_origins(state):
    # Stand-alone synthetic dossier. Do not alter the authenticated pilot.
    state=copy.deepcopy(state)
    rows=state['rows']
    rows['operations.party'][0]['values'].update(active=False,source_type='import')
    rows['operations.party'][1]['values']['active']=True
    commercial=fixture('ORIGIN')['rows']
    for form,origin in [('operations.payment_allocation','manual'),('operations.credit_allocation','api')]:
        rows[form]=commercial[form]
        rows[form][0]['values']['source_type']=origin
    rows['operations.payment_allocation'][1]['values']['source_type']='matching_v4'
    return state


def check_origins(conn,state,wid,rev):
    from backend.unified_read import read_verified
    proof=read_verified(conn,state,wid,rev)['evidence']['source_provenance']
    accounts=len(state['rows']['accounting.account'])
    assert accounts>0
    journals=len(state['rows']['accounting.journal'])
    assert proof=={'rows_checked':5+accounts+journals,'fields':{'accounting.account.source_type':accounts,'accounting.journal.source_type':journals,
            'operations.party.active':2,'operations.party.source_type':1,
            'operations.payment_allocation.source_type':2,'operations.credit_allocation.source_type':1}}
    values=conn.execute(text('SELECT source_id,party_active,original_kind FROM pilot_bridge.source_provenance WHERE target_table NOT IN (:t,:j) ORDER BY source_id'),{'t':'accounting.account','j':'accounting.journal'}).all()
    assert [tuple(r) for r in values]==[
        ('a1',None,'manual'),('a2',None,'matching_v4'),('ca',None,'api'),
        ('cust',False,'import'),('supp',True,None)]
    assert conn.scalar(text("SELECT count(*) FROM pilot_bridge.source_provenance WHERE target_table='accounting.account' AND original_kind='manual'"))==accounts
    assert conn.scalar(text("SELECT count(*) FROM pilot_bridge.source_provenance WHERE target_table='accounting.journal' AND original_kind='manual'"))==journals
    assert set(conn.execute(text('SELECT source_type,validation_status FROM accounting.journal')).all())=={('import','draft')}
    for table in ('operations.payment_allocation','operations.credit_allocation'):
        assert set(conn.execute(text('SELECT source_type,validation_status FROM '+table)).all())=={('import','draft')}
    sp=conn.begin_nested()
    try:
        marker=conn.execute(text('SELECT summary FROM pilot_bridge.projection_manifest')).scalar_one()
        if isinstance(marker,str):marker=json.loads(marker)
        marker['rc312_unified']['exact_readback']['source_provenance']['rows_checked']+=1
        literal='CAST(:m AS jsonb)' if conn.dialect.name=='postgresql' else ':m'
        conn.execute(text('UPDATE pilot_bridge.projection_manifest SET summary='+literal),{'m':json.dumps(marker)})
        try:read_verified(conn,state,wid,rev)
        except ValueError as exc:assert 'provenance source' in str(exc)
        else:raise AssertionError('Incorrect provenance manifest accepted')
    finally:sp.rollback()
    for statement in ORIGIN_FAULTS:
        sp=conn.begin_nested()
        try:
            assert conn.execute(text(statement)).rowcount==1
            try:read_verified(conn,state,wid,rev)
            except ValueError as exc:assert 'provenance source' in str(exc)
            else:raise AssertionError('Post-commit commercial corruption accepted')
        finally:sp.rollback()
    assert read_verified(conn,state,wid,rev)['evidence']['source_provenance']==proof


ORIGIN_FAULTS=(
    "UPDATE pilot_bridge.source_provenance SET party_active=TRUE WHERE source_id='cust'",
    "UPDATE pilot_bridge.source_provenance SET original_kind='calculated' WHERE source_id='a1'",
    "UPDATE pilot_bridge.source_provenance SET source_revision=source_revision+1 WHERE source_id='ca'",
    "UPDATE pilot_bridge.source_provenance SET target_id=target_id+10000 WHERE source_id='supp'",
    "DELETE FROM pilot_bridge.source_provenance WHERE source_id='ca'",
    "UPDATE pilot_bridge.source_provenance SET original_kind='api' WHERE source_id=(SELECT source_id FROM pilot_bridge.source_provenance WHERE target_table='accounting.journal' ORDER BY source_id LIMIT 1)",
)


def setup(td,analytic=False):
    os.environ.pop('DIAVIFIN_TEST_DATABASE_URL',None)
    os.environ['DIAVIFIN_DATABASE_URL']='sqlite:///'+str(Path(td)/'source.sqlite3')
    pw='Synthetic-only-312!';clients={}
    for role in ('admin','editor','outside'):
        uid=c.create_account('rc312-'+role,role,pw,role=='admin');client=TestClient(app);client.post('/api/collab/login',headers=H,json={'login':'rc312-'+role,'password':pw}).raise_for_status();clients[role]=(uid,client)
    admin=clients['admin'][1];editor=clients['editor'][1];outside=clients['outside'][1];wid=admin.post('/api/collab/admin/workspaces',headers=H,json={'label':'RC312 Synthetic'}).json()['id'];url='/api/collab/workspaces/'+wid;adm='/api/collab/admin/workspaces/'+wid
    admin.put(adm+'/members',headers=H,json={'user_id':clients['editor'][0],'role':'editor'}).raise_for_status()
    s=fixture('RC312');s['rows'].pop('operations.payment_allocation');s['rows'].pop('operations.credit_allocation')
    if analytic:add_dimensions(s)
    for rows in s['rows'].values():
        for r in rows:r['status']='draft'
    r=admin.put(url,headers=H,json={'revision':0,'state':s});assert r.status_code==200,r.text
    for who,stage in [(editor,'submitted'),(admin,'reviewed'),(admin,'approved')]:
        cur=who.get(url).json();changes=[]
        for form in ('operations.invoice','operations.invoice_line','operations.invoice_due','treasury.payment'):
            for row in cur['state']['rows'][form]:
                row['status']=stage;changes.append({'form_code':form,'record':row,'expected_revision':cur['row_revisions'][row['id']]})
        r=who.patch(url+'/records',headers=H,json={'base_revision':cur['revision'],'changes':changes});assert r.status_code==200,r.text
    def rev():return admin.get(url).json()['revision']
    led=url+'/accounting-ledger';pr=url+'/accounting-proposals'
    admin.post(led+'/references',headers=H,json={'revision':rev(),'kind':'starter'}).raise_for_status()
    refs=admin.get(pr).json();ac={r['code']:r['id'] for r in refs['accounts']};j={r['code']:r['id'] for r in refs['journals']}
    req={'revision':rev(),'source_id':'inv-a','source_kind':'invoice','journal_id':j['VT'],'period_id':'period','entry_number':'P-F01','party_account_id':ac['3421'],'base_account_id':ac['7111'],'tax_account_id':ac['4455'],'payment_purpose':'settlement','confirm_single_base':True,'confirm_no_duplicate':True}
    pre=editor.post(pr+'/preview',headers=H,json=req);pre.raise_for_status();saved=editor.post(pr,headers=H,json={**req,'preview_sha256':pre.json()['proof']['sha256']});saved.raise_for_status();eid=saved.json()['id']
    for who,action in [(editor,'submit'),(admin,'review'),(admin,'approve')]:
        who.post(led+'/entries/'+eid+'/action',headers=H,json={'revision':rev(),'action':action}).raise_for_status()
    # Keep one draft in the same source; must not be added to the projected ledger.
    draft={'revision':rev(),'year_id':'fy','period_id':'period','journal_id':j['OD'],'accounting_date':'2026-03-01','entry_number':'DRAFT01','piece_reference':'DRAFT','label':'Non approuvée','lines':[{'account_id':ac['5141'],'label':'Draft','debit':'10','credit':'0'},{'account_id':ac['7111'],'label':'Draft','debit':'0','credit':'10'}]}
    editor.post(led+'/entries',headers=H,json=draft).raise_for_status()
    return admin,editor,outside,wid,url,eid


def with_historical(state):
    s=copy.deepcopy(state)
    s['imports']=[dict(id='historical-fictional',company='co',year='fy',name='synthetic.txt',encoding='CP850',hash='a'*64,
        lines=[['5141','2026-01-02','OD','TEST','Synthetic debit','',123456,0,123456,2],
               ['7111','2026-01-02','OD','TEST','Synthetic credit','',0,123456,-123456,3]],
        errors=[],alerts=[],totD=123456,totC=123456,openingD=0,openingC=0,ran=0,missing=0,balErrors=0,duplicates=0,
        min='2026-01-02',max='2026-01-02',accounts=2,counts={'OD':2},periodError='',created='2026-01-02T00:00:00Z')]
    # A previous version with a blank balance, a repeated zero line and
    # a missing piece must survive without contributing to active balances.
    archived=copy.deepcopy(s['imports'][0])
    archived.update(id='previous-fictional',hash='b'*64,deleted='2026-01-03T00:00:00Z',
                    missing=2,duplicates=1,counts={'OD':4})
    archived['lines'].extend([['5141','2026-01-02','OD','','Zero movement','',0,0,123456,n] for n in (4,5)])
    archived['lines'].append(['7111','2026-01-02','OD','TEST','Settlement','',123456,0,None,6])
    archived['lines'].append(['5141','2026-01-02','OD','TEST','Settlement','',0,123456,None,7])
    archived.update(totD=246912,totC=246912,counts={'OD':6})
    s['imports'].append(archived)
    return s


def historical_checks(state,wid,rev):
    state=copy.deepcopy(state)
    both=u.prepare(state,wid,rev)['report']['historical_sage']
    assert (both['projected_batches'],both['projected_lines'],both['selected_batches'])==(2,8,1)
    state['imports'].pop()
    p=u.prepare(state,wid,rev)['report']['historical_sage']
    assert p['projected_batches']==p['selected_batches']==1 and p['projected_lines']==2 and p['preserved_batches']==0
    for change in (lambda b:b.update(totD=0),lambda b:b['lines'][0].__setitem__(0,'nonexistent'),
                   lambda b:b['lines'][0].__setitem__(9,3),lambda b:b.update(hash='bad'),
                   lambda b:b['lines'][0].__setitem__(8,0)):
        bad=copy.deepcopy(state);change(bad['imports'][0])
        r=u.prepare(bad,wid,rev)['report']['historical_sage']
        assert r['projected_batches']==0 and r['preserved_batches']==1
    bad=copy.deepcopy(state);second=copy.deepcopy(bad['imports'][0]);second.update(id='another',hash='b'*64);bad['imports'].append(second)
    r=u.prepare(bad,wid,rev)['report']['historical_sage'];assert r['projected_batches']==0 and r['preserved_batches']==2
    second['deleted']='2026-01-03T00:00:00Z'
    r=u.prepare(bad,wid,rev)['report']['historical_sage'];assert r['projected_batches']==2 and r['selected_batches']==1
    print('PASS historical Sage controls, ambiguous selection and archived batch')


def local_transaction_adapter(state,wid,rev,readback=None,origin_faults=()):
    """Exercise the shared extension with real SQLite transactions and toy target schema.
    Only the outer PG base loader is substituted, not the journal publisher/readback.
    This does NOT test PostgreSQL DDL, RLS or constraint triggers.
    """
    from tests.test_ledger_bridge_rc26 import sqlite_target
    engine=sqlite_target()
    # SQLite's attachment limit is 10; put the additional documentary tables
    # in main under distinct qualified names. Rewrite only the test adapter's
    # table identifiers, never source_map values or production SQL.
    from backend.analysis_projection import TABLES as documentary_tables
    aliases={table:'main.'+table.replace('.','_') for table in documentary_tables}
    pattern=re.compile(r'\b(FROM|INTO|UPDATE|TABLE|JOIN)\s+('+'|'.join(map(re.escape,aliases))+r')\b',re.IGNORECASE)
    @event.listens_for(engine,'before_cursor_execute',retval=True)
    def translate(conn,cursor,statement,parameters,context,executemany):
        return pattern.sub(lambda m:m[1]+' '+aliases[m[2].lower()],statement),parameters
    with engine.begin() as conn:
        for schema in ('pilot_bridge','reporting','operations','planning','treasury','workflow','imports'):conn.exec_driver_sql(f"ATTACH DATABASE ':memory:' AS {schema}")
        for ddl in ('ALTER TABLE core.company ADD COLUMN group_id INTEGER','ALTER TABLE core.company ADD COLUMN local_sector_id INTEGER','ALTER TABLE accounting.journal ADD COLUMN name TEXT','ALTER TABLE accounting.journal ADD COLUMN journal_type TEXT','ALTER TABLE accounting.journal ADD COLUMN source_type TEXT','ALTER TABLE accounting.journal ADD COLUMN validation_status TEXT','CREATE TABLE core.establishment(id INTEGER PRIMARY KEY,company_id INTEGER,code TEXT,name TEXT,address TEXT,city TEXT,active BOOLEAN,source_type TEXT,validation_status TEXT)','CREATE TABLE core.cost_center(id INTEGER PRIMARY KEY,company_id INTEGER,code TEXT,name TEXT,parent_id INTEGER,active BOOLEAN,source_type TEXT,validation_status TEXT)','CREATE TABLE core.project(id INTEGER PRIMARY KEY,company_id INTEGER,code TEXT,name TEXT,establishment_id INTEGER,cost_center_id INTEGER,start_date TEXT,end_date TEXT,budget TEXT,status TEXT,source_type TEXT,validation_status TEXT)','CREATE TABLE operations.invoice(id INTEGER PRIMARY KEY,company_id INTEGER,project_id INTEGER,cost_center_id INTEGER)','CREATE TABLE operations.invoice_line(id INTEGER PRIMARY KEY,company_id INTEGER,project_id INTEGER,cost_center_id INTEGER)','CREATE TABLE accounting.journal_entry(company_id INTEGER)','CREATE TABLE reporting.v_group_elimination_control(company_id INTEGER,within_limit BOOLEAN)','CREATE TABLE pilot_bridge.source_map(workspace_id TEXT,source_revision INTEGER,source_id TEXT,target_table TEXT,target_id INTEGER,source_status TEXT,row_sha256 TEXT,PRIMARY KEY(workspace_id,source_id))'):
            conn.exec_driver_sql(ddl)
    with engine.begin() as conn:
        for ddl in (
            'CREATE TABLE accounting.sage_batch(company_id INTEGER,batch_id INTEGER PRIMARY KEY,fiscal_year_id INTEGER,period_id INTEGER,source_sha256 TEXT,source_name TEXT,coverage_start TEXT,coverage_end TEXT,expected_lines INTEGER,expected_debit TEXT,expected_credit TEXT,sealed_at TEXT)',
            'CREATE TABLE accounting.sage_line(company_id INTEGER,batch_id INTEGER,source_line INTEGER,account_code TEXT,journal_code TEXT,accounting_date TEXT,piece_reference TEXT,label TEXT,matching_code TEXT,debit TEXT,credit TEXT,reported_balance TEXT,PRIMARY KEY(batch_id,source_line))',
            'CREATE TABLE accounting.sage_selection(company_id INTEGER,fiscal_year_id INTEGER,batch_id INTEGER,PRIMARY KEY(company_id,fiscal_year_id))'):
            conn.exec_driver_sql(ddl)
        conn.exec_driver_sql('CREATE TABLE pilot_bridge.source_provenance(workspace_id TEXT, source_id TEXT, source_revision INTEGER, company_id INTEGER, target_table TEXT, target_id INTEGER, party_active BOOLEAN, original_kind TEXT)')
        conn.exec_driver_sql('CREATE TABLE pilot_bridge.projection_manifest(workspace_id TEXT PRIMARY KEY,company_id INTEGER,source_revision INTEGER,source_state_sha256 TEXT,summary TEXT)')
        conn.exec_driver_sql('CREATE TABLE planning.scenario(id INTEGER PRIMARY KEY, company_id INTEGER, code TEXT, label TEXT, scenario_type TEXT, revision INTEGER, start_date TEXT, end_date TEXT, notes TEXT, base_period_id INTEGER, source_type TEXT, validation_status TEXT, deleted_at TEXT)')
        conn.exec_driver_sql('CREATE TABLE planning.budget_line(id INTEGER PRIMARY KEY, company_id INTEGER, scenario_id INTEGER, period_id INTEGER, account_id INTEGER, project_id INTEGER, cost_center_id INTEGER, plan_type TEXT, amount TEXT, currency_code TEXT, fx_rate_to_base TEXT, justification TEXT, source_type TEXT, validation_status TEXT, deleted_at TEXT)')
        for field in l.AXES:conn.exec_driver_sql('ALTER TABLE ledger_projection.line ADD COLUMN '+field+' INTEGER')
        # Extend the toy target to all mapped base/directory columns. DDL comes
        # from the static inventory, not from PostgreSQL; no SQL trigger claim.
        from tools.audit_cloud7 import build_inventory
        from backend.migration_readback import TABLES
        inventory=build_inventory()
        conn.exec_driver_sql('CREATE TABLE core.organization(id INTEGER PRIMARY KEY)')
        for table in TABLES:
            schema,name=aliases.get(table,table).split('.')
            existing={r[1] for r in conn.exec_driver_sql(f'PRAGMA {schema}.table_info({name})')}
            if not existing:
                conn.exec_driver_sql(f'CREATE TABLE {table}(id INTEGER PRIMARY KEY)')
                existing={'id'}
            for field,definition in inventory.tables[table]['columns'].items():
                if field in existing:continue
                if table=='accounting.adjustment' and field=='delta':
                    conn.connection.driver_connection.create_function('exact_delta',2,lambda adjusted,original: str(Decimal(adjusted)-Decimal(original)) if adjusted is not None and original is not None else None,deterministic=True)
                    conn.exec_driver_sql(f'ALTER TABLE {table} ADD COLUMN delta TEXT GENERATED ALWAYS AS (exact_delta(adjusted_amount,original_amount)) VIRTUAL')
                    continue
                kind='INTEGER' if definition.startswith(('bigint','integer','smallint','boolean')) else 'TEXT'
                conn.exec_driver_sql(f'ALTER TABLE {table} ADD COLUMN {field} {kind}')

    expected=u.prepare(state,wid,rev)['report']
    def outer(plans,url,org_code,*,_extension):
        base=plans[0];ids={r['source_id']:i for i,r in enumerate(base['rows'],1)};company=ids['co']
        with engine.begin() as conn:
            conn.execute(text('INSERT INTO core.organization(id) VALUES(1)'))
            for r in base['rows']:
                t=r['table'];sid=r['source_id'];tid=ids[sid]
                # Independently populate the base like the PG insertion routine.
                v={**r['values'],**{k:ids[x] for k,x in r['references'].items()},'id':tid}
                if t=='core.company':v['organization_id']=1
                if t=='operations.invoice_line':v.update(b.invoice_totals(v))
                if t=='accounting.balance_line':
                    net=v['opening_debit']-v['opening_credit']+v['movement_debit']-v['movement_credit']
                    v.update(closing_debit=max(net,Decimal(0)),closing_credit=max(-net,Decimal(0)))
                conn.execute(text(f'INSERT INTO {t} ({",".join(v)}) VALUES ({",".join(":"+k for k in v)})'),u.analytic.bound(conn,v))
                conn.execute(text('INSERT INTO pilot_bridge.source_map VALUES(:w,:r,:s,:t,:i,:status,:sha)'),{'w':wid,'r':rev,'s':sid,'t':t,'i':tid,'status':r['source_status'],'sha':r['sha256']})
            _extension(conn,base,ids,1,company)
            conn.execute(text('INSERT INTO pilot_bridge.projection_manifest VALUES(:w,:c,:r,:sha,:summary)'),dict(w=wid,c=company,r=rev,sha=base['source_state_sha256'],summary=json.dumps(base['summary'])))
        return [{'status':'synthetic_import_committed'}]
    publish=u.ledger.publish
    def fail_after(*args,**kwargs):publish(*args,**kwargs);raise ValueError('Synthetic rollback')
    with patch.object(b,'apply_many_test',side_effect=outer):
        with patch.object(u.ledger,'publish',side_effect=fail_after):
            try:u.apply_synthetic(state,wid,rev,'sqlite://');raise AssertionError('Expected rollback')
            except ValueError as ex:assert 'Synthetic rollback' in str(ex)
        with engine.connect() as conn:
            for t in ('core.company','pilot_bridge.source_map','pilot_bridge.source_provenance','accounting.journal','ledger_projection.snapshot','ledger_projection.line','ledger_projection.seal','core.establishment','core.cost_center','core.project','operations.invoice','operations.invoice_line','planning.scenario','planning.budget_line','imports.batch','imports.row_error'):
                assert conn.execute(text('SELECT count(*) FROM '+t)).scalar_one()==0,t
        # RC32.1: content corruption preserving row counts must also roll back.
        corruptions=[
            ("UPDATE pilot_bridge.source_map SET row_sha256='bad' WHERE source_id='co'",'source_map.row_sha256'),
            ("UPDATE pilot_bridge.source_map SET source_revision=source_revision+1 WHERE source_id='co'",'source_map.source_revision'),
            ("UPDATE ledger_projection.entry SET label='Corrupted'",'entry.label'),
            ("UPDATE ledger_projection.line SET account_name='Corrupted'",'line.account_name'),
            ("UPDATE ledger_projection.line SET debit=debit+1 WHERE debit>0",'line.debit'),
            ("UPDATE ledger_projection.snapshot SET source_sha256='bad'",'manifeste comptable'),
            ("DELETE FROM ledger_projection.seal",'scellement'),
            ("UPDATE operations.invoice_line SET tax_amount='199'",'RC11 contenu SQL divergent'),
            ("UPDATE operations.invoice SET party_id=999",'RC11 contenu SQL divergent'),
            ("UPDATE treasury.payment SET amount='999'",'RC11 contenu SQL divergent'),
            ("UPDATE operations.party SET legal_name='Altered'",'RC11 contenu SQL divergent'),
            ("INSERT INTO treasury.bank_statement(company_id) VALUES(1)",'RC11 identifiants SQL divergents'),

        ]
        if state['rows'].get('core.project'):
            corruptions.extend([("UPDATE core.project SET budget=CASE WHEN budget='1000.1235' THEN '1000.1236' ELSE '1000.1235' END",'Contenu analytique'),("UPDATE operations.invoice_line SET project_id=999",'Affectation analytique'),("INSERT INTO core.establishment(company_id,code,name) VALUES(1,'EXTRA','Unexpected')",'Identites des axes')])
        if any(not r.get('deleted') and r['values'].get('parent_id') for r in state['rows'].get('core.cost_center',[])):
            corruptions.append(("UPDATE core.cost_center SET parent_id=NULL WHERE parent_id IS NOT NULL",'Contenu analytique'))
        if any(not r.get('deleted') and r['values'].get('project_id') for r in state['rows'].get('operations.invoice',[])):
            corruptions.append(("UPDATE operations.invoice SET project_id=NULL WHERE project_id IS NOT NULL",'Affectation analytique'))
        if expected['analytic']['explicit_journal_links']:
            corruptions.extend([("UPDATE ledger_projection.line SET project_id=NULL WHERE project_id IS NOT NULL",'line.project_id'),("UPDATE ledger_projection.line SET cost_center_id=999 WHERE cost_center_id IS NOT NULL",'line.cost_center_id'),("UPDATE ledger_projection.line SET establishment_id=NULL WHERE establishment_id IS NOT NULL",'line.establishment_id')])
        if expected['budget']['budget_rows']:
            corruptions.extend([("UPDATE planning.budget_line SET amount='999'",'Contenu budgetaire'),("UPDATE planning.budget_line SET project_id=NULL WHERE project_id IS NOT NULL",'Contenu budgetaire'),("UPDATE planning.scenario SET validation_status='approved'",'Contenu budgetaire'),("UPDATE planning.budget_line SET deleted_at='2026-01-01'",'Contenu budgetaire'),("UPDATE core.period SET start_date='2026-04-01'",'Rapprochement budget/journal SQL divergent'),("UPDATE pilot_bridge.source_map SET source_status='approved' WHERE target_table='planning.budget_line' AND source_status='draft'",'source_map.source_status')])
        if expected['journal_references']:
            corruptions.append(("UPDATE accounting.journal SET name='Corrupted'",'RC11 contenu SQL divergent'))
        if expected['historical_sage']['projected_batches']:
            corruptions.extend((sql,'Historical Sage SQL readback differs') for sql in (
                "UPDATE accounting.sage_line SET label='Corrupted'",
                "UPDATE accounting.sage_line SET reported_balance='0' WHERE debit<>'0'",
                "DELETE FROM accounting.sage_selection",
                "UPDATE accounting.sage_batch SET sealed_at=NULL",
                "UPDATE imports.batch SET mapping='{}' WHERE target_code='accounting.sage_line'"))
        corruptions.extend((sql,'provenance source') for sql in origin_faults)
        for statement,expected_error in corruptions:
            def corrupt(conn,*args,**kwargs):
                r=publish(conn,*args,**kwargs);conn.execute(text(statement));return r
            with patch.object(u.ledger,'publish',side_effect=corrupt):
                try:u.apply_synthetic(state,wid,rev,'sqlite://');raise AssertionError('Corruption accepted: '+expected_error)
                except ValueError as ex:assert expected_error in str(ex),str(ex)
            with engine.connect() as conn:
                for t in ('core.company','pilot_bridge.source_map','pilot_bridge.source_provenance','accounting.journal','ledger_projection.snapshot','ledger_projection.line','ledger_projection.seal','core.establishment','core.cost_center','core.project','operations.invoice','operations.invoice_line','planning.scenario','planning.budget_line','imports.batch','imports.row_error'):
                    assert conn.execute(text('SELECT count(*) FROM '+t)).scalar_one()==0,t
        print('PASS injected corruptions rejected with atomic rollback:',len(corruptions))
        result=u.apply_synthetic(state,wid,rev,'sqlite://');assert result['status']=='synthetic_import_committed'
        assert result['report']['analytic_readback']['dimension_rows_verified']==len([r for f in u.analytic.FIELDS for r in state['rows'].get(f,[]) if not r.get('deleted')])
        assert result['report']['budget_readback']['comparisons_verified']==expected['budget']['comparison_slices']
        assert result['report']['migration_readback']['tables_checked']==99 and result['report']['migration_readback']['rows_checked']>0
        proof=result['report']['exact_readback'];assert proof['source_map_rows']>0 and proof['entry_rows']==expected['approved_entries'] and proof['line_rows']==expected['approved_lines'] and proof['journal_analytic_links_verified']==expected['analytic']['explicit_journal_links'] and proof['snapshot_verified'] and proof['seal_verified'] and proof['binding_verified']

        with engine.connect() as conn:
            assert conn.execute(text('SELECT count(*) FROM ledger_projection.line')).scalar_one()==expected['approved_lines']
            assert conn.execute(text('SELECT count(*) FROM ledger_projection.seal')).scalar_one()==1
            assert conn.execute(text('SELECT count(*) FROM accounting.journal_entry')).scalar_one()==0
    if readback is not None:readback(engine)
    engine.dispose()
    print('PASS SQLite adapter: actual extension and ledger readback, forced rollback, no official entry')


def main():
    pg='--postgres' in sys.argv
    if pg:
        assert os.getenv('DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST')=='1' and os.getenv('PGDATABASE','').startswith('diavifin_test_')
        target=URL.create('postgresql+psycopg',username=os.environ['PGUSER'],password=os.environ['PGPASSWORD'],host=os.environ['PGHOST'],port=int(os.environ['PGPORT']),database=os.environ['PGDATABASE'])
    with tempfile.TemporaryDirectory() as td:
        a,e,o,wid,url,eid=setup(td,analytic=True);path=url+'/unified-projection';raw=a.get(url).json();s=raw['state'];rev=raw['revision'];p=u.prepare(s,wid,rev);r=p['report'];assert r['approved_entries']==1 and r['approved_lines']==3 and r['journal_references']==len(s['rows'][l.JOURNAL]) and r['explicit_proposal_links']==1 and r['ledger_excluded_entries']==1 and r['ledger_excluded_lines']==2,r
        assert Decimal(r['total_debit'])==Decimal(r['total_credit'])==Decimal('1200') and r['coverage']['projected']==r['commercial_and_directory_rows']+r['journal_references']+4
        assert r['analytic']['dimension_rows']==4 and r['analytic']['explicit_invoice_links']==3 and r['coverage']['by_form']['core.project']['projected']==1
        assert all(k not in r['cutover']['base_nonempty_fields_not_projected'] for k in r['analytic']['recovered_base_fields'])
        assert r['journal_reference_coverage']['used_by_approved_entries']==1
        assert r['journal_reference_coverage']['projected']==len(s['rows'][l.JOURNAL])
        for field,value,reason in (('code','bad code','invalid_reference'),('code','AC','ambiguous_code'),
                ('source_document_id','unmapped','document_not_migrated'),('source_type','unknown','invalid_origin')):
            bad=copy.deepcopy(s);unused=next(x for x in bad['rows'][l.JOURNAL] if x['values']['code']=='CA');unused['values'][field]=value
            check=u.prepare(bad,wid,rev)['report']['journal_reference_coverage']
            assert check['preserved'][reason]==(2 if reason=='ambiguous_code' else 1)
            assert check['projected']==len(s['rows'][l.JOURNAL])-check['preserved'][reason]
        assert p['links']==[{'source_id':'inv-a','source_form':'operations.invoice','entry_id':eid}] and not r['production_authorized'] and not r['full_migration']
        assert r['cutover']['status']=='blocked' and r['cutover']['source_of_truth']=='pilot_register' and r['cutover']['ledger_excluded_entries']==1 and r['cutover']['postgresql_validated'] is False and r['cutover']['production_cutover'] is False
        q=a.get(path);assert q.status_code==200 and q.json()==r and q.headers['cache-control']=='no-store',q.text
        assert e.get(path).status_code==403 and o.get(path).status_code==404 and TestClient(app).get(path).status_code==401
        assert a.get(url).json()['revision']==rev
        # Any source mutation after capture must return 409, even for an authorized controller.
        original=u.prepare
        def stale(state,wid_,revision):
            plan=original(state,wid_,revision);cur=a.get(url).json();cur['state']['rows']['core.company'][0]['values']['trade_name']='Synthetic changed';a.put(url,headers=H,json={'revision':cur['revision'],'state':cur['state']}).raise_for_status();return plan
        with patch.object(u,'prepare',side_effect=stale):assert a.get(path).status_code==409
        raw=a.get(url).json();s=raw['state'];rev=raw['revision'];p=u.prepare(s,wid,rev)
        for change in (lambda s: next(x for x in s['rows'][l.ENTRY] if x['id']==eid)['rc27_proposal'].update(source_id='inv-b'),lambda s:next(x for x in s['rows'][l.LINE] if x['values']['entry_id']==eid)['values'].update(debit='999999'),lambda s:next(x for x in s['rows'][l.JOURNAL] if x['values']['code']=='VT')['values'].update(journal_type='unknown')):
            bad=copy.deepcopy(s);change(bad)
            try:u.prepare(bad,wid,rev);raise AssertionError('Invalid source accepted')
            except ValueError:pass
        for change in (
            lambda x:x['rows']['core.cost_center'][1]['values'].update(parent_id='child'),
            lambda x:x['rows']['core.cost_center'][0]['values'].update(code='cc1'),
            lambda x:x['rows']['core.project'][0].update(company='other'),
            lambda x:x['rows']['core.project'][0]['values'].update(end_date='2025-12-31'),
            lambda x:x['rows']['core.project'][0]['values'].update(budget='-1'),
            lambda x:x['rows']['core.project'][0]['values'].update(source_document_id='not-mapped'),
            lambda x:x['rows']['core.establishment'][0].update(deleted=True),
            lambda x:next(r for r in x['rows']['operations.invoice'] if r['id']=='inv-a')['values'].update(project_id='child'),
        ):
            bad=copy.deepcopy(s);change(bad)
            try:u.prepare(bad,wid,rev);raise AssertionError('Invalid analytic source accepted')
            except ValueError:pass
        print('PASS eight invalid analytic source cases rejected')
        try:b.apply_test(p['legacy']['base'],'sqlite://','REFUSE');raise AssertionError('Extension dropped')
        except ValueError as ex:assert 'Extension RC31.1' in str(ex)
        market_state=with_historical(with_origins(add_market_fixture(s)))
        historical_checks(market_state,wid,rev)
        for form,field,value in (('operations.party','active',1),('operations.party','active','false'),
                ('operations.credit_allocation','source_type','matching_v4'),
                ('operations.credit_allocation','source_type','invalid'),('operations.payment_allocation','source_type',True)):
            bad=copy.deepcopy(market_state)
            bad['rows'][form][0]['values'][field]=value
            try:u.prepare(bad,wid,rev)
            except ValueError as exc:assert 'booléen' in str(exc) or 'Origine' in str(exc)
            else:raise AssertionError('Malformed commercial origin accepted')
        market_plan=u.prepare(market_state,wid,rev)
        assert market_plan['report']['markets']['contract_rows']==1
        assert market_plan['report']['markets']['invoice_links']==1
        assert market_plan['markets']['rows'][0]['values']['validation_status']=='draft'
        assert market_plan['markets']['rows'][0]['source_status']=='approved'
        from backend.migration_readback import mapped_rows
        assert sum(r['source_id']=='market' for r in mapped_rows(market_plan))==1
        assert 'operations.invoice.contract_id' not in market_plan['report']['cutover']['base_nonempty_fields_not_projected']
        bad=copy.deepcopy(market_state);bad['rows']['operations.contract'][0]['values']['party_id']='cust'
        excluded=u.prepare(bad,wid,rev)['report']
        assert excluded['markets']['contract_rows']==0 and excluded['markets']['preserved_contracts']
        assert excluded['markets']['invoice_links']==0 and excluded['cutover']['base_nonempty_fields_not_projected']['operations.invoice.contract_id']==1
        assert not market_plan['report']['cutover']['base_fields_without_preservation']
        assert market_plan['report']['cutover']['base_nonempty_field_occurrences']==6+len(s['rows']['accounting.account'])+len(s['rows'][l.JOURNAL])
        def market_readback(engine):
            with engine.connect() as conn:
                check_origins(conn,market_state,wid,rev)
                from backend.unified_read import read_verified
                assert read_verified(conn,market_state,wid,rev)['evidence']['historical_sage']['lines_verified']==8
                assert conn.execute(text("SELECT c.reference,c.validation_status,c.amount FROM operations.contract c JOIN operations.invoice i ON i.company_id=c.company_id AND i.contract_id=c.id WHERE i.invoice_number='A-01'")).one()==('M-SYNTHETIC','draft','1000.1234')
        local_transaction_adapter(market_state,wid,rev,readback=market_readback,origin_faults=ORIGIN_FAULTS)
        if pg:
            from tests.test_journal_analytic_rc321d import exercise
            s,rev,p=exercise(a,e,o,url,wid)
            s=with_historical(with_origins(add_market_fixture(s)));p=u.prepare(s,wid,rev)
            # Inject an exception AFTER all ledger inserts, before commit; both parts must roll back.
            eng=create_engine(target,hide_parameters=True)
            publish=u.ledger.publish
            def fail_after(*args,**kwargs):publish(*args,**kwargs);raise ValueError('Synthetic rollback')
            with patch.object(u.ledger,'publish',side_effect=fail_after):
                try:u.apply_synthetic(s,wid,rev,target);raise AssertionError('Expected rollback')
                except ValueError as ex:assert 'Synthetic rollback' in str(ex)
            with eng.connect() as conn:
                assert conn.execute(text('SELECT count(*) FROM core.organization')).scalar_one()==0
                assert conn.execute(text('SELECT count(*) FROM ledger_projection.snapshot')).scalar_one()==0
                assert conn.execute(text("SELECT to_regclass('pilot_bridge.projection_manifest') IS NULL")).scalar_one()
            def wrong_origin(conn,*args,**kwargs):
                result=publish(conn,*args,**kwargs)
                assert conn.execute(text(ORIGIN_FAULTS[1])).rowcount==1
                return result
            with patch.object(u.ledger,'publish',side_effect=wrong_origin):
                try:u.apply_synthetic(s,wid,rev,target)
                except ValueError as exc:assert 'provenance source' in str(exc)
                else:raise AssertionError('Wrong origin committed')
            with eng.connect() as conn:
                assert conn.scalar(text('SELECT count(*) FROM core.organization'))==0
                assert conn.scalar(text("SELECT to_regnamespace('pilot_bridge') IS NULL"))
                assert conn.scalar(text('SELECT count(*) FROM ledger_projection.snapshot'))==0
            result=u.apply_synthetic(s,wid,rev,target);assert result['report']['analytic_readback']['dimension_rows_verified']==4
            with eng.connect() as conn:
                check_origins(conn,s,wid,rev)
                from backend.unified_read import read_verified
                evidence=read_verified(conn,s,wid,rev)['evidence']['historical_sage']
                assert evidence['lines_verified']==8 and evidence['postgresql_views_verified']
                assert evidence['batches_verified']==2 and evidence['selected_batches_verified']==1
                assert conn.scalar(text('SELECT count(*) FROM accounting.v_sage_active_balance'))==2
                assert conn.scalar(text('SELECT count(*) FROM accounting.v_sage_balance'))==4
                # Same cardinality, wrong version. Roll back the disposable view.
                savepoint=conn.begin_nested()
                try:
                    conn.execute(text('''CREATE OR REPLACE VIEW accounting.v_sage_active_balance AS
                        SELECT v.* FROM accounting.v_sage_balance v
                        WHERE NOT EXISTS (SELECT 1 FROM accounting.sage_selection s
                            WHERE (s.company_id,s.fiscal_year_id,s.batch_id)=
                                  (v.company_id,v.fiscal_year_id,v.batch_id))'''))
                    assert conn.scalar(text('SELECT count(*) FROM accounting.v_sage_active_balance'))==2
                    try:read_verified(conn,s,wid,rev)
                    except ValueError as exc:assert 'Historical Sage SQL readback differs' in str(exc)
                    else:raise AssertionError('Archived version accepted as active')
                finally:savepoint.rollback()
                assert conn.execute(text('SELECT count(*) FROM ledger_projection.seal')).scalar_one()==1
                assert conn.execute(text('SELECT count(*) FROM accounting.journal_entry')).scalar_one()==0
                assert conn.execute(text('SELECT count(*) FROM ledger_projection.line')).scalar_one()==7
                assert conn.execute(text('SELECT count(*) FROM ledger_projection.line WHERE project_id IS NOT NULL AND cost_center_id IS NOT NULL AND establishment_id IS NOT NULL')).scalar_one()==2
                assert conn.execute(text('SELECT count(*) FROM operations.invoice')).scalar_one()==4
                market=conn.execute(text("SELECT c.reference,c.validation_status,c.amount FROM operations.contract c JOIN operations.invoice i ON i.company_id=c.company_id AND i.contract_id=c.id WHERE i.invoice_number='A-01'")).one()
                assert tuple(market)==('M-SYNTHETIC','draft',Decimal('1000.1234'))
                assert conn.execute(text("SELECT p.code,c.code FROM operations.invoice i JOIN core.project p ON (p.company_id,p.id)=(i.company_id,i.project_id) JOIN core.cost_center c ON (c.company_id,c.id)=(i.company_id,i.cost_center_id) WHERE i.invoice_number='F-01'")).one()==('P1','CC1')
                m=conn.execute(text('SELECT summary,source_state_sha256 FROM pilot_bridge.projection_manifest')).one();assert m[1]==p['report']['source_state_sha256'] and m[0]['rc312_lineage']==p['links']
            eng.dispose();print('PASS actual PostgreSQL atomic combined projection and forced rollback')
        else:print('SKIP PostgreSQL combined transaction: run isolated unified profile')
        print('PASS RC31.2 API, single source revision, exact proposal provenance, exclusion of draft, no duplicate IDs, stale and authorization controls')
if __name__=='__main__':main()
