"""Historical receipts, exact JSONB semantics, target anchors, no approval replay."""
import copy,json,os,sqlite3,sys,tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from sqlalchemy import create_engine,text
from sqlalchemy.engine import URL
from backend import collaboration as c, migration_preservation as mp, report_snapshot_migration as rm
from backend.backup import backup
from backend.recovery_drill import fingerprint
from tests.test_sage_intake_rc11 import setup,H
from tests.test_records import row


def reject(fn,*args):
    try:fn(*args)
    except (ValueError,TypeError,KeyError):return
    raise AssertionError('Expected rejection')


def fixture(td,*,company_code=None):
    db,ids,clients,wid,url,_=setup(td);a,e=clients['admin'],clients['editor']
    def current():return a.get(url).raise_for_status().json()
    s=current()['state']
    if company_code is not None:s['rows']['core.company'][0]['values']['code']=company_code
    s['rows']['accounting.statement_snapshot']=[row('s',dict(period_id='period',label='Synthetic statement',revision=1),'co','fy')]
    s['rows']['accounting.statement_line']=[row('sales',dict(snapshot_id='s',statement_type='income_statement',line_code='DF_SALES',line_label='Synthetic sales',side='income',unit='MAD',amount='1234.5678'),'co','fy')]
    e.put(url,headers=H,json={'revision':current()['revision'],'state':s}).raise_for_status()
    def capture():
        body=dict(revision=current()['revision'],selections=[dict(snapshot_id='s')],currency='MAD',config=dict(metrics=['SALES'],custom=[]),title='Synthetic report',notes='Partial synthetic data',anchor_year='fy')
        return e.post(url+'/financial-reports',headers=H,json=body).raise_for_status().json()['report_id']
    first=capture()
    raw=current();line=raw['state']['rows']['accounting.statement_line'][0];line['values']['amount']='2345.6789'
    e.patch(url+'/records',headers=H,json={'base_revision':raw['revision'],'changes':[dict(form_code='accounting.statement_line',record=line,expected_revision=raw['row_revisions'][line['id']])]}).raise_for_status()
    assert e.get(url+'/financial-reports/'+first+'/dependency').json()['state']=='stale'
    second=capture()
    raw=current();assert len(raw['state']['rows'][rm.FORM])==2
    c._engine.dispose();c._engine=None
    folder=Path(td)/'frozen';folder.mkdir(mode=0o700);dest=folder/'source.sqlite3';backup(db,dest);dest.chmod(0o600)
    return dest,wid,ids,first,second


