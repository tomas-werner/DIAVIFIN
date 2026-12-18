"""Global reference migration inventory, exact SQL readback and rollback.
Only synthetic rows; PostgreSQL physical rehearsal is a separate CI step.
"""
import copy
import json
import os
import sys
import tempfile
from pathlib import Path
from decimal import Decimal
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from backend import reference_migration as r, collaboration as c
from backend.backup import backup
from backend.recovery_drill import fingerprint
from tests.test_records import row, H
from tests.test_operational_bi_v4rc8 import populate
from tools.audit_cloud7 import build_inventory


def data():
    rate=row('rate-id',dict(base_currency='EUR',quote_currency='MAD',rate_date='2026-01-02',rate='10.1234567890',source_reference='000012'))
    obs=row('obs-id',dict(indicator_code='000007',indicator_label='Synthetic benchmark',country_code='MA',sector_code='TRADE',observed_on='2026-01-01',value='-1234.1234',unit='MAD',source_reference='SYNTHETIC',population_description='Synthetic sample',sample_size=0,statistic='median',published_on='2026-01-02',retrieved_at='2026-01-03T10:11:12.123456+01:00'))
    rows={r.FX:[rate],r.OBS:[obs]}
    return {'w1':{'revision':1,'state':{'rows':copy.deepcopy(rows)}},'w2':{'revision':4,'state':{'rows':copy.deepcopy(rows)}}}


def rejected(fn,*args):
    try:fn(*args)
    except ValueError:return
    raise AssertionError('Expected rejection')


def sqlite_rehearsal(plan):
    e=create_engine('sqlite://')
    try:
        with e.connect() as conn:
            conn.execute(text("ATTACH DATABASE ':memory:' AS reference"))
            conn.execute(text('PRAGMA foreign_keys=ON'))
            conn.execute(text('CREATE TABLE reference.currency(code TEXT PRIMARY KEY)'))
            conn.execute(text('CREATE TABLE reference.sector(code TEXT PRIMARY KEY)'))
            conn.execute(text("INSERT INTO reference.currency VALUES ('MAD'),('EUR'),('USD'),('GBP')"))
            conn.execute(text("INSERT INTO reference.sector VALUES ('TRADE')"))
            conn.execute(text('CREATE TABLE reference.exchange_rate(id INTEGER PRIMARY KEY,base_currency TEXT NOT NULL REFERENCES currency(code),quote_currency TEXT NOT NULL REFERENCES currency(code),rate_date TEXT NOT NULL,rate TEXT NOT NULL,source_reference TEXT NOT NULL,UNIQUE(base_currency,quote_currency,rate_date,source_reference),CHECK(base_currency<>quote_currency))'))
            conn.execute(text('CREATE TABLE reference.economic_observation(id INTEGER PRIMARY KEY,indicator_code TEXT NOT NULL,indicator_label TEXT NOT NULL,country_code TEXT,sector_code TEXT REFERENCES sector(code),observed_on TEXT NOT NULL,value TEXT NOT NULL,unit TEXT NOT NULL,source_reference TEXT NOT NULL,population_description TEXT,sample_size INTEGER,statistic TEXT,published_on TEXT,retrieved_at TEXT NOT NULL)'))
            conn.commit(); tx=conn.begin()
            try:
                ids=r._insert_synthetic(conn,plan);proof=r.verify(conn,plan,ids)
                assert proof=={'tables_checked':2,'rows_checked':2,'fields_checked':18,'origins_preserved_in_plan':4},proof
                assert Decimal(conn.execute(text('SELECT rate FROM reference.exchange_rate')).scalar_one())==Decimal('10.1234567890')
                assert conn.execute(text('SELECT source_reference FROM reference.exchange_rate')).scalar_one()=='000012'
                for sql in ("UPDATE reference.exchange_rate SET rate='10.1234567891'", "UPDATE reference.exchange_rate SET source_reference='12'", "UPDATE reference.economic_observation SET value='-1234.1235'", "UPDATE reference.economic_observation SET retrieved_at='2026-01-03 09:11:12.123457+00:00'", "UPDATE reference.economic_observation SET sample_size=NULL", "DELETE FROM reference.economic_observation", "INSERT INTO reference.exchange_rate(base_currency,quote_currency,rate_date,rate,source_reference) VALUES('USD','MAD','2026-01-02','10','other')"):
                    save=conn.begin_nested()
                    try:conn.execute(text(sql));rejected(r.verify,conn,plan,ids)
                    finally:save.rollback()
                rejected(r._insert_synthetic,conn,plan)
            finally:tx.rollback()
            for table in r.TABLES:assert conn.execute(text('SELECT count(*) FROM '+table)).scalar_one()==0
            conn.rollback()
            # Missing seed data causes the entire transaction to roll back.
            conn.execute(text("DELETE FROM reference.sector WHERE code='TRADE'"));conn.commit()
            tx=conn.begin()
            try:rejected(r._insert_synthetic,conn,plan)
            finally:tx.rollback()
            assert conn.execute(text('SELECT count(*) FROM reference.exchange_rate')).scalar_one()==0
    finally:e.dispose()


