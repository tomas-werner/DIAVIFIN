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


def main():
    with tempfile.TemporaryDirectory() as td:
        _,_,cl,wid,url,_=populate(td);a,e=cl['admin'],cl['editor'];current=lambda:a.get(url).raise_for_status().json()
        for ent in current()['state']['rows']['accounting.journal_entry']:
            for who,action in ((e,'submit'),(a,'review'),(a,'approve')):
                who.post(url+'/accounting-ledger/entries/'+ent['id']+'/action',headers=H,json={'revision':current()['revision'],'action':action}).raise_for_status()
        raw=current();rev=raw['revision'];partial=fixture(raw['state'],wid,rev)
        p=basis.prepare(partial,wid,rev)['report'];assert p['candidate_rows']==0 and p['preservation_reasons']=={'mapping_coverage_unresolved_preserve':1},p
        assert p['mapping_controls'].get('allocation_error',0)+p['mapping_controls'].get('unmapped',0)>0,p
        s=full_mapping(copy.deepcopy(partial));before=copy.deepcopy(s)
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
    print('SKIP PostgreSQL analysis selection: run isolated v4-migration profile')

if __name__=='__main__':main()
