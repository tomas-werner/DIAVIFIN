"""RC22 synthetic selection only: exact source plan, SQL readback, rollback.
No production approval. Local SQLite is not PostgreSQL trigger evidence.
"""
import copy
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from sqlalchemy import text
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from backend import analysis_basis_rehearsal as basis, collaboration as c, unified_read as reader
from backend import normalized_journal_rehearsal as journal, cutover_readiness as cut
from tests.test_records import row,H
from tests.test_operational_bi_v4rc8 import populate
from tests.test_accounting_cutover_preflight_v4rc22 import fixture
from tests.test_unified_projection_rc312 import local_transaction_adapter

STAMP=datetime(2026,2,28,16,tzinfo=timezone.utc)

def reject(fn,*args):
    try:fn(*args)
    except ValueError:return
    raise AssertionError('Expected refusal')


def full_mapping(s):
    accounts={r['id']:r['values'] for r in s['rows']['accounting.account']}
    # Explicit classifications of the synthetic Sage fixture, not inferred in production.
    for v in accounts.values():
        if v['nature']=='other':
            v['nature']={'11110000':'equity','71110000':'income','44550000':'liability','34210000':'asset'}[v['code']]
    sid=s['rows'][basis.BASIS][0]['values']['balance_snapshot_id']
    s['rows']['accounting.mapping_rule']=[]
    for i,child in enumerate(s['rows']['accounting.balance_line']):
        if child['values']['snapshot_id']!=sid:continue
        aid=child['values']['account_id'];nature=accounts[aid]['nature']
        st='income_statement' if nature in ('income','expense') else 'balance_sheet'
        r=row('complete-mapping-'+str(i),dict(account_id=aid,statement_type=st,line_code='SYN-'+str(i),sign_multiplier=1,allocation_ratio='1.00000000',mapping_version=3,valid_from='2026-01-01',valid_until='2026-12-31'),'co')
        s['rows']['accounting.mapping_rule'].append(r)
    return s


def statement_case(s):
    s=copy.deepcopy(s);v=s['rows'][basis.BASIS][0]['values']
    snap=row('synthetic-statement',dict(period_id=v['period_id'],label='Synthetic statement',revision=1),'co','fy');snap['status']='approved'
    line=row('synthetic-statement-line',dict(snapshot_id=snap['id'],statement_type='balance_sheet',line_code='SYN',line_label='Synthetic',amount='123.4567',unit='MAD'),'co','fy');line['status']='approved'
    s['rows']['accounting.statement_snapshot']=[snap];s['rows']['accounting.statement_line']=[line]
    v.pop('balance_snapshot_id');v.pop('mapping_version');v['statement_snapshot_id']=snap['id']
    return s