def durable_recipe(root):
    from unittest.mock import patch
    from sqlalchemy.exc import DBAPIError
    from backend.archive_key import init_key
    from backend.encrypted_backup import provision
    from backend import archive_projection, migration_preservation as mp, unified_projection
    from backend import normalized_journal_rehearsal as journal
    from tests.test_sage_intake_rc11 import setup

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
    archive = archives/'references.dfb'
    with patch.dict(os.environ, DIAVIFIN_BACKUP_KEY_FILE=str(root/'backup.key'),
                    DIAVIFIN_ARCHIVE_KEY_FILE=str(root/'vault.key'), DIAVIFIN_DB_MODE='sqlite',
                    DIAVIFIN_CLOUD_MIRROR='0'):
        init_key()
        provision()
        db, _, clients, workspace, url, _ = setup(root)
        admin = clients['admin']
        old = admin.get(url).raise_for_status().json()
        old['state']['rows'].update(data()['w1']['state']['rows'])
        admin.put(url, headers=H, json={'revision':old['revision'], 'state':old['state']}).raise_for_status()
        other = admin.post('/api/collab/admin/workspaces', headers=H, json={'label':'Other synthetic'}).raise_for_status().json()['id']
        foreign = c.empty_state()
        foreign['rows'] = data()['w2']['state']['rows']
        foreign['rows'][r.OBS][0]['values']['indicator_code'] = 'OTHER'
        admin.put('/api/collab/workspaces/'+other, headers=H, json={'revision':0,'state':foreign}).raise_for_status()
        c._engine.dispose()
        c._engine = None
        source = root/'frozen.sqlite3'
        backup(db, source)
        source.chmod(0o600)
        digest = fingerprint(source)
        mp.create(source, archive, scratch)
        snap = mp.full_snapshot(source)
        item = snap['workspaces'][workspace]
        rev = item['revision']
        args = (engine, archive, scratch, source, workspace, rev)
        def publish():
            return r.publish_from_archive(*args, confirm_disposable=True)
        try:
            with engine.begin() as conn:
                conn.execute(text('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY'))
                journal._guard(conn)
                assert conn.connection.driver_connection.info.hostaddr == '127.0.0.1'
                assert conn.execute(text('SELECT count(*) FROM core.organization')).scalar_one() == 0
            unified_projection.apply_synthetic(item['state'], workspace, rev, target, org_code='REF_DEMO')
            rejected(r.publish_from_archive, *args)
            rejected(lambda: r.publish_from_archive(*args[:-1], rev-1, confirm_disposable=True))
            rejected(lambda: r.publish_from_archive(*args[:-2], other, snap['workspaces'][other]['revision'],
                                                    confirm_disposable=True))
            with patch.object(r, '_verify_private', side_effect=ValueError('late failure')) as check:
                rejected(publish)
                check.assert_called_once()
            with engine.connect() as conn:
                for table in r.PRIVATE_TABLES.values():
                    assert conn.execute(text('SELECT to_regclass(:t)'), {'t':table}).scalar_one() is None
            proof = publish()
            assert proof['exchange_rates_verified'] == proof['observations_verified'] == 1
            assert proof['fields_verified'] == 18 and proof['fresh_connection_verified'] and proof['publication_committed']
            assert not any(proof[k] for k in ('cross_workspace_visibility_authorized','approvals_transferred','production_authorized'))
            assert all(x not in json.dumps(proof) for x in (workspace, other, 'Synthetic benchmark', 'rate-id'))
            rejected(publish)
            with engine.begin() as conn:
                conn.execute(text('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ'))
                journal._guard(conn)
                company = conn.execute(text('SELECT company_id FROM pilot_bridge.projection_manifest')).scalar_one()
                rows = r._private_rows(snap['workspaces'], workspace, company)
                for form, table in r.PRIVATE_TABLES.items():
                    assert conn.execute(text('SELECT count(*) FROM '+form)).scalar_one() == 0
                    assert conn.execute(text('SELECT workspace_id FROM '+table)).scalar_one() == workspace
                    for statement in ('INSERT INTO {t} SELECT * FROM {t}', 'UPDATE {t} SET source_revision=0',
                                      'DELETE FROM {t}', 'TRUNCATE TABLE {t}'):
                        sp = conn.begin_nested()
                        try:
                            conn.execute(text(statement.format(t=table)))
                        except DBAPIError as exc:
                            assert exc.orig.sqlstate == '55000'
                        else:
                            raise AssertionError('Private mutation accepted')
                        finally:
                            sp.rollback()
                    for privilege in ('SELECT', 'SELECT (source_reference)'):
                        with conn.begin_nested() as sp:
                            conn.execute(text('GRANT '+privilege+' ON '+table+' TO PUBLIC'))
                            rejected(r._verify_private, conn, rows)
                            sp.rollback()
                    with conn.begin_nested() as sp:
                        conn.execute(text('ALTER TABLE '+table+' DISABLE TRIGGER private_reference_immutable'))
                        rejected(r._verify_private, conn, rows)
                        change = 'rate=rate+0.0000000001' if form == r.FX else 'value=value+0.0001'
                        conn.execute(text('UPDATE '+table+' SET '+change))
                        conn.execute(text('ALTER TABLE '+table+' ENABLE TRIGGER private_reference_immutable'))
                        rejected(r._verify_private, conn, rows)
                        sp.rollback()
                assert conn.execute(text('SELECT indicator_code FROM '+r.PRIVATE_TABLES[r.OBS])).scalar_one() == '000007'
            engine.dispose()
            assert r.verify_from_archive(*args)['mapping_sha256'] == proof['mapping_sha256']
            assert fingerprint(source) == digest and not list(scratch.iterdir())
            print('PASS company reference archive, 2 workspaces, 18 fields, isolated tables, rollback, mutation refusal')
        finally:
            engine.dispose()


