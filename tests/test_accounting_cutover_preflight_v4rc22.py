"""Synthetic source + independent read-only SQL recipe; never official posting."""
import copy
import json
import sys
import tempfile
from pathlib import Path
from decimal import Decimal
from sqlalchemy import text
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from backend import accounting_cutover_preflight as ap, collaboration as c, cutover_readiness as cut
from backend import unified_projection as unified
from tests.test_operational_bi_v4rc8 import populate
from tests.test_records import row, H
from tests.test_unified_projection_rc312 import local_transaction_adapter
from tests.test_accounting_projection_v4rc22 import add_accounting

B,R=ap.BASIS,ap.RECON
OK_B='source_dependencies_consistent_target_approval_required'
OK_R='source_dependencies_consistent_normalized_journal_required'


def rejected(fn,*args):
    try:fn(*args)
    except ValueError:return
    raise AssertionError('Expected refusal')


def fixture(state,wid,rev):
    s=add_accounting(copy.deepcopy(state));rows=s['rows']
    snap=rows['accounting.balance_snapshot'][0];snap['status']='approved'
    for child in rows['accounting.balance_line']:
        if child['values']['snapshot_id']==snap['id']:child['status']='approved'
    # Synthetic declaration only. The target snapshot remains a draft.
    rows[B]=[row('basis-test',dict(period_id=snap['values']['period_id'],balance_snapshot_id=snap['id'],mapping_version=3,selected_by='historical-user',selected_at='2026-02-28T15:00:00+00:00'),'co','fy')]
    p=unified.prepare(s,wid,rev)
    bank=next(r for r in rows['treasury.bank_transaction'] if Decimal(str(r['values']['credit'] or 0))>0)
    line=next(r for r in p['ledger']['lines'] if r['account_code']=='51410000' and r['debit']>0)
    rows[R]=[row('reconciliation-test',dict(bank_transaction_id=bank['id'],journal_line_id=line['source_line_id'],matched_on='2026-02-28',matched_amount_base='1.0001',method='manual'),'co','fy')]
    return s


