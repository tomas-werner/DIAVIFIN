"""Ten live recipe tables, two distinct companies, one rollback boundary."""
import copy,sys,tempfile,re
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from sqlalchemy import event,text
from backend import (federated_transaction_rehearsal as f, combined_transaction_rehearsal as local,
    global_transaction_rehearsal as g, intercompany_migration as im, report_snapshot_migration as rm,
    migration_preservation as mp, collaboration as c, normalized_journal_rehearsal as j,
    analysis_basis_rehearsal as basis)
from tests.test_combined_transaction_rehearsal_v4rc22 import fixture,local_target,reject
from tests.test_global_transaction_rehearsal_v4rc22 import ddl as global_ddl
from tests.test_report_snapshot_migration_v4rc22 import fixture as report_fixture
from tests.test_reference_migration_v4rc22 import data as ref_data
from tests.test_records import row,H
from tests.test_operational_bi_v4rc8 import populate
from tests.test_accounting_cutover_preflight_v4rc22 import fixture as preflight_fixture
from tests.test_mission_projection_v4rc22 import add_mission
from tests.test_unified_projection_rc312 import local_transaction_adapter


def secondary_source():
    with tempfile.TemporaryDirectory() as td:
        dest,wid,*_=report_fixture(td,company_code='FEDERATED_SECONDARY')
        snap=mp.full_snapshot(dest)
        return snap,wid


def overlay(snap,wid,secondary,other):
    snap=copy.deepcopy(snap);snap['workspaces'][other]=copy.deepcopy(secondary['workspaces'][other])
    snap['report_inventory']=copy.deepcopy(secondary['report_inventory'])
    rows=snap['workspaces'][other]['state']['rows']
    rows.update(copy.deepcopy(ref_data()['w2']['state']['rows']))
    rows[im.FORM]=[row('synthetic-counterparty',dict(period_id='period',counterparty_company_id='primary-token',transaction_type='balance',reference='000012',transaction_date='2026-02-15',amount='1234.1234',currency_code='EUR',fx_rate_to_base='10.1234567890'),'co','fy')]
    binding={'source_sha256':im.digest(snap['workspaces']),'scope_reference':'Synthetic common scope only','links':[dict(workspace_id=other,company_source_id='co',counterparty_token='primary-token',counterparty_workspace_id=wid,counterparty_source_id='co')]}
    return snap,binding


# All approval writes below are test-only synthetic fixtures. They must never
# be moved into the backend migration path or applied to a source snapshot.
STAMP=datetime(2026,2,28,16,tzinfo=timezone.utc)
VERSION=999922
AMOUNT=Decimal('100.1234')