def local_rehearsal(engine,s,wid,rev):
    # SQLite attachment is memory-only. These two toy tables do NOT prove
    # native PG triggers/FKs; the dedicated SQL recipe exercises them.
    with engine.begin() as conn:
        conn.execute(text('CREATE TABLE accounting.analysis_basis(id INTEGER PRIMARY KEY,company_id INTEGER,period_id INTEGER,balance_snapshot_id INTEGER,statement_snapshot_id INTEGER,mapping_version INTEGER,selected_by INTEGER,selected_at TEXT,UNIQUE(company_id,period_id))'))
        conn.execute(text('CREATE TABLE accounting.mapping_release(company_id INTEGER,mapping_version INTEGER,PRIMARY KEY(company_id,mapping_version))'))
    with engine.begin() as conn:
        journal._guard(conn);reader.read_verified(conn,s,wid,rev)
        plan=basis.prepare(s,wid,rev);assert len(plan['candidates'])==1,plan['report']
        x=plan['candidates'][0]
        company=conn.execute(text('SELECT company_id FROM pilot_bridge.projection_manifest WHERE workspace_id=:w'),{'w':wid}).scalar_one()
        ids=dict(conn.execute(text('SELECT source_id,target_id FROM pilot_bridge.source_map WHERE workspace_id=:w AND source_revision=:r'),{'w':wid,'r':rev}).all())
        snap=x['snapshot_table'];sid=ids[x['snapshot_id']];period=ids[x['period_id']];bal=snap=='accounting.balance_snapshot';line='accounting.balance_line' if bal else 'accounting.statement_line'
        version=x['mapping_version'];uid=999001 # toy synthetic actor, not a migrated identity
        expected={1:dict(company_id=company,period_id=period,balance_snapshot_id=sid if bal else None,statement_snapshot_id=None if bal else sid,mapping_version=version,selected_by=uid,selected_at=STAMP)}
        releases={version} if bal else set()
        tx=conn.begin_nested()
        try:
            # Test-only preparation, no source approval is replayed. Do not
            # put these updates in a production backend path.
            conn.execute(text('UPDATE '+line+" SET validation_status='validated' WHERE company_id=:c AND snapshot_id=:i"),{'c':company,'i':sid})
            conn.execute(text('UPDATE '+snap+" SET status='approved',approved_by=:u,approved_at=:t WHERE company_id=:c AND id=:i"),{'c':company,'i':sid,'u':uid,'t':STAMP.isoformat()})
            params={**expected[1],'selected_at':STAMP.isoformat()}
            conn.execute(text('INSERT INTO '+basis.BASIS+' (id,'+','.join(basis.COLS)+') VALUES (1,'+','.join(':'+k for k in basis.COLS)+')'),params)
            if bal:conn.execute(text('INSERT INTO '+basis.RELEASE+' VALUES(:c,:v)'),{'c':company,'v':version})
            proof=basis.verify(conn,company,expected,releases)
            assert proof=={'rows_verified':1,'fields_verified':7,'mapping_releases_verified':int(bal)}
            mutations=["UPDATE accounting.analysis_basis SET period_id=999", "UPDATE accounting.analysis_basis SET selected_by=42", "UPDATE accounting.analysis_basis SET selected_at='2026-02-28'", "UPDATE accounting.analysis_basis SET balance_snapshot_id=999", "DELETE FROM accounting.analysis_basis", 'UPDATE '+snap+" SET status='draft' WHERE id="+str(sid), 'UPDATE '+snap+' SET approved_by=NULL WHERE id='+str(sid), 'UPDATE '+line+" SET validation_status='draft' WHERE snapshot_id="+str(sid)]
            mutations.append('DELETE FROM accounting.mapping_release' if bal else 'INSERT INTO accounting.mapping_release VALUES('+str(company)+',3)')
            for sql in mutations:
                sp=conn.begin_nested()
                try:conn.execute(text(sql));reject(basis.verify,conn,company,expected,releases)
                finally:sp.rollback()
            assert basis.verify(conn,company,expected,releases)==proof
        finally:tx.rollback()
        assert all(conn.execute(text('SELECT count(*) FROM '+t)).scalar_one()==0 for t in (basis.BASIS,basis.RELEASE))
        reader.read_verified(conn,s,wid,rev) # all mapped business data restored


def archive_source(root):
    """Two periods, one balanced ledger and one statement, all from synthetic API events."""
    from tests.test_sage_intake_rc11 import setup
    from backend.backup import backup
    db,_,clients,wid,url,_ = setup(root)
    admin, editor = clients['admin'], clients['editor']
    def current():
        return admin.get(url).raise_for_status().json()
    old = current()
    rows = old['state']['rows']
    rows['accounting.account'].append(row('capital',dict(code='11110000',name='Test',account_class='1',
        nature='equity',active=True),'co'))
    rows['accounting.balance_snapshot'] = [row('bal',dict(period_id='wrong-period',revision=1,label='Synthetic'),'co','fy')]
    rows['accounting.balance_line'] = []
    rows['accounting.mapping_rule'] = []
    for account, debit, credit in (('cash','123.4567','0'),('capital','0','123.4567')):
        rows['accounting.balance_line'].append(row('line-'+account,dict(snapshot_id='bal',account_id=account,
            opening_debit='0',opening_credit='0',movement_debit=debit,movement_credit=credit,
            closing_debit=debit,closing_credit=credit),'co','fy'))
        rows['accounting.mapping_rule'].append(row('rule-'+account,dict(account_id=account,
            statement_type='balance_sheet',line_code='SYN-'+account,sign_multiplier=1,allocation_ratio='1.00000000',
            mapping_version=3,valid_from='2026-01-01',valid_until='2026-12-31'),'co'))
    rows['accounting.statement_snapshot'] = [row('st',dict(period_id='period',revision=1,label='Synthetic'),'co','fy')]
    rows['accounting.statement_line'] = [row('st-line',dict(snapshot_id='st',statement_type='balance_sheet',
        line_code='SYN',line_label='Synthetic',amount='123.4567',unit='MAD'),'co','fy')]
    rows[basis.BASIS] = [row('basis-a',dict(period_id='wrong-period',balance_snapshot_id='bal',mapping_version=3),'co','fy'),
                         row('basis-b',dict(period_id='period',statement_snapshot_id='st'),'co','fy')]
    admin.put(url,headers=H,json={'revision':old['revision'],'state':old['state']}).raise_for_status()
    forms = ['accounting.'+x for x in ('balance_snapshot','balance_line','statement_snapshot','statement_line')]
    for who, status in ((editor,'submitted'),(admin,'reviewed'),(admin,'approved')):
        raw = current()
        changes = [dict(form_code=form,record=dict(record,status=status),
                        expected_revision=raw['row_revisions'][record['id']])
                   for form in forms for record in raw['state']['rows'][form]]
        who.patch(url+'/records',headers=H,json={'base_revision':raw['revision'],'changes':changes}).raise_for_status()
    c._engine.dispose()
    c._engine = None
    source = root/'frozen.sqlite3'
    backup(db,source)
    source.chmod(0o600)
    return source,wid


