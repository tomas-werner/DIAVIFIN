"""RC05.2 synthetic end-to-end current-scope trade proof and imported readbacks."""
import sys,json,tempfile
from collections import defaultdict
from copy import deepcopy
from decimal import Decimal
from pathlib import Path
from sqlalchemy import create_engine
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT),str(ROOT/'tests')]
from backend import normalized_trade_chain as t,normalized_advance_continuity as n,normalized_commercial_allocations as a,normalized_commercial_drafts as d,normalized_commercial_workflow as w,normalized_commercial_proposals as p,normalized_advance_workflow as m,normalized_matching as matching
from test_normalized_advance_workflow_rc028 import setup
from test_normalized_commercial_allocations_rc026 import request
from test_normalized_commercial_proposals_rc023 import req


def money(x):return format(Decimal(x).quantize(Decimal('.01')),'f')


def aging_fixture(sources,settled_supplier=True):
    # Independently supplied synthetic readback; no SQL match actually executed.
    rows=[];summary=defaultdict(lambda:[Decimal(0),Decimal(0)]);nets=defaultdict(Decimal)
    for s in sources:
        for l in s['normal_auxiliary_lines']:
            if l['posting_state']!='posted':continue
            v=abs(Decimal(l['debit'])-Decimal(l['credit']));side=0 if Decimal(l['debit']) else 1
            m=v if s['direction']=='purchase' and settled_supplier else Decimal(0)
            x=dict(line_id=l['line_id'],entry_id=l['entry_id'],account_id=l['account_id'],account_code=l['account_code'],
                   party_type='supplier' if s['direction']=='purchase' else 'customer',party_id=s['party_id'],auxiliary_code=s['auxiliary_code'],
                   accounting_date=l['accounting_date'],due_date=None,debit=l['debit'],credit=l['credit'],allocated=money(m),residual=money(v-m),eligibility='eligible')
            x['bucket']=matching.bucket_for(x,'2026-03-31',int((v-m)*100));rows.append(x)
            summary[tuple(x[k] for k in matching.GROUP)][side]+=v-m;nets[l['account_id']]+=(v-m)*(1 if side==0 else -1)
    return dict(recipe_only=True,company_id=1,fiscal_year_id=1,as_of='2026-03-31',fiscal_year_start='2026-01-01',currency='MAD',
                coverage_complete=all(x['bucket']!='unknown_due' for x in rows),lines=rows,
                summary=[dict(zip(matching.GROUP,k),residual_debit=money(v[0]),residual_credit=money(v[1])) for k,v in summary.items()],
                book_balance=[dict(account_id=k,closing_debit=money(max(v,0)),closing_credit=money(max(-v,0))) for k,v in nets.items()])


def bank_fixture(s,allocated='100.00'):
    pay=s['treasury_lines'][0];line=next(l for e in s['verified_entries'] for l in e['lines'] if l['line_id']==pay['line_id'])
    rest=money(Decimal('120.00')-Decimal(allocated));common=dict(date=pay['date'],signed_amount='-120.00',allocated=allocated,residual=rest)
    return dict(recipe_only=True,company_id=1,bank_account_id=1,account_id=9,fiscal_year_id=1,as_of='2026-03-31',fiscal_year_start='2026-01-01',currency='MAD',statement_count=1,
                bank_opening='0.00',bank_closing='-120.00',book_closing='-120.00',difference='0.00',bank_unmatched_net=money(-Decimal(rest)),book_unmatched_net=money(-Decimal(rest)),
                bank_lines=[dict(**common,id=100,statement_id=1,value_date=pay['date'],label='Synthetic bank cheque',bank_reference='RP-2',cheque_number='000123')],
                book_lines=[dict(**common,id=pay['line_id'],entry_id=pay['entry_id'],entry_number=line['entry_number'],label=line['label'],eligibility='eligible')],
                allocations=[dict(request_id='v5bank_rc052_fixture',reconciliation_id=1,bank_transaction_id=100,journal_line_id=pay['line_id'],amount=allocated)] if Decimal(allocated) else [])


