"""RC12: structural DDL audit and real SQLite schema drift/compatibility checks."""
from pathlib import Path
import copy,sys,tempfile
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
from sqlalchemy import create_engine,text,inspect
from backend.server import app # register vault/proofs + all routes/metadata
from backend.collaboration import meta
from backend.schema_guard import bootstrap,check_schema,postgres_ddl
from backend.normalized_bridge import prepare,verify_plan,VALUE_COLUMNS,REFERENCE_COLUMNS
from tools.audit_schema import inventory,Inventory
ROOT=Path(__file__).resolve().parent.parent
r=inventory()
assert not any(r[k]['errors'] for k in ['foundation','normalized_target_before_rc12','normalized_target_after_rc12']),r
assert r['foundation']['tables']==126 and r['normalized_target_after_rc12']['tables']==132
assert r['normalized_target_after_rc12']['foreign_keys']==688
assert r['catalog']['unmatched_fields']==[{'form':'workflow.task','field':'collaborator_id'}]
assert len(meta.tables)==19
assert (ROOT/'database/pilot_schema_RC302.sql').read_text()==postgres_ddl(meta)
print('PASS static DDL inventory and PostgreSQL pilot compilation; NOT PostgreSQL execution')
inv=Inventory();inv.feed(ROOT/'database/DIAVIFIN_database.sql')
for table,values in VALUE_COLUMNS.items():
    assert (values|set(REFERENCE_COLUMNS[table]))<=set(inv.table(table)['columns']),table
assert {'organization_id'}<=set(inv.table('core.company')['columns'])
with tempfile.TemporaryDirectory() as td:
    db=create_engine('sqlite:///'+str(Path(td)/'pilot.sqlite3'))
    assert bootstrap(db,meta)['tables_checked']==19
    with db.begin() as c:
        assert check_schema(c,meta)['compatible'];assert c.execute(text('PRAGMA integrity_check')).scalar_one()=='ok'
        c.execute(text('DROP INDEX ix_pilot_records_scope'))
    try:bootstrap(db,meta);raise AssertionError('missing index was accepted')
    except RuntimeError as e:assert 'missing index' in str(e)
    with db.begin() as c:
        c.execute(text('CREATE INDEX ix_pilot_records_scope ON pilot_records (workspace_id,form_code,fiscal_year_id,deleted,status)'))
        c.execute(text('ALTER TABLE pilot_login_limits RENAME COLUMN count TO broken_count'))
    try:bootstrap(db,meta);raise AssertionError('missing column accepted')
    except RuntimeError as e:assert 'missing column' in str(e)
    with db.begin() as c:
        assert 'broken_count' in {a['name'] for a in inspect(c).get_columns('pilot_login_limits')}
    db.dispose()
    # Wrong physical FK / uniqueness must not silently pass despite correct columns.
    wrong=create_engine('sqlite:///'+str(Path(td)/'wrong.sqlite3'))
    with wrong.begin() as c:
        c.execute(text('CREATE TABLE pilot_users (id VARCHAR(36) NOT NULL PRIMARY KEY, login VARCHAR(80) NOT NULL, name VARCHAR(160) NOT NULL, password VARCHAR(256) NOT NULL, admin BOOLEAN NOT NULL, active BOOLEAN NOT NULL)'))
    try:bootstrap(wrong,meta);raise AssertionError('missing unique key accepted')
    except RuntimeError as e:assert 'missing unique key' in str(e)
    with wrong.connect() as c:assert inspect(c).get_table_names()==['pilot_users']
    wrong.dispose()
# Verify that unknown columns/relationships cannot become SQL identifiers.
from tests.test_records import row
from backend.collaboration import empty_state
s=empty_state();s['rows']={'core.company':[row('co',dict(code='TEST',legal_name='Synthetic',country_code='MA',currency_code='MAD',accounting_standard='CGNC'))], 'core.fiscal_year':[row('fy',dict(label='2026',start_date='2026-01-01',end_date='2026-12-31'),'co')]}
p=prepare(s,'w',1);assert verify_plan(p)==2
for change in ('column','reference','wrong_target','status','duplicate','table'):
    q=copy.deepcopy(p)
    if change=='column':q['rows'][0]['values']['name) VALUES (1); --']='x'
    elif change=='reference':q['rows'][1]['references']['bad_col']='co'
    elif change=='wrong_target':q['rows'][1]['references']['company_id']='fy'
    elif change=='status':q['rows'][1]['values']['closed']=True
    elif change=='duplicate':q['rows'][1]['source_id']='co'
    else:q['rows'][1]['table']='core.unexpected'
    try:verify_plan(q);raise AssertionError(change+' accepted')
    except ValueError:pass
print('PASS RC12 schema drift refusal (SQLite), bridge identifier and reference contracts')