def durable_recipe(root):
    import os
    from unittest.mock import patch
    from sqlalchemy import create_engine
    from sqlalchemy.engine import URL
    from sqlalchemy.exc import DBAPIError
    from backend import archive_projection, migration_preservation as mp, unified_projection
    from backend.archive_key import init_key
    from backend.encrypted_backup import provision
    from backend.recovery_drill import fingerprint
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
    archive = archives/'analysis.dfb'
    with patch.dict(os.environ, DIAVIFIN_BACKUP_KEY_FILE=str(root/'backup.key'),
                    DIAVIFIN_ARCHIVE_KEY_FILE=str(root/'vault.key'), DIAVIFIN_DB_MODE='sqlite',
                    DIAVIFIN_CLOUD_MIRROR='0'):
        init_key()
        provision()
        source,wid = archive_source(root)
        before = fingerprint(source)
        mp.create(source,archive,scratch)
        snap = mp.full_snapshot(source)
        item = snap['workspaces'][wid]
        rev = item['revision']
        args = (engine, archive, scratch, source, wid, rev)
        def preserve():
            return basis.preserve_from_archive(*args, confirm_disposable=True)
        try:
            with engine.begin() as conn:
                conn.execute(text('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY'))
                journal._guard(conn)
                assert conn.connection.driver_connection.info.hostaddr == '127.0.0.1'
                assert conn.execute(text('SELECT count(*) FROM core.organization')).scalar_one() == 0
            unified_projection.apply_synthetic(item['state'], wid, rev, target, org_code='BASIS_DEMO')
            reject(basis.preserve_from_archive, *args)
            reject(lambda: basis.preserve_from_archive(*args[:-1], rev-1, confirm_disposable=True))
            with patch.object(archive_projection,'verify_seal',side_effect=ValueError('late failure')) as check:
                reject(preserve)
                check.assert_called_once()
            table = 'pilot_bridge.analysis_candidate'
            with engine.connect() as conn:
                assert conn.execute(text('SELECT to_regclass(:t)'), {'t':table}).scalar_one() is None
            proof = preserve()
            assert proof['candidates_verified']==2 and proof['lines_verified']==3 and proof['rules_verified']==2
            assert proof['publication_committed'] and proof['fresh_connection_verified']
            assert not any(proof[k] for k in ('mapping_certified','historical_approval_verified',
                                              'official_selection_activated','production_authorized'))
            reject(preserve)
            with engine.begin() as conn:
                conn.execute(text('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ'))
                journal._guard(conn)
                for official in (basis.BASIS,basis.RELEASE):
                    assert conn.execute(text('SELECT count(*) FROM '+official)).scalar_one()==0
                for snapshot in ('accounting.balance_snapshot','accounting.statement_snapshot'):
                    assert conn.execute(text('SELECT status,approved_by,approved_at FROM '+snapshot)).one()==('draft',None,None)
                for statement in ('INSERT INTO {t} SELECT * FROM {t}', 'UPDATE {t} SET source_revision=0',
                                  'DELETE FROM {t}', 'TRUNCATE TABLE {t}'):
                    sp = conn.begin_nested()
                    try:
                        conn.execute(text(statement.format(t=table)))
                    except DBAPIError as exc:
                        assert exc.orig.sqlstate == '55000'
                    else:
                        raise AssertionError('Mutable historical selection')
                    finally:
                        sp.rollback()
                for change in ("UPDATE accounting.statement_line SET amount=amount+0.0001",
                               "UPDATE accounting.mapping_rule SET line_code='OTHER'",
                               'ALTER TABLE '+table+' DISABLE TRIGGER archive_immutable',
                               'GRANT SELECT ON '+table+' TO PUBLIC'):
                    with conn.begin_nested() as sp:
                        conn.execute(text(change))
                        reject(basis._project,conn,snap,wid,False)
                        sp.rollback()
                with conn.begin_nested() as sp:
                    conn.execute(text('ALTER TABLE '+table+' DISABLE TRIGGER archive_immutable'))
                    conn.execute(text('UPDATE '+table+' SET line_ids=ARRAY[999]::bigint[]'))
                    conn.execute(text('ALTER TABLE '+table+' ENABLE TRIGGER archive_immutable'))
                    reject(basis._project,conn,snap,wid,False)
                    sp.rollback()
            engine.dispose()
            assert basis.verify_from_archive(*args)['mapping_sha256']==proof['mapping_sha256']
            assert fingerprint(source)==before and not list(scratch.iterdir())
            print('PASS archive with balance and statement, 3 lines, 2 mapping rules, no official activation')
        finally:
            engine.dispose()