def main():
    checks=[];e=create_engine('sqlite://');example={}
    def ck(label,condition):
        assert condition,label;checks.append(label)
    with e.begin() as c:
        c.exec_driver_sql('PRAGMA foreign_keys=ON');setup(c,multiple=True)
        tables=(d.ENTRY,d.LINE,d.LINK,w.EVENT,a.REQ,*a.TABLES.values(),m.BATCH,m.ITEM,m.EVENT)
        def snap():return tuple(tuple(tuple(z) for z in c.exec_driver_sql('SELECT * FROM '+q+' ORDER BY id')) for q in tables)
        def src(pid=1,dr='sale',login='alice',co=1):return t.prepare(c,co,login,pid,dr)
        def review(s,**kw):return t.report(c,s['company_id'],'alice',s['party_id'],s['direction'],expected_source_sha256=s['sha256'],**kw)
        def read(s,**kw):
            before=snap();r=review(s,**kw);assert snap()==before;return r
        def fail(label,fn,sql=None):
            before=snap()
            with c.begin_nested() as sp:
                if sql:c.exec_driver_sql(sql)
                pre=snap()
                try:fn()
                except ValueError:assert snap()==pre
                else:raise AssertionError('Unexpected success: '+label)
                sp.rollback()
            ck(label,snap()==before)
        def batch(s):
            b=n.create_batch(c,1,'alice',s['party_id'],s['direction'],5,s['reconciliation']['sha256'])
            n.transition(c,1,'alice',b['batch_id'],1,b['report_sha256'],'submit','Synthetic review')
            return n.transition(c,1,'reviewer',b['batch_id'],2,b['report_sha256'],'approve','Synthetic review')
        cust,sup=src(),src(2,'purchase')
        ck('current source hash deterministic',cust==src() and sup==src(2,'purchase'))
        ck('reviewer sees same evidence',cust==src(login='reviewer'))
        ck('customer and supplier ledger net',cust['reconciliation']['ledger_net']=='174.00' and sup['reconciliation']['ledger_net']=='-24.00')
        ck('customer source documents and verified journal',len(cust['sources'])==len(cust['verified_entries'])==5)
        ck('payment cash not bank',all(x['kind']=='cash' for x in cust['treasury_lines']) and len(cust['treasury_lines'])==2)
        ck('bank cheque leading zero retained',sup['treasury_lines'][0]['cheque_number']=='000123' and sup['treasury_lines'][0]['signed_amount']=='-120.00')
        ck('pending commercial allocation source proof',len(cust['allocations'])==4 and len(sup['allocations'])==1)
        base=read(cust);ck('missing evidence null not zero',base['aging_review'] is None and base['bank_review'] is None)
        ck('report hash',base['sha256']==p.digest({k:v for k,v in base.items() if k!='sha256'}))
        for login in ('unknown','inactive','other'):fail('denied '+login,lambda login=login:src(login=login))
        fail('other company',lambda:src(co=2));fail('wrong direction',lambda:src(2,'sale'))
        fail('stale hash',lambda:t.report(c,1,'alice',1,'sale',expected_source_sha256='0'*64))
        fail('date alone',lambda:review(cust,as_of='2026-03-31'))
        fail('account alone',lambda:review(cust,bank_account_id=1))
        fail('source revision changed',lambda:review(cust),"UPDATE operations.invoice_line SET row_version=2 WHERE id=1")
        fail('source tamper not matched',lambda:review(cust),"UPDATE accounting.journal_line SET label='tampered' WHERE id=1")
        rc=batch(cust);rs=batch(sup);ck('advance approvals',rc['state']==rs['state']=='validated')
        fail('pre-approval source stale',lambda:review(cust));fail('duplicate decision blocked',lambda:n.transition(c,1,'reviewer',rc['batch_id'],2,rc['report_sha256'],'approve','Again'))
        cust2,sup2=src(),src(2,'purchase')
        ck('customer reclassifies 110',cust2['reconciliation']['ledger_normal']=='184.00' and cust2['reconciliation']['ledger_advance']=='-10.00' and len(cust2['reconciliation']['verified_reclassifications'])==2)
        ck('supplier reclassifies 96',sup2['reconciliation']['ledger_normal']=='0.00' and sup2['reconciliation']['ledger_advance']=='-24.00')
        ck('commercial net unchanged',cust2['commercial']==cust['commercial'] and sup2['commercial']==sup['commercial'])
        ck('source rows no duplicate entry',len({x['entry_id'] for x in cust2['verified_entries']})==7)
        ar=aging_fixture([cust2,sup2]);br=bank_fixture(sup2);scope=dict(fiscal_year_id=1,as_of='2026-03-31')
        customer=read(cust2,**scope,aging_readback=ar)
        supplier=read(sup2,**scope,aging_readback=ar,bank_account_id=1,bank_readback=br)
        ck('aging normal not total advance',customer['aging_review']['signed_normal_balance']=='184.00' and customer['source']['reconciliation']['ledger_net']=='174.00')
        ck('missing due date not certified',not customer['aging_review']['coverage_complete_for_selected_lines'] and not customer['aging_review']['due_dates_certified'])
        ck('aging selected lines only',all(x['party_id']==1 for x in customer['aging_review']['lines']))
        ck('supplier settled example',supplier['aging_review']['residual_debit']==supplier['aging_review']['residual_credit']=='0.00')
        ck('bank zero gap does not imply fully matched',supplier['bank_review']['account_difference']=='0.00' and supplier['bank_review']['payments'][0]['residual']=='20.00')
        ck('both sides residual',supplier['bank_review']['account_bank_unmatched_net']==supplier['bank_review']['account_book_unmatched_net']=='-20.00')
        ck('no false certification',all(not supplier[k] for k in ('matching_certified','bank_evidence_certified','posting_authorized','production_authorized','postgresql_runtime_verified')))
        full=read(sup2,**scope,bank_account_id=1,bank_readback=bank_fixture(sup2,'120.00'))
        ck('full imported allocation distinct',full['bank_review']['payments'][0]['state']=='readback_fully_allocated')
        net_zero=read(sup2,**scope,aging_readback=aging_fixture([cust2,sup2],False))
        ck('zero net unlettered',net_zero['aging_review']['signed_normal_balance']=='0.00' and net_zero['aging_review']['residual_debit']==net_zero['aging_review']['residual_credit']=='96.00')
        for key,value in [('company_id',2),('fiscal_year_id',2),('account_id',8),('bank_account_id',2),('fiscal_year_start','2026-01-02'),('book_closing','-119.00'),('difference','1.00')]:
            b=deepcopy(br);b[key]=value;fail('bank mismatch '+key,lambda b=b:review(sup2,**scope,bank_account_id=1,bank_readback=b))
        b=deepcopy(br);b['bank_lines'][0]['cheque_number']='000124';fail('wrong cheque',lambda:review(sup2,**scope,bank_account_id=1,bank_readback=b))
        b=deepcopy(br);b['book_lines'][0]['entry_number']='wrong';fail('wrong entry number',lambda:review(sup2,**scope,bank_account_id=1,bank_readback=b))
        b=deepcopy(br);b['book_lines'][0]['id']=999;b['allocations'][0]['journal_line_id']=999;fail('wrong bank ledger line',lambda:review(sup2,**scope,bank_account_id=1,bank_readback=b))
        b=deepcopy(br);b['bank_lines'][0]['allocated']='101.00';fail('incorrect bank arithmetic',lambda:review(sup2,**scope,bank_account_id=1,bank_readback=b))
        fail('cash-only party cannot use bank',lambda:review(cust2,**scope,bank_account_id=1,bank_readback=br))
        fail('bank report no date',lambda:review(sup2,bank_account_id=1,bank_readback=br))
        fail('cutoff precedes current sources',lambda:review(sup2,fiscal_year_id=1,as_of='2026-03-10',bank_account_id=1,bank_readback=br))
        bad=deepcopy(ar);next(x for x in bad['lines'] if x['party_id']==2)['entry_id']=999;fail('wrong matching entry',lambda:review(sup2,**scope,aging_readback=bad))
        bad=deepcopy(ar);next(x for x in bad['lines'] if x['party_id']==2)['line_id']=999;fail('wrong matching line',lambda:review(sup2,**scope,aging_readback=bad))
        bad=deepcopy(ar);bad['coverage_complete']=True;fail('false coverage',lambda:review(cust2,**scope,aging_readback=bad))
        bad=deepcopy(ar);bad['book_balance'][0]['closing_debit']='1.00';fail('aging ledger mismatch',lambda:review(cust2,**scope,aging_readback=bad))
        # Deliberately change a source while keeping arithmetic identical: review fails closed.
        with c.begin_nested() as sp:
            c.exec_driver_sql("UPDATE accounting.journal_line SET label='tampered' WHERE id=1")
            bad=src();ck('tampered source diagnosed',bad['reconciliation']['state']=='review_required' and not bad['reconciliation']['proposals'])
            fail('external readback blocked by provenance',lambda:review(bad,**scope,aging_readback=ar));sp.rollback()
        # Subsequent allocation of the remaining advance, followed by approval.
        r=a.create_allocation(c,1,'alice','RC052_NEXT_KEY_0001',request(inv=4,amount='10',due=2));a.decide_allocation(c,1,'reviewer',r['request_key'],r['request_sha256'],'approve','Synthetic review')
        cust3=src();ck('new allocation invalidates dossier',cust3['sha256']!=cust2['sha256'] and len(cust3['reconciliation']['proposals'])==1)
        fail('old report invalid after allocation',lambda:review(cust2));batch(cust3);cust4=src()
        ck('continuity after second batch',cust4['reconciliation']['ledger_normal']=='174.00' and cust4['reconciliation']['ledger_advance']=='0.00' and len(cust4['reconciliation']['verified_reclassifications'])==3)
        # Reversal of an already-approved trade is not implemented here. Tamper
        # or unlinked correction must never make the dossier green by net alone.
        ck('no hidden ledger mutation',read(cust4)['source']==cust4)
        example=dict(customer_before=base,customer_after=customer,supplier_after=supplier,supplier_zero_net_unmatched=net_zero,supplier_full_bank_readback=full,customer_final=read(cust4),scope='synthetic readbacks, no physical matching or bank SQL operation')
    e.dispose()
    with tempfile.TemporaryDirectory() as tmp:
        with create_engine('sqlite:///'+str(Path(tmp)/'outside.db')).begin() as c:
            try:t.prepare(c,1,'alice',1,'sale')
            except ValueError:ck('persistent database denied',True)
            else:raise AssertionError('Persistent DB accepted')
    result=dict(status='PASS',checks=len(checks),check_labels=checks,postgresql_runtime_verified=False,production_authorized=False,example=example)
    print(json.dumps(result,ensure_ascii=False))

if __name__=='__main__':main()