def sql_recipe(plan):
    engine=create_engine('sqlite://')
    try:
        with engine.begin() as conn:
            for schema in ('core','reporting'):conn.execute(text(f"ATTACH DATABASE ':memory:' AS {schema}"))
            conn.execute(text('CREATE TABLE core.organization(id INTEGER PRIMARY KEY,code TEXT UNIQUE,name TEXT)'))
            conn.execute(text('CREATE TABLE core.company(id INTEGER PRIMARY KEY,organization_id INTEGER,code TEXT,legal_name TEXT,country_code TEXT,currency_code TEXT,accounting_standard TEXT,active INTEGER)'))
            conn.execute(text('CREATE TABLE core.fiscal_year(id INTEGER PRIMARY KEY,company_id INTEGER,label TEXT,start_date TEXT,end_date TEXT,closed INTEGER)'))
            conn.execute(text('CREATE TABLE core.period(id INTEGER PRIMARY KEY,company_id INTEGER,fiscal_year_id INTEGER,label TEXT,period_type TEXT,start_date TEXT,end_date TEXT,closed INTEGER)'))
            conn.execute(text('CREATE TABLE reporting.report_snapshot(id INTEGER PRIMARY KEY,company_id INTEGER,period_id INTEGER,scenario_id INTEGER,report_code TEXT,revision INTEGER,label TEXT,status TEXT,input_manifest TEXT,frozen_payload TEXT,export_document_id INTEGER,approved_by INTEGER,approved_at TEXT,created_at TEXT,UNIQUE(company_id,period_id,report_code,revision))'))
        with engine.connect() as conn:
            tx=conn.begin()
            try:
                org,company,periods=rm.synthetic_target(conn,plan)
                values=rm.expected_values(conn,plan,org,company,periods)
                assert len(values)==2 and all(v['status']=='draft' and v['approved_by'] is None for v in values)
                for statement in ("UPDATE core.company SET active=0", "UPDATE core.company SET organization_id=99", "UPDATE core.company SET currency_code='USD'", "UPDATE core.period SET closed=1", "UPDATE core.fiscal_year SET label='wrong'"):
                    with conn.begin_nested() as sp:
                        conn.execute(text(statement));reject(rm.expected_values,conn,plan,org,company,periods);sp.rollback()
                expected=rm.insert_reports(conn,company,values)
                assert rm.verify(conn,org,expected)=={'rows_checked':2,'fields_checked':2*len(rm.COLS)}
                reject(rm.insert_reports,conn,company,values)
                for statement in ("UPDATE reporting.report_snapshot SET status='approved'", "UPDATE reporting.report_snapshot SET approved_by=99", "UPDATE reporting.report_snapshot SET label='altered'", "UPDATE reporting.report_snapshot SET period_id=999", "UPDATE reporting.report_snapshot SET created_at='2026-01-01T00:00:00+00:00'", "UPDATE reporting.report_snapshot SET input_manifest='{}'", "UPDATE reporting.report_snapshot SET frozen_payload='{}'", "DELETE FROM reporting.report_snapshot WHERE revision=1"):
                    with conn.begin_nested() as sp:
                        conn.execute(text(statement));reject(rm.verify,conn,org,expected);sp.rollback()
                # Re-ordered JSON object keys are equivalent, but a number is not a boolean.
                row_id=next(iter(expected));payload=json.loads(expected[row_id]['frozen_payload'])
                with conn.begin_nested() as sp:
                    conn.execute(text('UPDATE reporting.report_snapshot SET frozen_payload=:p WHERE id=:i'),{'p':json.dumps(payload,sort_keys=True,indent=2),'i':row_id});rm.verify(conn,org,expected);sp.rollback()
                assert rm.verify(conn,org,expected)['rows_checked']==2
            finally:tx.rollback()
        with engine.connect() as conn:
            for table in ('core.organization','core.company','core.fiscal_year','core.period',rm.FORM):assert conn.execute(text('SELECT count(*) FROM '+table)).scalar_one()==0
    finally:engine.dispose()


