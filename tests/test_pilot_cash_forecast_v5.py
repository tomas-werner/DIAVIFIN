"""Synthetic exact cash arithmetic, native flow and documentary link tests."""
import copy
import unittest
from datetime import date
from decimal import Decimal as D
from fastapi import HTTPException
from backend import pilot_cash_forecast as m, collaboration as c

def row(id,values,year='fy',status='approved',company='co'):
    return dict(id=id,company=company,year=year,status=status,values=values)

def fixture():
    state=c.empty_state()
    ps=[row(id,dict(fiscal_year_id='fy',label=id,period_type='month',start_date=start,end_date=end)) for id,start,end in (
        ('mar','2026-03-01','2026-03-31'),('apr','2026-04-01','2026-04-30'),('may','2026-05-01','2026-05-31'))]
    def flow(id,pid,dt,dr,amt,kind='operating',**kw):
        return row(id,dict(scenario_id='s',period_id=pid,expected_date=dt,direction=dr,
                          label=id,flow_class=kind,amount=amt,currency_code='MAD',fx_rate_to_base='1',**kw),status='draft')
    state['rows']={
        'core.company':[row('co',dict(currency_code='MAD'),year='',company='')],
        'core.fiscal_year':[row('fy',dict(start_date='2026-01-01',end_date='2026-12-31'),year='')],
        'core.period':ps,
        'planning.scenario':[row('s',dict(code='S',label='Synthetic',revision=1,start_date='2026-03-01',end_date='2026-05-31'),status='draft')],
        'operations.party':[row('cust',dict(code='0000000001',legal_name='Synthetic client',is_customer=True),year='')],
        'operations.invoice':[row('inv',dict(party_id='cust',period_id='mar',direction='sale',invoice_kind='invoice',invoice_number='F1',invoice_date='2026-03-01',currency_code='MAD'))],
        'operations.invoice_line':[row('line',dict(invoice_id='inv',line_number=1,label='Synthetic',quantity='1',unit_price='1000',discount_rate='0',tax_rate='0.2'))],
        'operations.invoice_due':[row('due',dict(invoice_id='inv',sequence_no=1,due_date='2026-04-15',amount='1200'))],
        'planning.cash_flow_plan':[
          flow('past','mar','2026-03-15','incoming','10000'),
          flow('recv','apr','2026-04-15','incoming','1000.0001',invoice_due_id='due',party_id='cust'),
          flow('pay','apr','2026-04-20','outgoing','1300'),
          flow('transfer','apr','2026-04-25','incoming','99999','internal_transfer'),
          flow('fin','may','2026-05-15','incoming','500','financing')]}
    q=m.Selection(revision=1,scenario_id='s',cutoff_period_id='mar')
    return state,q

def calc(src,**kw):
    d=dict(revision=1,scenario_id='s',cutoff_period_id='mar',source_digest=src['digest'],
        opening_cash='100',opening_reason='Synthetic reconciled opening',minimum_cash='50',
        coverage=[dict(period_id=k,confirmed=True,reason='Synthetic complete month') for k in ('apr','may')])
    d.update(kw)
    return m.calculate(src,m.Calculation(**d))