def stage_synthetic_selection(conn,stage,period,uid,*,balance):
    assert conn.in_nested_transaction()
    co=stage['company'];pg=conn.dialect.name=='postgresql'
    tab='accounting.balance_snapshot' if balance else 'accounting.statement_snapshot'
    sid=im._insert(conn,tab,dict(company_id=co,period_id=period,revision=VERSION,label='RC22 synthetic selection only',status='draft'))
    if balance:
        for code,nature,st,side,sign in (('599999991','asset','balance_sheet','debit',1),('799999991','income','income_statement','credit',-1)):
            aid=im._insert(conn,'accounting.account',dict(company_id=co,code=code,name='RC22 synthetic account',account_class=code[0],nature=nature,active=True,validation_status='validated'))
            debit,credit=(AMOUNT,Decimal(0)) if side=='debit' else (Decimal(0),AMOUNT)
            v=dict(company_id=co,snapshot_id=sid,account_id=aid,opening_debit=Decimal(0),opening_credit=Decimal(0),movement_debit=debit,movement_credit=credit,validation_status='validated')
            if not pg:v.update(closing_debit=debit,closing_credit=credit)
            im._insert(conn,'accounting.balance_line',v)
            end=conn.execute(text('SELECT end_date FROM core.period WHERE company_id=:c AND id=:p'),{'c':co,'p':period}).scalar_one()
            im._insert(conn,'accounting.mapping_rule',dict(company_id=co,account_id=aid,statement_type=st,line_code='RC22_SYN_'+side,sign_multiplier=sign,allocation_ratio=Decimal(1),mapping_version=VERSION,valid_from=end,validation_status='validated'))
    else:
        im._insert(conn,'accounting.statement_line',dict(company_id=co,snapshot_id=sid,statement_type='balance_sheet',line_code='RC22_SYN_DIRECT',line_label='Synthetic direct',amount=AMOUNT,unit='MAD',validation_status='validated'))
    conn.execute(text('UPDATE '+tab+" SET status='approved',approved_by=:u,approved_at=:t WHERE company_id=:c AND id=:i"),{'u':uid,'t':STAMP if pg else STAMP.isoformat(),'c':co,'i':sid})
    values=dict(company_id=co,period_id=period,balance_snapshot_id=sid if balance else None,statement_snapshot_id=None if balance else sid,mapping_version=VERSION if balance else None,selected_by=uid,selected_at=STAMP)
    bid=im._insert(conn,basis.BASIS,values)
    if balance and not pg:
        conn.execute(text('INSERT INTO accounting.mapping_release VALUES (:c,:v)'),{'c':co,'v':VERSION})
    expected={bid:values};releases={VERSION} if balance else set()
    proof=basis.verify(conn,co,expected,releases)
    assert proof=={'rows_verified':1,'fields_verified':7,'mapping_releases_verified':int(balance)}
    if pg:
        assert conn.execute(text("SELECT amount FROM accounting.v_official_financial_lines WHERE company_id=:c AND period_id=:p ORDER BY line_code"),{'c':co,'p':period}).scalars().all()==[AMOUNT]*(2 if balance else 1)
        if balance:assert conn.execute(text("SELECT control_status FROM accounting.v_mapping_basis_control WHERE company_id=:c AND period_id=:p"),{'c':co,'p':period}).scalars().all()==['mapped','mapped']
    assert all(conn.execute(text('SELECT count(*) FROM '+t)).scalar_one()>0 for t in (*f.TABLES,basis.BASIS))
    assert conn.execute(text('SELECT count(*) FROM accounting.analysis_basis b JOIN accounting.journal_entry e ON b.company_id=e.company_id AND b.period_id=e.period_id')).scalar_one()>0
    return expected,releases


def exercise_selection(conn,snap,wid,bindings,global_binding,*,faults=True):
    # Reviewer is synthetic and provisioned outside the federated savepoint;
    # never use or grant a historical source identity. All ACL changes here
    # belong to the disposable outer fixture and are also rolled back.
    original_acl=local._acl(conn);before=g._baseline(conn)
    co,org=conn.execute(text('SELECT id,organization_id FROM core.company')).one()
    src=snap['workspaces'][wid]['state']['rows'][basis.BASIS][0]['values']['period_id']
    period=conn.execute(text('SELECT target_id FROM pilot_bridge.source_map WHERE workspace_id=:w AND source_id=:s'),{'w':wid,'s':src}).scalar_one()
    outer=conn.begin_nested()
    try:
        pg=conn.dialect.name=='postgresql'
        v=dict(external_subject='rc22-federated-basis-test',active=True)
        if pg:v.update(email='basis-test@example.invalid',display_name='Synthetic reviewer only')
        uid=im._insert(conn,'core.app_user',v)
        conn.execute(text("INSERT INTO core.organization_member(organization_id,user_id,role_code,active) VALUES(:o,:u,'reviewer',true)"),{'o':org,'u':uid})
        conn.execute(text("INSERT INTO core.company_access(organization_id,company_id,user_id,role_code) VALUES(:o,:c,:u,'reviewer')"),{'o':org,'c':co,'u':uid})
        acl=local._acl(conn)
        for balance in (True,False):
            with f._transaction(conn,snap,wid,bindings,global_binding) as stage:
                expected,releases=stage_synthetic_selection(conn,stage,period,uid,balance=balance)
                assert not stage['selection_inventory']['primary']['historical_approval_verified']
            assert stage['result']['rollback_verified'];f._selection_empty(conn);local._empty(conn)
            assert local._acl(conn)==acl and g._baseline(conn)==before
            if faults:
                # Late failure, after both SQL components are populated.
                def fail_after_selection():
                    with f._transaction(conn,snap,wid,bindings,global_binding) as stage:
                        stage_synthetic_selection(conn,stage,period,uid,balance=balance)
                        raise ValueError('Injected failure after synthetic official selection')
                reject(fail_after_selection)
                f._selection_empty(conn);local._empty(conn)
                assert local._acl(conn)==acl and g._baseline(conn)==before
        # Public path refuses a target with a frozen mapping even when no
        # official selection is present, and does not erase its contents.
        with conn.begin_nested() as occupied:
            conn.execute(text('INSERT INTO accounting.mapping_release(company_id,mapping_version) VALUES(:c,:v)'),{'c':co,'v':VERSION})
            reject(f.rehearse,conn,snap,wid,bindings,global_binding)
            assert conn.execute(text('SELECT count(*) FROM accounting.mapping_release')).scalar_one()==1
            occupied.rollback()
    finally:outer.rollback()
    assert local._acl(conn)==original_acl and g._baseline(conn)==before
    f._selection_empty(conn);local._empty(conn)