def main():
    with tempfile.TemporaryDirectory() as td:
        _,_,cl,wid,url,_=populate(td);a,e=cl['admin'],cl['editor'];current=lambda:a.get(url).raise_for_status().json()
        for ent in current()['state']['rows']['accounting.journal_entry']:
            for who,action in ((e,'submit'),(a,'review'),(a,'approve')):
                who.post(url+'/accounting-ledger/entries/'+ent['id']+'/action',headers=H,json={'revision':current()['revision'],'action':action}).raise_for_status()
        raw=current();rev=raw['revision'];partial=fixture(raw['state'],wid,rev)
        p=basis.prepare(partial,wid,rev)['report'];assert p['candidate_rows']==0 and p['preservation_reasons']=={'mapping_coverage_unresolved_preserve':1},p
        assert p['mapping_controls'].get('allocation_error',0)+p['mapping_controls'].get('unmapped',0)>0,p
        reject(basis._complete_plan,partial,wid,rev)
        s=full_mapping(copy.deepcopy(partial));before=copy.deepcopy(s)
        assert len(basis._complete_plan(s,wid,rev))==1
        p=basis.prepare(s,wid,rev)['report'];assert p['candidate_rows']==1 and p['mapping_controls'].get('mapped',0)>0,p
        assert cut.inventory(s,wid,rev)['analysis_selection_readiness']==p
        for key,value in [('allocation_ratio','0.50000000'),('valid_from','2027-01-01'),('mapping_version',4)]:
            bad=copy.deepcopy(s);rule=bad['rows']['accounting.mapping_rule'][0];rule['values'][key]=value
            if key=='valid_from':rule['values']['valid_until']='2027-12-31'
            # At least one rule with nonzero basis is selected for the mutations below.
            r=basis.prepare(bad,wid,rev)['report'];assert r['candidate_rows']==0,(key,r)
        bad=copy.deepcopy(s);v=bad['rows']['accounting.mapping_rule'][0]['values'];v['statement_type']='income_statement' if v['statement_type']=='balance_sheet' else 'balance_sheet';assert basis.prepare(bad,wid,rev)['report']['candidate_rows']==0
        bad=copy.deepcopy(s);bad['rows'][basis.BASIS][0]['deleted']=True;r=basis.prepare(bad,wid,rev)['report'];assert r['candidate_rows']==0 and r['archived_rows']==1
        bad=copy.deepcopy(s);dup=copy.deepcopy(bad['rows'][basis.BASIS][0]);dup['id']='duplicate-selection';bad['rows'][basis.BASIS].append(dup);assert basis.prepare(bad,wid,rev)['report']['preserved_active_rows']==2
        bad=copy.deepcopy(s);bad['rows']['accounting.balance_snapshot'][0]['status']='draft';assert basis.prepare(bad,wid,rev)['report']['candidate_rows']==0
        local_transaction_adapter(s,wid,rev,lambda eng:local_rehearsal(eng,s,wid,rev));assert s==before
        direct=statement_case(s);before=copy.deepcopy(direct);assert basis.prepare(direct,wid,rev)['report']['candidate_rows']==1
        local_transaction_adapter(direct,wid,rev,lambda eng:local_rehearsal(eng,direct,wid,rev));assert direct==before
        c._engine.dispose();c._engine=None
    print('PASS source selection: mapping completeness, balance and direct statement, 18 target alterations, exact readback and rollback; no historic approvals imported.')
    if '--persist-basis' in sys.argv:
        with tempfile.TemporaryDirectory() as td:
            durable_recipe(Path(td).resolve())
    else:
        print('SKIP PostgreSQL analysis selection: run isolated v4-migration profile')

if __name__=='__main__':main()