def main():
    raw=data(); before=copy.deepcopy(raw);plan=r.prepare(raw)
    assert raw==before and plan['report']['candidate_source_rows']==4 and plan['report']['candidate_target_rows']==2
    assert all(len(x['origins'])==2 for x in plan['rows'])
    assert {o['workspace_id'] for x in plan['rows'] for o in x['origins']}=={'w1','w2'}
    assert all(len(o['row_sha256'])==64 and len(o['source_state_sha256'])==64 for x in plan['rows'] for o in x['origins'])
    assert not plan['report']['cross_workspace_visibility_authorized'] and not plan['report']['production_authorized']
    inventory=build_inventory()
    for table, fields in r.CONTRACT.items():
        assert set(fields)<=set(inventory.tables[table]['columns'])
    for form,field,value in ((r.FX,'rate','0'),(r.FX,'rate','1.12345678901'),(r.FX,'rate','10000000000'),(r.FX,'rate',True),(r.FX,'base_currency','JPY'),(r.FX,'quote_currency','EUR'),(r.FX,'rate_date','2026-02-30'),(r.FX,'source_reference',''),(r.FX,'unknown','secret'),(r.OBS,'value','1.12345'),(r.OBS,'value','10000000000000000'),(r.OBS,'country_code','MAR'),(r.OBS,'sector_code','unknown'),(r.OBS,'sample_size',-1),(r.OBS,'sample_size',2147483648),(r.OBS,'published_on','2025-12-31'),(r.OBS,'published_on','2026-01-04'),(r.OBS,'retrieved_at',None),(r.OBS,'retrieved_at','2026-01-03T10:11:12'),(r.OBS,'retrieved_at','2026-01-03T10:11:12-00:00'),(r.OBS,'retrieved_at','2025-12-31T23:59:59Z'),(r.OBS,'indicator_label','')):
        bad=copy.deepcopy(raw);bad['w1']['state']['rows'][form][0]['values'][field]=value
        q=r.prepare(bad)['report'];assert q['forms'][form]['invalid_preserve']==1,(form,field,q)
        assert q['source_rows']==4 and q['candidate_source_rows'] in (2,3)
        if field not in r.KEYS[form]:
            assert q['candidate_source_rows']==2 and q['forms'][form]['conflict_preserve']==1
    for form,field,value in ((r.FX,'rate','10.1234567891'),(r.OBS,'value','-1234.1235'),(r.OBS,'retrieved_at','2026-01-03T09:11:12.123457Z')):
        bad=copy.deepcopy(raw);bad['w2']['state']['rows'][form][0]['values'][field]=value
        q=r.prepare(bad);assert q['report']['forms'][form]['conflict_preserve']==2 and all(x['table']!=form for x in q['rows'])
    bad=copy.deepcopy(raw);bad['w2']['state']['rows'][r.FX][0]['status']='approved'
    assert r.prepare(bad)['report']['forms'][r.FX]['conflict_preserve']==2
    bad=copy.deepcopy(raw);bad['w1']['state']['rows'][r.FX][0]['deleted']='2026-01-03';bad['w2']['state']['rows'][r.OBS][0]['company']='co'
    q=r.prepare(bad)['report'];assert q['forms'][r.FX]['archived_preserve']==1 and q['forms'][r.OBS]['scope_preserve']==1
    bad=copy.deepcopy(raw);bad['w1']['state']['rows'][r.OBS][0]['id']='rate-id';rejected(r.prepare,bad)
    assert r.prepare({})['report']['candidate_target_rows']==0
    selected = r._private_rows(raw, 'w1', 42)
    assert all(len(group)==1 and next(iter(group.values()))['company_id']==42 for group in selected.values())
    for form, field, value in ((r.FX, 'rate', '10.1234567891'), (r.OBS, 'value', '-1234.1235')):
        conflict=copy.deepcopy(raw)
        conflict['w2']['state']['rows'][form][0]['values'][field]=value
        rejected(r._private_rows, conflict, 'w1', 42)
    duplicate=copy.deepcopy(raw)
    duplicate['w1']['state']['rows'][r.FX].append(dict(raw['w1']['state']['rows'][r.FX][0], id='another'))
    assert len(r._private_rows(duplicate, 'w1', 42)[r.FX])==2
    sqlite_rehearsal(plan)
    # Exercise the actual verified frozen pilot path, not just a synthetic map.
    with tempfile.TemporaryDirectory() as td:
        db,_,clients,wid,url,_=populate(td);admin=clients['admin'];old=admin.get(url).raise_for_status().json();s=old['state']
        s['rows'].update(copy.deepcopy(raw['w1']['state']['rows']))
        admin.put(url,headers=H,json={'revision':old['revision'],'state':s}).raise_for_status()
        c._engine.dispose();c._engine=None
        dest=Path(td)/'frozen.sqlite3';backup(db,dest);digest=fingerprint(dest)
        result=r.inspect_frozen(dest);assert result['verified_pilot_snapshot'] and result['source_unchanged'] and result['candidate_source_rows']==2,result
        assert fingerprint(dest)==digest and '000012' not in json.dumps(result) and 'rate-id' not in json.dumps(result)
        sidecar=Path(str(dest)+'-wal');sidecar.touch();rejected(r.inspect_frozen,dest);sidecar.unlink()
    rejected(r.postgres_synthetic,raw,'postgresql+psycopg://user:pass@remote.example/diavifin_test_fake')
    if '--postgres' in sys.argv:
        assert os.getenv('PGHOST')=='127.0.0.1' and os.getenv('PGDATABASE')=='diavifin_test_rc301_v4_migration'
        target=URL.create('postgresql+psycopg',username=os.environ['PGUSER'],password=os.environ['PGPASSWORD'],host=os.environ['PGHOST'],port=int(os.environ['PGPORT']),database=os.environ['PGDATABASE'])
        proof=r.postgres_synthetic(raw,target);assert proof['rows_checked']==2 and proof['rolled_back']
        e=create_engine(target,hide_parameters=True)
        try:
            with e.connect() as conn:
                for table in r.TABLES:assert conn.execute(text('SELECT count(*) FROM '+table)).scalar_one()==0
        finally:e.dispose()
        print('PASS physical PostgreSQL reference rehearsal and rollback')
    if '--persist-references' in sys.argv:
        with tempfile.TemporaryDirectory() as td:
            durable_recipe(Path(td).resolve())
    print('PASS global reference inventory, 22 invalid value cases, 4 conflicts, archive/scope preservation, 7 target alterations, frozen-source verification; no global publication')


if __name__=='__main__':main()