def durable_recipe(td, source, snap, workspace):
    """Run separately on an unused normalized v4-migration recipe database."""
    from unittest.mock import patch
    from sqlalchemy.exc import DBAPIError
    from backend.archive_key import init_key
    from backend.encrypted_backup import provision
    from backend import unified_projection, normalized_journal_rehearsal as journal

    if not __debug__ or os.getenv('DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST') != '1':
        raise ValueError('Explicit synthetic database required')
    if (os.getenv('PGHOST') != '127.0.0.1' or os.getenv('PGUSER') != 'diavifin_test'
            or os.getenv('PGDATABASE') != 'diavifin_test_rc301_v4_migration'
            or any(os.getenv(k) for k in ('PGHOSTADDR','PGSERVICE','PGOPTIONS'))):
        raise ValueError('Unexpected test target')
    root = Path(td).resolve()
    scratch, archives = root/'scratch', root/'archives'
    for folder in (scratch, archives):
        folder.mkdir(mode=0o700)
    archive = archives/'reports.dfb'
    with patch.dict(os.environ, DIAVIFIN_BACKUP_KEY_FILE=str(root/'backup.key'),
                    DIAVIFIN_ARCHIVE_KEY_FILE=str(root/'vault.key')):
        init_key()
        provision()
        mp.create(source, archive, scratch)
        item = snap['workspaces'][workspace]
        rev = item['revision']
        target = URL.create('postgresql+psycopg', username=os.environ['PGUSER'],
            password=os.environ['PGPASSWORD'], host=os.environ['PGHOST'],
            port=int(os.environ['PGPORT']), database=os.environ['PGDATABASE'])
        engine = create_engine(target, hide_parameters=True)
        args = (engine, archive, scratch, source, workspace, rev)
        def publish():
            return rm.publish_from_archive(*args, confirm_disposable=True)
        try:
            with engine.begin() as conn:
                conn.execute(text('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY'))
                journal._guard(conn)
                assert conn.connection.driver_connection.info.hostaddr == '127.0.0.1'
                assert conn.execute(text('SELECT count(*) FROM core.organization')).scalar_one() == 0
            unified_projection.apply_synthetic(item['state'], workspace, rev, target, org_code='REPORT_DEMO')
            reject(rm.publish_from_archive, *args)
            reject(lambda: rm.publish_from_archive(*args[:-1], rev-1, confirm_disposable=True))

            # A failure after both drafts and the seal must leave no partial batch.
            with patch.object(rm, '_verify_links', side_effect=ValueError('late readback failure')) as check:
                reject(publish)
                check.assert_called_once()
            with engine.connect() as conn:
                assert conn.execute(text('SELECT count(*) FROM reporting.report_snapshot')).scalar_one() == 0
                assert conn.execute(text('SELECT to_regclass(:t)'), {'t': rm.REPORT_MAP}).scalar_one() is None

            proof = publish()
            assert proof['reports_verified'] == 2 and proof['fields_verified'] == 2 * len(rm.COLS)
            assert proof['publication_committed'] and proof['fresh_connection_verified']
            assert not proof['approvals_transferred'] and not proof['production_authorized']
            reject(publish)
            with engine.begin() as conn:
                conn.execute(text('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ'))
                journal._guard(conn)
                prepared = rm._report_context(conn, snap, workspace)
                rows = conn.execute(text('SELECT status,approved_by,approved_at FROM reporting.report_snapshot')).all()
                assert rows == [('draft',None,None)] * 2
                assert conn.execute(text('SELECT count(DISTINCT capture_source_revision) FROM ' + rm.REPORT_MAP)).scalar_one() == 2
                for statement in ('INSERT INTO {t} SELECT * FROM {t}', 'UPDATE {t} SET head_revision=0',
                                  'DELETE FROM {t}', 'TRUNCATE TABLE {t}'):
                    sp = conn.begin_nested()
                    try:
                        conn.execute(text(statement.format(t=rm.REPORT_MAP)))
                    except DBAPIError as exc:
                        assert exc.orig.sqlstate == '55000'
                    else:
                        raise AssertionError('Report identity mutation accepted')
                    finally:
                        sp.rollback()
                for change in ("label='changed'", "frozen_payload='{}'::jsonb", "input_manifest='{}'::jsonb",
                               "revision=revision+100", "created_at=created_at+interval '1 second'"):
                    with conn.begin_nested() as sp:
                        conn.execute(text('UPDATE reporting.report_snapshot SET ' + change))
                        reject(rm._verify_links, conn, prepared)
                        sp.rollback()
            engine.dispose()
            assert rm.verify_from_archive(*args)['mapping_sha256'] == proof['mapping_sha256']
            assert not list(scratch.iterdir())
            print('PASS two frozen reports, independent readback, rollback after seal, duplicate and mutation refusals')
        finally:
            engine.dispose()