def exercise(conn,snap,wid,bindings,global_binding,*,faults=True):
    original=copy.deepcopy(snap);before=g._baseline(conn);acl=local._acl(conn)
    result=f.rehearse(conn,snap,wid,bindings,global_binding)
    assert result['staged_tables']==10 and result['companies_checked']==2 and result['sealed_companies']==1
    assert result['analysis_selection_inventory']['primary']==basis.prepare(snap['workspaces'][wid]['state'],wid,snap['workspaces'][wid]['revision'])['report']
    assert result['analysis_selection_inventory']['primary']['active_rows']==1
    assert result['analysis_selection_inventory']['official_rows_written']==0
    assert not result['official_selection_included']
    assert result['rollback_verified'] and result['normalized_rows_persisted']==0 and not result['production_authorized']
    assert result['components']['local']['journal']['lines_verified']==6
    assert result['components']['references']['rows_checked']==2 and result['components']['intercompany']['rows_checked']==1 and result['components']['reports']['rows_checked']==2,result
    assert g._baseline(conn)==before and local._acl(conn)==acl;local._empty(conn)
    if faults:
        other=next(w for w in snap['workspaces'] if w!=wid)
        secondary=copy.deepcopy(snap)
        secondary['workspaces'][other]['state']['rows'][basis.BASIS]=[{'deleted':False},{'deleted':True}]
        inv=f._selection_inventory(secondary,wid)
        assert inv['secondary_source_rows']==2 and inv['secondary_active_preserved']==1
        bad=copy.deepcopy(global_binding);bad['source_sha256']='0'*64
        reject(f.rehearse,conn,snap,wid,bindings,bad)
        bad=copy.deepcopy(bindings);bad['document_metadata']['source_digest']='0'*64
        reject(f.rehearse,conn,snap,wid,bad,global_binding)
        verify=rm.verify
        def corrupt(connection,org,expected):
            assert all(connection.execute(text('SELECT count(*) FROM '+t)).scalar_one()>0 for t in f.TABLES)
            # The actual primary company from the sealed map is the
            # counterparty, not a second synthetic copy of the primary.
            assert connection.execute(text('SELECT count(*) FROM sector.intercompany_transaction i JOIN accounting.journal_entry e ON i.counterparty_company_id=e.company_id')).scalar_one()==3
            assert connection.execute(text('SELECT count(*) FROM reporting.report_snapshot r JOIN sector.intercompany_transaction i ON i.company_id=r.company_id AND i.period_id=r.period_id')).scalar_one()==2
            connection.execute(text("UPDATE reporting.report_snapshot SET label='corrupt'"))
            return verify(connection,org,expected)
        with patch.object(rm,'verify',side_effect=corrupt):reject(f.rehearse,conn,snap,wid,bindings,global_binding)
        assert g._baseline(conn)==before and local._acl(conn)==acl;local._empty(conn)
        insert=im._insert
        def fail(connection,table,values):
            result=insert(connection,table,values)
            if table==im.FORM:raise ValueError('Injected phase-2 failure')
            return result
        with patch.object(im,'_insert',side_effect=fail):reject(f.rehearse,conn,snap,wid,bindings,global_binding)
        assert g._baseline(conn)==before and local._acl(conn)==acl;local._empty(conn)
        def corrupt_anchor(connection,org,expected):
            connection.execute(text("UPDATE core.fiscal_year SET label='changed' WHERE company_id IN (SELECT id FROM core.company WHERE code LIKE 'INTERCO_FIXTURE_%')"))
            return verify(connection,org,expected)
        with patch.object(rm,'verify',side_effect=corrupt_anchor):reject(f.rehearse,conn,snap,wid,bindings,global_binding)
        assert g._baseline(conn)==before and local._acl(conn)==acl;local._empty(conn)
        assert f.rehearse(conn,snap,wid,bindings,global_binding)==result
    exercise_selection(conn,snap,wid,bindings,global_binding,faults=faults)
    assert snap==original
    return result


