"""Independent budget and controlled journal readback, no production writes."""
import copy, tempfile, sys, os
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from backend import unified_projection as u
from tests.test_unified_projection_rc312 import setup,local_transaction_adapter
from tests.test_analytic_budget_rc321e import fixture
from tests.test_records import H


def main():
    with tempfile.TemporaryDirectory() as td:
        a,e,o,wid,url,_=setup(td,analytic=True)
        q,_,_,_=fixture(a,e,url)
        # Approve one scenario and six budgets; keep the missing actual budget in draft.
        for who,stage in [(e,'submitted'),(a,'reviewed'),(a,'approved')]:
            raw=who.get(url).json();changes=[]
            for form in ('planning.scenario','planning.budget_line'):
                for r in raw['state']['rows'][form]:
                    if r['id']=='missing':continue
                    r['status']=stage;changes.append({'form_code':form,'record':r,'expected_revision':raw['row_revisions'][r['id']]})
            who.patch(url+'/records',headers=H,json={'base_revision':raw['revision'],'changes':changes}).raise_for_status()
        raw=a.get(url).json();state=raw['state'];rev=raw['revision'];p=u.prepare(state,wid,rev);r=p['report'];plan=p['budget']
        assert r['budget']['scenario_rows']==1 and r['budget']['budget_rows']==7 and r['budget']['comparison_slices']==6,r['budget']
        assert r['budget']['source_status_counts']=={'approved':7,'draft':1}
        assert all(x['values']['validation_status']=='draft' and x['values']['source_type']=='import' for x in plan['rows'])
        assert r['coverage']['by_form']['planning.budget_line']['projected']==7
        assert not r['production_authorized'] and not r['full_migration'] and r['cutover']['status']=='blocked'
        d=a.get(url+'/unified-projection');assert d.status_code==200 and d.json()==r,d.text[:1000]
        assert o.get(url+'/unified-projection').status_code==404
        tests=[('currency',lambda s:s['rows']['planning.budget_line'][0]['values'].update(currency_code='EUR')),('wrong axis',lambda s:s['rows']['planning.budget_line'][0]['values'].update(project_id='child')),('other company',lambda s:s['rows']['planning.budget_line'][0].update(company='other')),('bad period',lambda s:s['rows']['planning.budget_line'][0]['values'].update(period_id='missing')),('missing document',lambda s:s['rows']['planning.budget_line'][0]['values'].update(source_document_id='document')),('duplicate',lambda s:s['rows']['planning.budget_line'].append({**copy.deepcopy(s['rows']['planning.budget_line'][0]),'id':'dupe'})),('bad scenario',lambda s:s['rows']['planning.scenario'][0]['values'].update(end_date='2027-01-01')),('nonfinite',lambda s:s['rows']['planning.budget_line'][0]['values'].update(amount='NaN'))]
        for name,mutate in tests:
            bad=copy.deepcopy(state);mutate(bad)
            try:u.prepare(bad,wid,rev);raise AssertionError('Accepted '+name)
            except ValueError:pass
        print('PASS invalid budget source cases rejected:',len(tests))
        local_transaction_adapter(state,wid,rev)
        if '--postgres' in sys.argv:
            from sqlalchemy.engine import URL
            from sqlalchemy import create_engine,text
            from unittest.mock import patch
            assert os.getenv('DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST')=='1' and os.getenv('PGDATABASE','').startswith('diavifin_test_')
            target=URL.create('postgresql+psycopg',username=os.environ['PGUSER'],password=os.environ['PGPASSWORD'],host=os.environ['PGHOST'],port=int(os.environ['PGPORT']),database=os.environ['PGDATABASE'])
            eng=create_engine(target,hide_parameters=True)
            original=u.budget.verify
            def fail_after(*args,**kwargs):
                original(*args,**kwargs);raise ValueError('Synthetic budget rollback')
            with patch.object(u.budget,'verify',side_effect=fail_after):
                try:u.apply_synthetic(state,wid,rev,target);raise AssertionError('Expected rollback')
                except ValueError as ex:assert 'Synthetic budget rollback' in str(ex)
            with eng.connect() as conn:
                assert conn.execute(text('SELECT count(*) FROM core.organization')).scalar_one()==0
                assert conn.execute(text('SELECT count(*) FROM planning.budget_line')).scalar_one()==0
                assert conn.execute(text("SELECT to_regclass('pilot_bridge.source_map') IS NULL")).scalar_one()
            result=u.apply_synthetic(state,wid,rev,target)
            assert result['report']['budget_readback']['comparisons_verified']==6
            with eng.connect() as conn:
                assert conn.execute(text('SELECT count(*) FROM planning.scenario')).scalar_one()==1
                assert conn.execute(text('SELECT count(*) FROM planning.budget_line')).scalar_one()==7
                assert conn.execute(text("SELECT count(*) FROM planning.budget_line WHERE validation_status='draft' AND source_type='import'")).scalar_one()==7
                assert conn.execute(text('SELECT count(*) FROM accounting.journal_entry')).scalar_one()==0
            eng.dispose();print('PASS actual PostgreSQL budget projection and rollback')
            from backend import unified_read as reader
            from backend.backup import backup
            from tests.test_unified_read_rc321g import assert_reader
            source=Path(td)/'pg-reader-copy.sqlite3';backup(Path(td)/'source.sqlite3',source)
            with patch.dict(os.environ,{'DIAVIFIN_UNIFIED_READER_URL':target.render_as_string(hide_password=False)}):
                read=reader.run(source,wid,limit=2)
                assert read['journal_total']==9 and read['evidence']['budget']['comparisons_verified']==6 and not read['production_authorized']
            eng=create_engine(target,hide_parameters=True)
            try:
                with eng.begin() as conn:
                    conn.execute(text('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY'))
                    assert conn.execute(text('SHOW transaction_read_only')).scalar_one()=='on'
                    assert_reader(conn,state,wid,rev)
            finally:eng.dispose()
            print('PASS actual PostgreSQL post-commit verified reader in READ ONLY transaction')
        else:print('SKIP PostgreSQL budget projection and post-commit reader: run isolated budget-unified profile')
        print('PASS RC32.1F scenario/budget projection, exact six comparisons including approved/working and budget/forecast, source approvals preserved only as metadata')
if __name__=='__main__':main()