def main():
    with tempfile.TemporaryDirectory() as td:
        dest,wid,ids,first,second=fixture(td);before=fingerprint(dest);snap=mp.full_snapshot(dest)
        from unittest.mock import Mock, patch
        unsafe = Mock()
        unsafe.url = URL.create('postgresql+psycopg', username='diavifin_test',
                                host='remote.invalid', port=5432, database='diavifin_test_rc301_v4_migration')
        with patch.dict(os.environ, DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST='1'):
            reject(rm.verify_from_archive, unsafe, None, None, None, wid, 0)
            unsafe.begin.assert_not_called()
        assert len(rm._complete_plan(snap,wid)['rows']) == 2
        missing = copy.deepcopy(snap)
        missing['report_inventory']['verified'].pop()
        reject(rm._complete_plan, missing, wid)
        historical = copy.deepcopy(snap)
        historical['workspaces'][wid]['state']['rows'][rm.FORM][0]['deleted'] = True
        assert len(rm._complete_plan(historical,wid)['rows']) == 1
        historical['workspaces'][wid]['state']['rows'][rm.FORM][1]['deleted'] = True
        reject(rm._complete_plan, historical, wid)
        report=rm.inventory(snap);print('report inventory',report)
        assert report['counts']=={'source_rows':2,'candidate_rows':2},report
        assert report['historical_receipts_checked']==2
        assert mp.report(snap,'0'*64)['report_snapshot_inventory']==report and fingerprint(dest)==before
        assert first not in json.dumps(report) and ids['editor'] not in json.dumps(report)
        plan=rm.prepare(snap,wid);assert len(plan['rows'])==2
        facts={r['source_id']:rm.strict_json(r['values']['frozen_payload'])['facts'][0]['value'] for r in plan['rows']}
        from decimal import Decimal
        assert facts=={first:Decimal('1234.5678'),second:Decimal('2345.6789')},facts
        for field,value,reason in [('source_type','manual','unsupported_preserve'),('scenario_id','missing','unsupported_preserve'),('export_document_id','missing','unsupported_preserve'),('approved_by','user','unsupported_preserve'),('input_manifest','{}','unsupported_preserve'),('label','changed','unsupported_preserve'),('revision',3,'unproven_preserve'),('unknown','value','unsupported_preserve')]:
            bad=copy.deepcopy(snap);bad['workspaces'][wid]['state']['rows'][rm.FORM][0]['values'][field]=value
            counts=rm.prepare(bad,wid)['report']['counts'];assert counts.get(reason)==1 and counts['candidate_rows']==1,(field,counts)
        bad=copy.deepcopy(snap);bad['report_inventory']['verified']=[];assert rm.prepare(bad,wid)['report']['counts']['unproven_preserve']==2
        bad=copy.deepcopy(snap);bad['report_inventory']['verified'].append(bad['report_inventory']['verified'][0]);reject(rm.prepare,bad,wid)
        bad=copy.deepcopy(snap);bad['workspaces'][wid]['state']['rows'][rm.FORM][0]['deleted']=True;assert rm.prepare(bad,wid)['report']['counts']['archived_preserve']==1
        bad=copy.deepcopy(snap);duplicate=copy.deepcopy(bad['workspaces'][wid]['state']['rows'][rm.FORM][0]);duplicate['id']='duplicate';bad['workspaces'][wid]['state']['rows'][rm.FORM].append(duplicate);assert rm.prepare(bad,wid)['report']['counts']['duplicate_revision_preserve']==2
        bad=copy.deepcopy(snap);bad['workspaces'][wid]['state']['rows']['core.period'][0]['values']['label']='Changed anchor';assert rm.prepare(bad,wid)['report']['counts']['dependency_preserve']==2
        reject(rm.strict_json,'{"a":1,"a":2}');reject(rm.strict_json,'{"x":NaN}');reject(rm.strict_json,'{"x":"\\u0000"}')
        assert rm.json_equal(rm.strict_json('{"a":1234.1234567890123456789}'),rm.strict_json('{"a":1234.123456789012345678900}'))
        assert not rm.json_equal(rm.strict_json('{"a":1234.1234567890123456789}'),rm.strict_json('{"a":1234.1234567890123456788}'))
        assert not rm.json_equal(rm.strict_json('{"a":1}'),rm.strict_json('{"a":true}'))
        def verify_refusal(path,reason):
            # The restore boundary now rejects this file before any inventory
            # can be used for migration. It must leave the evidence intact.
            tamper_hash=fingerprint(path)
            try:
                mp.full_snapshot(path)
            except ValueError as exc:
                assert reason in str(exc),str(exc)
            else:
                raise AssertionError('Corrupt historical evidence accepted')
            assert fingerprint(path)==tamper_hash and fingerprint(dest)==before
            # Independently test the domain classifier on a read-only synthetic
            # fixture. No target is provisioned from this negative test.
            damaged=copy.deepcopy(snap)
            with sqlite3.connect(path.as_uri()+'?mode=ro',uri=True) as conn:
                conn.row_factory=sqlite3.Row
                conn.execute('PRAGMA query_only=ON')
                damaged['report_inventory']=rm.capture(conn,damaged['workspaces'])
            assert fingerprint(path)==tamper_hash
            assert rm.inventory(damaged)['counts']=={'source_rows':2,'unproven_preserve':1,'candidate_rows':1}

        # A foreign receipt author is invalid even when the account exists.
        tampered=dest.parent/'tampered.sqlite3';backup(dest,tampered);tampered.chmod(0o600)
        with sqlite3.connect(tampered) as conn:conn.execute('UPDATE pilot_financial_proofs SET actor_id=? WHERE workspace_id=? AND report_id=?',(ids['viewer'],wid,first))
        verify_refusal(tampered,'auteur')
        # A damaged historical input must stop restore even when its
        # original receipt still exists.
        altered=dest.parent/'tampered-history.sqlite3';backup(dest,altered);altered.chmod(0o600)
        with sqlite3.connect(altered) as conn:
            revision=conn.execute('SELECT source_revision FROM pilot_financial_proofs WHERE workspace_id=? AND report_id=?',(wid,first)).fetchone()[0]
            historical=json.loads(conn.execute('SELECT state FROM pilot_versions WHERE workspace_id=? AND revision=?',(wid,revision)).fetchone()[0])
            historical['rows']['accounting.statement_line'][0]['values']['amount']='9999.0000'
            conn.execute('UPDATE pilot_versions SET state=? WHERE workspace_id=? AND revision=?',(json.dumps(historical),wid,revision))
        verify_refusal(altered,'Contenu historique')
        sql_recipe(plan)
        reject(rm.postgres_synthetic,plan,'postgresql+psycopg://user:pass@remote.example/diavifin_test_fake')
        if '--persist-reports' in sys.argv:
            durable_recipe(td, dest, snap, wid)
            assert fingerprint(dest) == before
        elif '--postgres' in sys.argv:
            assert os.getenv('PGHOST')=='127.0.0.1' and os.getenv('PGDATABASE')=='diavifin_test_rc301_v4_migration'
            target=URL.create('postgresql+psycopg',username=os.environ['PGUSER'],password=os.environ['PGPASSWORD'],host=os.environ['PGHOST'],port=int(os.environ['PGPORT']),database=os.environ['PGDATABASE'])
            proof=rm.postgres_synthetic(plan,target);assert proof['rows_checked']==2 and proof['rolled_back']
            engine=create_engine(target,hide_parameters=True)
            try:
                with engine.connect() as conn:assert conn.execute(text("SELECT count(*) FROM core.organization WHERE code='RC22_REPORT_RECIPE'")).scalar_one()==0
            finally:engine.dispose()
        else:print('SKIP PostgreSQL report snapshot recipe: run isolated v4-migration profile')
        print('PASS historical report source revisions, stale capture preserved, actor tampering, exact JSON, SQL anchors, 8 readback alterations, rollback; no approval replay')

if __name__=='__main__':main()
