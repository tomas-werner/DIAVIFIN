"""RC26.2 local query tests, actual SQL query shared with migration.
SQLite integer-valued fixtures do not test PL/pgSQL, RLS or locking.
"""
from pathlib import Path
import sqlite3,sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from tools.audit_schema import Inventory,parts
migration=ROOT/'database/migrations/021_business_relations_RC262.sql'
source=migration.read_text()
query=source.split('-- RC262_QUERY_BEGIN\n')[1].split('-- RC262_QUERY_END')[0]
files=['DIAVIFIN_database.sql','migrations/0002_collaboration_DRAFT.sql','migrations/009_reporting_dashboard.sql','migrations/010_group_review.sql','migrations/016_normalized_integrity_RC12.sql','migrations/017_accounting_relations_RC24.sql','migrations/018_sage_security_RC25.sql','migrations/019_ledger_bridge_RC26.sql','migrations/020_integrity_RC261.sql','migrations/021_business_relations_RC262.sql']
inv=Inventory()
for f in files:inv.feed(ROOT/'database'/f)
r=inv.report();assert not r['errors'],r['errors'];assert r['tables']==145 and r['foreign_keys']==713,(r['tables'],r['foreign_keys'])
assert ('accounting.business_proposal',('company_id','invoice_id'),'operations.invoice',('company_id','id')) in inv.fks
assert ('accounting.business_proposal',('company_id','payment_id'),'treasury.payment',('company_id','id')) in inv.fks
assert ('accounting.business_proposal',('company_id','entry_id'),'accounting.journal_entry',('company_id','id')) in inv.fks
assert parts(source)
# Deferred integrity checks must survive the restricted login's COMMIT.
# No change to the invariant query, locking, or PUBLIC EXECUTE revocation.
assert 'CREATE FUNCTION operations.rc262_check() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$\n' in source
assert 'REVOKE ALL ON FUNCTION operations.rc262_guard(),operations.rc262_check(),operations.rc262_no_truncate(),accounting.rc262_proposal_immutable() FROM PUBLIC;' in source
c=sqlite3.connect(':memory:')
for schema in ('core','operations','treasury','accounting'):c.execute(f"ATTACH ':memory:' AS {schema}")
cols={
'core.company':'id currency_code',
'operations.invoice':'id company_id deleted_at validation_status invoice_kind party_id currency_code direction invoice_date original_invoice_id period_id',
'operations.invoice_line':'id company_id deleted_at validation_status invoice_id gross_amount',
'operations.invoice_due':'id company_id deleted_at validation_status invoice_id amount due_date',
'operations.payment_allocation':'id company_id deleted_at validation_status invoice_id payment_id invoice_due_id allocated_on invoice_amount payment_amount',
'operations.credit_allocation':'id company_id deleted_at validation_status invoice_id credit_note_id allocated_on amount',
 'treasury.payment':'id company_id deleted_at validation_status party_id period_id payment_date cleared_on direction method amount currency_code payment_state bank_account_id cash_account_id bank_transaction_id',
 'treasury.bank_transaction':'id company_id deleted_at validation_status operation_date party_id debit credit statement_id',
 'treasury.bank_statement':'id company_id deleted_at validation_status bank_account_id start_date end_date',
 'treasury.bank_account':'id company_id deleted_at validation_status currency_code account_id',
 'treasury.cash_account':'id company_id deleted_at validation_status currency_code account_id',
 'treasury.reconciliation':'id company_id deleted_at validation_status bank_transaction_id journal_line_id matched_on matched_amount_base',
 'accounting.journal_line':'id company_id deleted_at validation_status entry_id account_id debit credit',
 'accounting.journal_entry':'id company_id deleted_at validation_status posting_state accounting_date period_id',
 'accounting.business_proposal':'id company_id entry_id invoice_id payment_id'}
for t,cl in cols.items():c.execute(f'CREATE TABLE {t} ({cl.replace(" ",",")})')
def put(t,**v):
 if 'company_id' in cols[t].split():v.setdefault('company_id',1)
 if 'validation_status' in cols[t].split():v.setdefault('validation_status','validated')
 c.execute(f'INSERT INTO {t} ({",".join(v)}) VALUES ({",".join("?" for _ in v)})',tuple(v.values()))
def issues(company=1):return {x[0] for x in c.execute(query.replace('p_company',str(company)))}
def check(change,expected):
 c.execute('SAVEPOINT case1');change();out=issues();assert expected in out,(expected,out);c.execute('ROLLBACK TO case1');c.execute('RELEASE case1');assert not issues(),issues()
for id in (1,2):put('core.company',id=id,currency_code='MAD')
for id,kind,total in [(1,'invoice',1000000),(2,'credit_note',200000),(3,'invoice',700000),(4,'invoice',600000)]:
 put('operations.invoice',id=id,invoice_kind=kind,party_id=10,currency_code='MAD',direction='sale',invoice_date='2026-01-01',period_id=1)
 put('operations.invoice_line',id=id,invoice_id=id,gross_amount=total)