def add_global_tables(engine):
    # SQLite permits only ten attached schemas; translate these additional
    # fixture-only identifiers. PostgreSQL always uses native schemas.
    aliases={t:'main.'+t.replace('.','_') for t in ('reference.currency','reference.sector',*g.TABLES) if not t.startswith('reporting.')}
    pattern=re.compile(r'\b('+'|'.join(map(re.escape,aliases))+r')\b')
    @event.listens_for(engine,'before_cursor_execute',retval=True)
    def translate(conn,cursor,statement,parameters,context,executemany):
        return pattern.sub(lambda m:aliases[m[1]],statement),parameters
    # Reuse the DDL contract from the previous global fixture without its
    # separate core anchors. Collect DDL rather than run another attachment.
    class Capture:
        def execute(self,statement):
            sql=str(statement)
            if sql.startswith(('CREATE TABLE reference.','INSERT INTO reference.','CREATE TABLE sector.','CREATE TABLE reporting.')):conn.execute(statement)
    with engine.begin() as conn:
        global_ddl(Capture())
        conn.execute(text('CREATE TABLE accounting.analysis_basis(id INTEGER PRIMARY KEY,company_id INTEGER,period_id INTEGER,balance_snapshot_id INTEGER,statement_snapshot_id INTEGER,mapping_version INTEGER,selected_by INTEGER,selected_at TEXT,UNIQUE(company_id,period_id))'))
        conn.execute(text('CREATE TABLE accounting.mapping_release(company_id INTEGER,mapping_version INTEGER,PRIMARY KEY(company_id,mapping_version))'))


def main():
    secondary,other=secondary_source()
    with tempfile.TemporaryDirectory() as td:
        _,_,cl,wid,url,_=populate(td);a,e=cl['admin'],cl['editor'];current=lambda:a.get(url).raise_for_status().json()
        for ent in current()['state']['rows'][j.ENTRY]:
            for who,action in ((e,'submit'),(a,'review'),(a,'approve')):
                who.post(url+'/accounting-ledger/entries/'+ent['id']+'/action',headers=H,json={'revision':current()['revision'],'action':action}).raise_for_status()
        raw=current();rev=raw['revision'];state=preflight_fixture(add_mission(copy.deepcopy(raw['state'])),wid,rev)
        snap,bindings=fixture(state,wid,rev);snap,gb=overlay(snap,wid,secondary,other)
        def check(engine):
            add_global_tables(engine)
            with engine.begin() as conn:assert not exercise(conn,snap,wid,bindings,gb)['postgresql_executed']
            with engine.begin() as conn:local._empty(conn);g._check_empty(conn)
        local_transaction_adapter(snap['workspaces'][wid]['state'],wid,rev,lambda eng:local_target(eng,snap,wid,bindings,additional_test=check))
        assert current()['revision']==rev;c._engine.dispose();c._engine=None
    print('PASS ten simultaneous tables, shared sealed counterparty, two independent readbacks, early and late failures rolled back, source and ACL unchanged.')
    print('PASS synthetic balance and direct statement coexist with federated journal; mapping freeze, late rollback and occupied selection refusal checked.')
    print('SKIP PostgreSQL federated transaction: run isolated v4-migration profile')

if __name__=='__main__':main()