def main():
    with tempfile.TemporaryDirectory() as td:
        _,_,clients,wid,url,_=populate(td);a,e=clients['admin'],clients['editor'];current=lambda:a.get(url).raise_for_status().json()
        for entry in current()['state']['rows']['accounting.journal_entry']:
            for who,action in ((e,'submit'),(a,'review'),(a,'approve')):
                who.post(url+'/accounting-ledger/entries/'+entry['id']+'/action',headers=H,json={'revision':current()['revision'],'action':action}).raise_for_status()
        raw=current();rev=raw['revision'];s=fixture(raw['state'],wid,rev);before=copy.deepcopy(s)
        report=ap.inspect(s,wid,rev)
        assert report['analysis_basis']['counts']=={OK_B:1},report
        assert report['bank_reconciliation']['counts']=={OK_R:1},report
        assert s==before and report['normalized_rows_written']==0 and not report['production_authorized'] and not report['mapping_frozen']
        assert 'historical-user' not in json.dumps(report) and 'basis-test' not in json.dumps(report)
        assert cut.inventory(s,wid,rev)['accounting_dependency_preflight']==report
        assert cut.inventory(s,wid,rev)['rows_by_form'][B]=={'unmapped_preserve':1}
        assert cut.inventory(s,wid,rev)['rows_by_form'][R]=={'unmapped_preserve':1}
        def inspect(bad,section,reason,n=1):
            rr=ap.inspect(bad,wid,rev)[section];assert rr['counts'].get(reason)==n,rr
            assert rr['source_rows']==sum(rr['counts'].values()) and rr['rows_migrated']==0
        for key,value,reason in [('period_id','missing','invalid_or_unmapped_preserve'),('statement_snapshot_id','other','invalid_or_unmapped_preserve'),('mapping_version',0,'invalid_or_unmapped_preserve'),('mapping_version',4,'mapping_version_incomplete_preserve'),('selected_at','2026-02-28','invalid_or_unmapped_preserve'),('selected_by',12,'invalid_or_unmapped_preserve'),('unexpected','x','invalid_or_unmapped_preserve')]:
            bad=copy.deepcopy(s);bad['rows'][B][0]['values'][key]=value;inspect(bad,'analysis_basis',reason)
        bad=copy.deepcopy(s);bad['rows']['accounting.balance_snapshot'][0]['status']='draft';inspect(bad,'analysis_basis','source_snapshot_not_approved_preserve')
        bad=copy.deepcopy(s);bad['rows']['accounting.mapping_rule'][0]['values']['valid_from']='2027-01-01';bad['rows']['accounting.mapping_rule'][0]['values']['valid_until']='2027-12-31';inspect(bad,'analysis_basis','mapping_version_outside_period_preserve')
        bad=copy.deepcopy(s);dup=copy.deepcopy(bad['rows'][B][0]);dup['id']='basis-duplicate';bad['rows'][B].append(dup);inspect(bad,'analysis_basis','duplicate_period_preserve',2)
        bad=copy.deepcopy(s);bad['rows'][B][0]['deleted']=True;inspect(bad,'analysis_basis','archived_preserve')
        # Also exercise a statement-only selection without a mapping version.
        bad=copy.deepcopy(s);snap=row('statement-test',dict(period_id=bad['rows'][B][0]['values']['period_id'],label='Synthetic statement',revision=1),'co','fy');snap['status']='approved';bad['rows']['accounting.statement_snapshot']=[snap]
        line=row('statement-line-test',dict(snapshot_id=snap['id'],statement_type='balance_sheet',line_code='TEST',line_label='Synthetic',amount='1.0000',unit='MAD'),'co','fy');line['status']='approved';bad['rows']['accounting.statement_line']=[line]
        v=bad['rows'][B][0]['values'];v.pop('balance_snapshot_id');v.pop('mapping_version');v['statement_snapshot_id']=snap['id'];inspect(bad,'analysis_basis',OK_B)
        bad['rows']['accounting.statement_line']=[];inspect(bad,'analysis_basis','snapshot_lines_not_approved_or_empty_preserve')
        bad['rows'][B][0]['values']['mapping_version']=3;inspect(bad,'analysis_basis','invalid_or_unmapped_preserve')
        bad=copy.deepcopy(s);bad['rows']['accounting.balance_line'][0]['status']='draft';inspect(bad,'analysis_basis','snapshot_lines_not_approved_or_empty_preserve')
        bad=copy.deepcopy(s);line=bad['rows']['accounting.balance_line'][0]['values'];line['movement_debit']=str(Decimal(line['movement_debit'])+1);net=Decimal(line['opening_debit'])-Decimal(line['opening_credit'])+Decimal(line['movement_debit'])-Decimal(line['movement_credit']);line['closing_debit']=str(max(net,0));line['closing_credit']=str(max(-net,0));inspect(bad,'analysis_basis','balance_not_balanced_preserve')
        for key,value,reason in [('bank_transaction_id','missing','invalid_or_unmapped_preserve'),('journal_line_id','missing','invalid_or_unmapped_preserve'),('matched_amount_base','0','invalid_or_unmapped_preserve'),('matched_amount_base','0.00001','invalid_or_unmapped_preserve'),('matched_on','2025-12-31','invalid_or_unmapped_preserve'),('method','unknown','invalid_or_unmapped_preserve'),('source_document_id','private-document','document_not_migrated_preserve'),('unexpected','x','invalid_or_unmapped_preserve')]:
            bad=copy.deepcopy(s);bad['rows'][R][0]['values'][key]=value;inspect(bad,'bank_reconciliation',reason)
        bad=copy.deepcopy(s);bad['rows'][R][0]['values']['matched_amount_base']='999999';inspect(bad,'bank_reconciliation','overallocated_preserve')
        bad=copy.deepcopy(s);jid=bad['rows'][R][0]['values']['journal_line_id'];line=next(x for x in bad['rows']['accounting.journal_line'] if x['id']==jid);eid=line['values']['entry_id']
        for entry in bad['rows']['accounting.journal_entry']:
            if entry['id']==eid:entry['status']='draft';entry['values']['posting_state']='draft'
        for child in bad['rows']['accounting.journal_line']:
            if child['values']['entry_id']==eid:child['status']='draft'
        inspect(bad,'bank_reconciliation','controlled_approved_journal_line_missing_preserve')
        bad=copy.deepcopy(s);opposite=next(x for x in bad['rows']['accounting.journal_line'] if x['values']['account_id']=='cash' and Decimal(x['values']['credit'])>0);bad['rows'][R][0]['values']['journal_line_id']=opposite['id'];inspect(bad,'bank_reconciliation','invalid_or_unmapped_preserve')
        bad=copy.deepcopy(s);bad['rows']['treasury.bank_account'][0]['values']['currency_code']='EUR';rejected(ap.inspect,bad,wid,rev)
        bad=copy.deepcopy(s);dupe=copy.deepcopy(bad['rows'][R][0]);dupe['id']='other-allocation';dupe['values']['matched_amount_base']='99999';bad['rows'][R].append(dupe);inspect(bad,'bank_reconciliation','overallocated_preserve',2)
        bad=copy.deepcopy(s);dup=copy.deepcopy(bad['rows'][R][0]);dup['id']='bad-allocation';dup['values']['matched_amount_base']='bad';bad['rows'][R].append(dup);inspect(bad,'bank_reconciliation','linked_allocation_unresolved_preserve')
        bad=copy.deepcopy(s);bad['rows']['treasury.bank_statement'][0]['values']['closing_balance']='9999';inspect(bad,'bank_reconciliation','bank_statement_inconsistent_preserve')
        bad=copy.deepcopy(s);bad['rows'][R][0]['deleted']=True;inspect(bad,'bank_reconciliation','archived_preserve')
        # Valid bridge lines do not count as normalized journal lines.
        def read_target(engine):
            with engine.begin() as conn:
                for name in (B,R,'accounting.journal_line'):
                    conn.execute(text('CREATE TABLE '+name+' (id INTEGER PRIMARY KEY,company_id INTEGER)'))
            with engine.begin() as conn:
                got=ap.verify_recipe(conn,s,wid,rev)
                assert got['target_rows']==dict.fromkeys((B,R,'accounting.journal_entry','accounting.journal_line'),0)
                assert got['verified_projected_journal_lines']==6 and not got['postgresql_executed']
                rejected(ap.verify_recipe,conn,s,wid,rev+1)
                for sql in ('INSERT INTO accounting.analysis_basis(company_id) SELECT id FROM core.company','INSERT INTO treasury.reconciliation(company_id) SELECT id FROM core.company','INSERT INTO accounting.journal_line(company_id) SELECT id FROM core.company',"UPDATE ledger_projection.line SET debit='999' WHERE debit<>'0'", "UPDATE treasury.bank_transaction SET credit='999'"):
                    with conn.begin_nested() as tx:
                        conn.execute(text(sql));rejected(ap.verify_recipe,conn,s,wid,rev);tx.rollback()
                assert ap.verify_recipe(conn,s,wid,rev)==got
        local_transaction_adapter(s,wid,rev,read_target)
        c._engine.dispose();c._engine=None
        print('PASS source-only accounting dependencies; statement/balance selection, incomplete mapping, duplicate period, archived records, dates, amounts, overallocations and unresolved links; exact SQL readback, 5 target corruptions, stale revision, no writes')

if __name__=='__main__':main()