put('treasury.cash_account',id=1,currency_code='MAD',account_id=1)
put('treasury.bank_account',id=1,currency_code='MAD',account_id=5)
put('treasury.bank_statement',id=1,bank_account_id=1,start_date='2026-01-01',end_date='2026-12-31')
put('treasury.bank_transaction',id=1,operation_date='2026-01-02',party_id=10,debit=0,credit=1000000,statement_id=1)
put('treasury.bank_transaction',id=2,operation_date='2026-01-02',party_id=10,debit=0,credit=1000000,statement_id=1)
for id,amount,bank in [(1,900000,False),(2,700000,True)]:
 put('treasury.payment',id=id,party_id=10,period_id=1,payment_date='2026-01-01',cleared_on='2026-01-02',direction='incoming',method='transfer' if bank else 'cash',amount=amount,currency_code='MAD',payment_state='cleared',bank_account_id=1 if bank else None,cash_account_id=None if bank else 1,bank_transaction_id=1 if bank else None)
def alloc(id,i,p,amount,**kw):put('operations.payment_allocation',id=id,invoice_id=i,payment_id=p,allocated_on='2026-01-03',invoice_amount=amount,payment_amount=amount,**kw)
def credit(id,i,amount,**kw):put('operations.credit_allocation',id=id,invoice_id=i,credit_note_id=2,allocated_on='2026-01-03',amount=amount,**kw)
alloc(1,1,1,600000);credit(1,1,150000)
put('operations.invoice_due',id=1,invoice_id=3,amount=300000,due_date='2026-03-01');put('operations.invoice_due',id=2,invoice_id=3,amount=400000,due_date='2026-04-01')
alloc(2,3,2,200000,invoice_due_id=1,validation_status='draft')
put('accounting.journal_entry',id=1,posting_state='posted',accounting_date='2026-01-02',period_id=1)
put('accounting.journal_entry',id=2,posting_state='draft',accounting_date='2026-01-02',period_id=1,validation_status='draft')
put('accounting.journal_line',id=1,entry_id=1,account_id=5,debit=800000,credit=0)
put('accounting.journal_line',id=2,entry_id=1,account_id=5,debit=1000000,credit=0)
def rec(id,b,l,amt,**kw):put('treasury.reconciliation',id=id,bank_transaction_id=b,journal_line_id=l,matched_on='2026-01-03',matched_amount_base=amt,**kw)
rec(1,1,1,600000)
put('accounting.business_proposal',id=1,entry_id=2,invoice_id=4)
assert not issues(),issues();assert not issues(2)
check(lambda:alloc(3,1,2,300000),'INVOICE_CAPACITY')
check(lambda:alloc(3,4,1,400000,validation_status='draft'),'PAYMENT_CAPACITY')
check(lambda:alloc(3,3,2,150000,invoice_due_id=1),'DUE_CAPACITY')
check(lambda:credit(2,4,60000),'CREDIT_CAPACITY')
check(lambda:alloc(3,3,2,10000),'PAYMENT_CONTEXT')
check(lambda:credit(2,3,10000),'CREDIT_CONTEXT')
check(lambda:c.execute("UPDATE treasury.payment SET payment_state='rejected' WHERE id=1"),'PAYMENT_CONTEXT')
check(lambda:c.execute('UPDATE operations.invoice_line SET gross_amount=700000 WHERE id=1'),'INVOICE_CAPACITY')
check(lambda:c.execute('UPDATE operations.invoice_due SET amount=100000 WHERE id=1'),'DUE_CAPACITY')
check(lambda:c.execute("UPDATE treasury.payment SET party_id=99 WHERE id=1"),'PAYMENT_CONTEXT')
check(lambda:c.execute("UPDATE operations.invoice_line SET validation_status='draft' WHERE id=1"),'PAYMENT_CONTEXT')
check(lambda:c.execute("UPDATE treasury.bank_account SET currency_code='EUR' WHERE id=1"),'PAYMENT_BANK_CONTEXT')
check(lambda:c.execute('UPDATE treasury.bank_transaction SET credit=600000 WHERE id=1'),'PAYMENT_BANK_CAPACITY')
check(lambda:rec(2,1,2,500000,validation_status='draft'),'RECONCILIATION_BANK_CAPACITY')
check(lambda:rec(2,2,1,300000),'RECONCILIATION_LEDGER_CAPACITY')
check(lambda:c.execute('UPDATE accounting.journal_line SET account_id=6 WHERE id=1'),'RECONCILIATION_CONTEXT')
check(lambda:c.execute("UPDATE core.company SET currency_code='EUR' WHERE id=1"),'RECONCILIATION_CONTEXT')
check(lambda:c.execute("UPDATE accounting.journal_entry SET posting_state='posted' WHERE id=2"),'PROPOSAL_CONTEXT')
check(lambda:c.execute("UPDATE operations.invoice SET deleted_at='2026-01-05' WHERE id=4"),'PROPOSAL_CONTEXT')
# A void reservation frees the capacity, and cross-society records stay isolated.
c.execute("UPDATE operations.payment_allocation SET validation_status='void' WHERE id=1");alloc(3,4,1,600000);assert not issues(),issues()
put('operations.payment_allocation',id=99,company_id=2,invoice_id=1,payment_id=1,allocated_on='2026-01-03',invoice_amount=1,payment_amount=1)
assert not issues();assert 'PAYMENT_CONTEXT' in issues(2)
print('PASS RC26.2: shared SQL query, 19 negative scenarios, released reservations, company isolation; static inventory 145 tables/713 FKs; no PostgreSQL runtime')