class CashTests(unittest.TestCase):
    def test_opening_review_and_explicit_reuse(self):
        state,q=fixture();rows=state['rows']
        rows['accounting.account']=[
            row('bankgl',dict(code='5141000000',name='Bank',account_class='5'),year=''),
            row('cashgl',dict(code='5161000000',name='Cash',account_class='5'),year=''),
            row('capital',dict(code='1111000000',name='Capital',account_class='1'),year='')]
        rows['accounting.journal']=[row('an',dict(code='AN',journal_type='opening'),year=''),
                                    row('bq',dict(code='BQ',journal_type='bank'),year='')]
        rows['core.period'].append(row('yr',dict(fiscal_year_id='fy',period_type='year',start_date='2026-01-01',end_date='2026-12-31')))
        rows['treasury.bank_account']=[row('bank',dict(code='B1',currency_code='MAD',account_id='bankgl'),year='')]
        rows['treasury.cash_account']=[row('cash',dict(code='C1',currency_code='MAD',account_id='cashgl'),year='')]
        rows['accounting.journal_entry']=[];rows['accounting.journal_line']=[]
        def entry(eid,journal,dt,pid,parts):
            e=row(eid,dict(journal_id=journal,accounting_date=dt,period_id=pid,posting_state='posted',
                           label=eid,entry_number=eid,piece_reference=eid))
            e['ledger_version']=1;rows['accounting.journal_entry'].append(e)
            for i,(aid,code,de,cr) in enumerate(parts,1):
                line=row(eid+str(i),dict(entry_id=eid,account_id=aid,line_number=i,label=eid,debit=de,credit=cr))
                line.update(ledger_version=1,ledger_account_code=code)
                rows['accounting.journal_line'].append(line)
        entry('opening','an','2026-01-01','yr',[('bankgl','5141000000','100','0'),
              ('cashgl','5161000000','50','0'),('capital','1111000000','0','150')])
        entry('receipt','bq','2026-03-10','mar',[('bankgl','5141000000','25','0'),('capital','1111000000','0','25')])
        entry('future','bq','2026-04-10','apr',[('bankgl','5141000000','1000','0'),('capital','1111000000','0','1000')])
        rows['treasury.bank_statement']=[row('stmt',dict(bank_account_id='bank',start_date='2026-03-01',end_date='2026-03-31',opening_balance='100',closing_balance='125'))]
        rows['treasury.bank_transaction']=[row('tx',dict(statement_id='stmt',operation_date='2026-03-10',line_number=1,debit='0',credit='25',reported_balance='125'))]
        rows['treasury.reconciliation']=[row('match',dict(bank_transaction_id='tx',journal_line_id='receipt1',matched_on='2026-03-31',matched_amount_base='25'))]
        src=m.source(state,'co',q);r=src['opening_review']
        self.assertEqual(D(r['controlled_book_total']),D('175'))
        self.assertEqual(r['controlled_line_count'],3)
        bank=next(x for x in r['rows'] if x['kind']=='bank')
        self.assertEqual(D(bank['book_minus_statement']),D(0))
        self.assertEqual(D(bank['approved_matched_amount']),D(25))
        self.assertEqual(D(bank['bank_unmatched_absolute']),D(0))
        self.assertTrue(r['book_assumption_available'])
        self.assertFalse(r['bank_reconciliation_certified'] or r['physical_cash_verified'])
        out=calc(src,opening_cash='175',opening_basis='controlled_book',opening_review_digest=r['digest'])
        self.assertEqual(out['opening_basis'],'controlled_book')
        self.assertFalse(out['cash_balance_certified'])
        with self.assertRaises(HTTPException):calc(src,opening_cash='176',opening_basis='controlled_book',opening_review_digest=r['digest'])
        with self.assertRaises(HTTPException):calc(src,opening_cash='175',opening_basis='controlled_book',opening_review_digest='a'*64)
        rows['treasury.reconciliation'][0]['values']['matched_on']='2026-04-01'
        src=m.source(state,'co',q);r=src['opening_review']
        self.assertFalse(r['book_assumption_available'])
        bank=next(x for x in r['rows'] if x['kind']=='bank')
        self.assertEqual(D(bank['bank_unmatched_absolute']),D(25))
        with self.assertRaises(HTTPException):calc(src,opening_cash='175',opening_basis='controlled_book',opening_review_digest=r['digest'])
        rows['treasury.cash_account']=[]
        r=m.source(state,'co',q)['opening_review']
        self.assertIn('unmapped_liquidity_account',next(x for x in r['rows'] if x['kind']=='cash')['issues'])
        self.assertEqual(D(r['controlled_book_total']),D(175))
    def test_native_link_no_double_count(self):
        state,q=fixture();src=m.source(state,'co',q)
        self.assertEqual(len(src['months']),2)
        self.assertEqual(D(src['open_items'][0]['open']),D('1200'))
        self.assertEqual(D(src['open_items'][0]['remaining_not_explicitly_linked']),D('199.9999'))
        aging=src['commercial_aging'];self.assertEqual(src['open_items'][0]['aging_bucket'],'not_due')
        self.assertEqual(D(aging['summary'][0]['open']),D('1200'))
        self.assertEqual(D(aging['summary'][0]['explicit_linked_plan']),D('1000.0001'))
        self.assertEqual(D(aging['summary'][0]['remaining_not_explicitly_linked']),D('199.9999'))
        self.assertFalse(aging['ledger_reconciled'] or aging['cash_flows_generated'] or aging['production_authorized'])
        self.assertEqual(src['skipped']['at_or_before_cutoff'],1)
        self.assertEqual(src['skipped']['internal_transfer'],1)
        r=calc(src)
        self.assertEqual(D(r['months'][0]['closing_cash']),D('-199.9999'))
        self.assertEqual(D(r['metrics']['closing_cash']),D('300.0001'))
        self.assertEqual(D(r['metrics']['total_incoming']),D('1500.0001'))
        self.assertEqual(D(r['metrics']['peak_funding_gap']),D('249.9999'))
        self.assertFalse(r['cash_balance_certified'])
    def test_daily_peak_detects_tension_hidden_by_monthly_end(self):
        state,q=fixture()
        plan=state['rows']['planning.cash_flow_plan']
        pay=next(x for x in plan if x['id']=='pay')['values']
        pay.update(expected_date='2026-04-05',amount='900')
        src=m.source(state,'co',q);r=calc(src)
        self.assertEqual(len(r['days']),61)
        self.assertEqual(D(r['months'][0]['closing_cash']),D('200.0001'))
        self.assertEqual(D(r['metrics']['peak_funding_gap']),D(0))
        self.assertEqual(D(r['metrics']['lowest_daily_cash']),D('-800'))
        self.assertEqual(r['metrics']['lowest_daily_cash_date'],'2026-04-05')
        self.assertEqual(D(r['metrics']['peak_daily_funding_gap']),D('850'))
        self.assertEqual(r['metrics']['first_daily_shortfall_date'],'2026-04-05')
        self.assertEqual(r['metrics']['peak_daily_funding_gap_date'],'2026-04-05')
        self.assertTrue(r['metrics']['daily_trajectory_complete'])
        no_flow=r['days'][0]
        self.assertIsNone(no_flow['planned_incoming_entered'])
        self.assertEqual(D(no_flow['incoming']),D(0))
        self.assertEqual(D(r['days'][29]['closing_cash']),D(r['months'][0]['closing_cash']))
        self.assertEqual(D(r['days'][-1]['closing_cash']),D(r['metrics']['closing_cash']))
        # Same day: no fictitious payment-before-receipt ordering.
        pay['expected_date']='2026-04-15'
        r=calc(m.source(state,'co',q))
        self.assertEqual(D(r['metrics']['lowest_daily_cash']),D('100'))
        self.assertEqual(r['metrics']['lowest_daily_cash_date'],'2026-03-31')
        self.assertEqual(D(r['metrics']['peak_daily_funding_gap']),D(0))
        self.assertIsNone(r['metrics']['first_daily_shortfall_date'])
        # Include cutoff as an explicit liquidity observation.
        src=m.source(state,'co',q);r=calc(src,opening_cash='0')
        self.assertEqual(r['metrics']['first_daily_shortfall_date'],'2026-03-31')
        self.assertEqual(D(r['metrics']['peak_daily_funding_gap']),D(50))
        r=calc(src,minimum_cash=None)
        self.assertIsNotNone(r['metrics']['lowest_daily_cash'])
        self.assertIsNone(r['metrics']['peak_daily_funding_gap'])
    def test_daily_incomplete_month_never_infers_zero(self):
        state,q=fixture();src=m.source(state,'co',q)
        r=calc(src,coverage=[dict(period_id='apr',confirmed=False,reason=''),dict(period_id='may',confirmed=True,reason='Reviewed')])
        self.assertFalse(r['metrics']['daily_trajectory_complete'])
        self.assertIsNone(r['metrics']['lowest_daily_cash'])
        self.assertIsNone(r['metrics']['peak_daily_funding_gap'])
        self.assertIsNone(r['days'][0]['incoming'])
        self.assertIsNone(r['days'][0]['closing_cash'])
        self.assertIsNone(r['days'][-1]['closing_cash'])
        self.assertEqual(D(r['days'][-1]['incoming']),D(0))
    def test_aging_boundaries_and_separate_directions(self):
        day=date(2026,6,30);items=[]
        from datetime import timedelta
        for i,days in enumerate((-1,0,1,30,31,60,61,90,91,None)):
            due=(day-timedelta(days=days)).isoformat() if days is not None else None
            items.append(dict(invoice_id='i'+str(i),due_id=None,direction='incoming' if i%2==0 else 'outgoing',
                due_date=due,open='100.0001',explicit_linked_plan='40.0000',remaining_not_explicitly_linked='60.0001'))
        report=m.commercial_aging(items,day)
        self.assertEqual([x['aging_bucket'] for x in items],
            ['not_due','not_due','1_30','1_30','31_60','31_60','61_90','61_90','over_90','unknown_due'])
        self.assertEqual([D(g['open']) for g in report['summary']],[D('500.0005')]*2)
        self.assertEqual([D(g['overdue']) for g in report['summary']],[D('400.0004'),D('300.0003')])
        self.assertEqual(D(report['summary'][1]['unknown_due']),D('100.0001'))
        for g in report['summary']:
            self.assertEqual(D(g['open']),D(g['explicit_linked_plan'])+D(g['remaining_not_explicitly_linked']))
        with self.assertRaises(HTTPException):m.commercial_aging(items+[dict(items[0])],day)
        bad=copy.deepcopy(items);bad[0]['remaining_not_explicitly_linked']='0'
        with self.assertRaises(HTTPException):m.commercial_aging(bad,day)
        self.assertFalse(m.commercial_aging([],day)['commercial_coverage_certified'])
    def test_commercial_to_primary_book_comparison(self):
        from datetime import date
        from backend import auxiliary_ledger as aux
        state,q=fixture();p=state['rows']['operations.party'][0];p['values']['account_id']='client'
        accounts={'client':row('client',dict(code='3421000000',active=True,auxiliary_type='customer'),year=''),
                  'advance':row('advance',dict(code='4421000000',active=True),year='')}
        parties={'cust':p};records=c.record_map(state)
        balance=[dict(account_id='client',account_code='3421000000',party_id='cust',party_code='0000000001',reason=None,closing_net='1150.0000'),
            dict(account_id='advance',account_code='4421000000',party_id='cust',party_code='0000000001',reason=None,closing_net='-50.0000')]
        r=aux.commercial_comparison(records,'co',date(2026,4,30),balance,accounts,parties)
        x=r['rows'][0]
        self.assertEqual((D(x['commercial_open']),D(x['commercial_overdue']),D(x['difference'])),(D(1200),D(1200),D(-50)))
        self.assertEqual(x['status'],'difference_review')
        self.assertEqual(D(r['other_book_balances'][0]['closing_net']),D(-50))
        self.assertFalse(r['ledger_reconciled'] or r['unallocated_credits_and_payments_netted'] or r['write_authorized'])
        balance[0]['closing_net']='1200.0000'
        self.assertEqual(aux.commercial_comparison(records,'co',date(2026,4,30),balance,accounts,parties)['rows'][0]['status'],'amounts_equal_review')
        no_book=aux.commercial_comparison(records,'co',date(2026,4,30),balance[1:],accounts,parties)['rows'][0]
        self.assertIsNone(no_book['book_balance_normal_sign']);self.assertIsNone(no_book['difference'])
        self.assertEqual(no_book['status'],'no_controlled_book_movement')
        self.assertEqual(aux.commercial_comparison(records,'co',date(2026,4,30),balance,{},parties)['rows'][0]['status'],'primary_account_unresolved')
        with self.assertRaises(HTTPException):aux.commercial_comparison(records,'co',date(2026,4,30),balance+[dict(balance[0])],accounts,parties)
    def test_unknown_coverage_and_zero_only_confirmed(self):
        state,q=fixture();src=m.source(state,'co',q)
        r=calc(src,coverage=[dict(period_id='apr',confirmed=False,reason=''),dict(period_id='may',confirmed=True,reason='Reviewed')])
        self.assertIsNone(r['months'][0]['closing_cash'])
        self.assertIsNone(r['months'][1]['closing_cash'])
        self.assertIsNone(r['metrics']['peak_funding_gap'])
        self.assertEqual(D(r['months'][1]['outgoing']),D(0))
        self.assertIsNone(calc(src,opening_cash=None)['metrics']['closing_cash'])
    def test_overplanned_due_blocks_coverage(self):
        state,q=fixture()
        plan=state['rows']['planning.cash_flow_plan']
        duplicate=copy.deepcopy(plan[1]);duplicate['id']='second';plan.append(duplicate)
        src=m.source(state,'co',q);r=calc(src)
        self.assertEqual(r['months'][0]['blocked_flow_count'],2)
        self.assertFalse(r['months'][0]['coverage_usable'])
        self.assertIsNone(r['metrics']['closing_cash'])
    def test_scope_and_invalid_links(self):
        state,q=fixture();q.scope='approved'
        with self.assertRaises(HTTPException):m.source(state,'co',q)
        q.scope='working'
        state['rows']['planning.cash_flow_plan'][1]['values']['invoice_due_id']='outside'
        src=m.source(state,'co',q)
        self.assertEqual(calc(src)['months'][0]['blocked_flow_count'],1)
        with self.assertRaises(HTTPException):calc(src,source_digest='b'*64)
        with self.assertRaises(HTTPException):calc(src,coverage=[dict(period_id='apr',confirmed=True,reason='Reviewed')])
    def test_debt_net_components_and_payment_capacity(self):
        state,q=fixture();rows=state['rows']
        rows['treasury.financing']=[row('loan',dict(reference='L1',currency_code='MAD'),year='')]
        rows['treasury.debt_schedule']=[row('schedule',dict(financing_id='loan',schedule_version=1,due_date='2026-05-10',principal_due='90',interest_due='10',fees_due='5'))]
        rows['treasury.bank_account']=[row('bank',dict(currency_code='MAD'),year='')]
        rows['treasury.payment']=[row('debt-pay',dict(party_id='cust',period_id='mar',bank_account_id='bank',payment_date='2026-03-10',cleared_on='2026-03-10',direction='outgoing',method='transfer',amount='33',currency_code='MAD',payment_state='cleared'))]
        rows['treasury.debt_payment']=[row('alloc',dict(schedule_id='schedule',payment_id='debt-pay',principal_paid='30',interest_paid='2',fees_paid='1'))]
        rows['planning.cash_flow_plan'].append(row('repay',dict(scenario_id='s',period_id='may',expected_date='2026-05-10',direction='outgoing',flow_class='financing',label='Debt',amount='72',currency_code='MAD',fx_rate_to_base='1',debt_schedule_id='schedule'),status='draft'))
        src=m.source(state,'co',q);due=src['debt_review']['schedules'][0]
        self.assertEqual(D(due['principal_remaining']),D(60))
        self.assertEqual(D(due['interest_remaining']),D(8))
        self.assertEqual(D(due['fees_remaining']),D(4))
        self.assertEqual(D(due['total_remaining']),D(72))
        self.assertTrue(src['debt_review']['payments'][0]['deducted'])
        self.assertEqual(D(due['remaining_not_explicitly_linked']),D(0))
        flow=next(x for x in src['flows'] if x['id']=='repay')
        self.assertEqual(D(flow['debt_net_due']),D(72))
        self.assertTrue(flow['eligible'])
        self.assertFalse(src['debt_review']['debt_balance_certified'])
        rows['planning.cash_flow_plan'][-1]['values']['amount']='73'
        self.assertEqual(next(x for x in m.source(state,'co',q)['flows'] if x['id']=='repay')['issue'],'debt_net_due_overplanned')
        rows['treasury.payment'][0]['values']['cleared_on']='2026-04-01'
        due=m.source(state,'co',q)['debt_review']['schedules'][0]
        self.assertEqual(D(due['total_remaining']),D(105))
        rows['treasury.payment'][0]['values']['cleared_on']='2026-03-10'
        rows['treasury.debt_payment'][0]['values']['principal_paid']='34'
        due=m.source(state,'co',q)['debt_review']['schedules'][0]
        self.assertIsNone(due['total_remaining'])
        self.assertFalse(due['net_documentary_usable'])
        rows['treasury.debt_payment'][0]['values']['principal_paid']='30'
        rows['treasury.debt_schedule'].append(row('other-version',dict(financing_id='loan',schedule_version=2,due_date='2026-05-10',principal_due='90',interest_due='10',fees_due='5')))
        self.assertTrue(all(not x['net_documentary_usable'] for x in m.source(state,'co',q)['debt_review']['schedules']))
    def test_debt_reference_not_balance_certificate(self):
        state,q=fixture()
        state['rows']['treasury.financing']=[row('loan',dict(currency_code='MAD'),year='')]
        state['rows']['treasury.debt_schedule']=[row('schedule',dict(financing_id='loan',schedule_version=1,due_date='2026-05-10',principal_due='90',interest_due='10',fees_due='0'))]
        state['rows']['planning.cash_flow_plan'].append(row('repay',dict(scenario_id='s',period_id='may',expected_date='2026-05-10',direction='outgoing',flow_class='financing',label='Debt',amount='100',currency_code='MAD',fx_rate_to_base='1',debt_schedule_id='schedule'),status='draft'))
        src=m.source(state,'co',q);repay=next(x for x in src['flows'] if x['id']=='repay')
        self.assertTrue(repay['eligible']);self.assertFalse(repay['debt_balance_verified'])
        self.assertEqual(D(calc(src)['metrics']['closing_cash']),D('200.0001'))
        state['rows']['planning.cash_flow_plan'][-1]['values']['amount']='101'
        self.assertEqual(calc(m.source(state,'co',q))['months'][1]['blocked_flow_count'],1)

if __name__=='__main__':unittest.main()
