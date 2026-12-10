"""PostgreSQL 15+ real migration 021 acceptance. Disposable DB ONLY.
Leaves synthetic fixtures for inspection, not production.
"""
import os,re,secrets,time
from concurrent.futures import ThreadPoolExecutor
if os.getenv('DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST')!='1' or not re.fullmatch(r'diavifin_test_[A-Za-z0-9_]+',os.getenv('PGDATABASE','')):
 raise SystemExit('Explicit disposable database required; tests not executed')
import psycopg
from psycopg.errors import RaiseException,SerializationFailure,UniqueViolation,ForeignKeyViolation,CheckViolation
kw=dict(dbname=os.environ['PGDATABASE'],host=os.environ['PGHOST'],port=os.environ['PGPORT'],user=os.environ['PGUSER'],password=os.environ['PGPASSWORD'],connect_timeout=5)
def connect():return psycopg.connect(**kw,autocommit=True)
def scalar(c,s,p=()):return c.execute(s,p).fetchone()[0]
TAG='rc262_'+secrets.token_hex(6)
with connect() as c:
 assert scalar(c,'SELECT current_database()')==kw['dbname']
 assert scalar(c,"SELECT to_regclass('accounting.business_proposal') IS NOT NULL")
 # Runtime catalogue: trigger-only checker executes as its owner, never PUBLIC.
 assert scalar(c,"SELECT prosecdef AND proconfig=ARRAY['search_path=pg_catalog']::text[] AND NOT EXISTS (SELECT 1 FROM aclexplode(coalesce(proacl,acldefault('f',proowner))) a WHERE a.grantee=0 AND a.privilege_type='EXECUTE') FROM pg_proc WHERE oid='operations.rc262_check()'::regprocedure")
 assert scalar(c,"SELECT count(*) FROM pg_trigger WHERE tgfoid='operations.rc262_check()'::regprocedure AND tgdeferrable AND tginitdeferred AND NOT tgisinternal")==15
 with c.transaction():
  org=scalar(c,'INSERT INTO core.organization(code,name) VALUES(%s,%s) RETURNING id',(TAG,'Synthetic RC26.2'))
  co=scalar(c,"INSERT INTO core.company(organization_id,code,legal_name) VALUES(%s,'A','Synthetic A') RETURNING id",(org,))
  other=scalar(c,"INSERT INTO core.company(organization_id,code,legal_name) VALUES(%s,'B','Synthetic B') RETURNING id",(org,))
  fy=scalar(c,"INSERT INTO core.fiscal_year(company_id,label,start_date,end_date) VALUES(%s,'2026','2026-01-01','2026-12-31') RETURNING id",(co,))
  per=scalar(c,"INSERT INTO core.period(company_id,fiscal_year_id,label,period_type,start_date,end_date) VALUES(%s,%s,'2026','year','2026-01-01','2026-12-31') RETURNING id",(co,fy))
  party=scalar(c,"INSERT INTO operations.party(company_id,code,legal_name,is_customer) VALUES(%s,'C','Buyer',true) RETURNING id",(co,))
  ac=scalar(c,"INSERT INTO accounting.account(company_id,code,name,account_class,nature) VALUES(%s,'5141','Bank','5','asset') RETURNING id",(co,))
  ac2=scalar(c,"INSERT INTO accounting.account(company_id,code,name,account_class,nature) VALUES(%s,'3421','Customer','3','asset') RETURNING id",(co,))
  j=scalar(c,"INSERT INTO accounting.journal(company_id,code,name,journal_type) VALUES(%s,'BQ','Bank','bank') RETURNING id",(co,))
  cash=scalar(c,"INSERT INTO treasury.cash_account(company_id,code,label,currency_code) VALUES(%s,'CS','Cash','MAD') RETURNING id",(co,))
  bank=scalar(c,"INSERT INTO treasury.bank_account(company_id,code,bank_name,account_label,currency_code,account_id) VALUES(%s,'B','Bank','Bank','MAD',%s) RETURNING id",(co,ac))
  st=scalar(c,"INSERT INTO treasury.bank_statement(company_id,bank_account_id,period_id,start_date,end_date,opening_balance,closing_balance,validation_status) VALUES(%s,%s,%s,'2026-01-01','2026-01-31',0,200,'validated') RETURNING id",(co,bank,per))
  def transaction(n):return scalar(c,"INSERT INTO treasury.bank_transaction(company_id,statement_id,line_number,operation_date,original_label,credit,validation_status) VALUES(%s,%s,%s,'2026-01-02','Synthetic',100,'validated') RETURNING id",(co,st,n))
  bt,bt2=transaction(1),transaction(2)
  def invoice(number,amount,kind='invoice'):
   i=scalar(c,"INSERT INTO operations.invoice(company_id,party_id,period_id,direction,invoice_kind,invoice_number,invoice_date,currency_code,validation_status) VALUES(%s,%s,%s,'sale',%s,%s,'2026-01-01','MAD','validated') RETURNING id",(co,party,per,kind,number))
   c.execute("INSERT INTO operations.invoice_line(company_id,invoice_id,line_number,label,quantity,unit_price,validation_status) VALUES(%s,%s,1,'Synthetic',1,%s,'validated')",(co,i,amount));return i
  i1,i2,i3,i4,cn=[invoice(k,v,kind) for k,v,kind in [('F1',100,'invoice'),('F2',100,'invoice'),('F3',100,'invoice'),('F4',100,'invoice'),('AV',30,'credit_note')]]
  def pay(amount):return scalar(c,"INSERT INTO treasury.payment(company_id,party_id,period_id,cash_account_id,payment_date,cleared_on,direction,method,amount,currency_code,payment_state,validation_status) VALUES(%s,%s,%s,%s,'2026-01-01','2026-01-02','incoming','cash',%s,'MAD','cleared','validated') RETURNING id",(co,party,per,cash,amount))
  p1,p2,p3,p4=pay(100),pay(100),pay(100),pay(100)
  def entry(n,posted=False):
   e=scalar(c,"INSERT INTO accounting.journal_entry(company_id,journal_id,period_id,entry_number,accounting_date,label,validation_status) VALUES(%s,%s,%s,%s,'2026-01-02','Synthetic','validated') RETURNING id",(co,j,per,n))
   l=scalar(c,"INSERT INTO accounting.journal_line(company_id,entry_id,line_number,account_id,label,debit,validation_status) VALUES(%s,%s,1,%s,'D',100,'validated') RETURNING id",(co,e,ac))
   c.execute("INSERT INTO accounting.journal_line(company_id,entry_id,line_number,account_id,label,credit,validation_status) VALUES(%s,%s,2,%s,'C',100,'validated')",(co,e,ac2))
   if posted:c.execute("UPDATE accounting.journal_entry SET posting_state='posted' WHERE id=%s",(e,))
   return e,l
  e1,l1=entry('E1',True);e2,l2=entry('E2',True);e3,l3=entry('E3');e4,l4=entry('E4')
  ins="INSERT INTO operations.payment_allocation(company_id,invoice_id,payment_id,allocated_on,invoice_amount,payment_amount) VALUES(%s,%s,%s,'2026-01-03',%s,%s)"
  cin="INSERT INTO operations.credit_allocation(company_id,invoice_id,credit_note_id,allocated_on,amount) VALUES(%s,%s,%s,'2026-01-03',%s)"
  rin="INSERT INTO treasury.reconciliation(company_id,bank_transaction_id,journal_line_id,matched_on,matched_amount_base) VALUES(%s,%s,%s,'2026-01-03',%s)"
  pin="INSERT INTO accounting.business_proposal(company_id,entry_id,invoice_id) VALUES(%s,%s,%s)"
  c.execute(ins,(co,i1,p1,60,60));c.execute(cin,(co,i1,cn,20));c.execute(rin,(co,bt,l1,60));c.execute(pin,(co,e3,i4))
  c.execute('SET CONSTRAINTS ALL IMMEDIATE')
 def reject(q,args,expected=RaiseException):
  try:
   with c.transaction():
    c.execute(q,args);c.execute('SET CONSTRAINTS ALL IMMEDIATE')
  except expected:return
  raise AssertionError('Invalid mutation accepted: '+q.split(' ')[0])
 reject(ins,(co,i1,p2,30,30))
 reject(ins,(co,i2,p1,50,50))
 reject(cin,(co,i2,cn,15))
 reject("UPDATE operations.invoice_line SET unit_price=70 WHERE invoice_id=%s",(i1,))
 reject("UPDATE treasury.payment SET payment_state='rejected' WHERE id=%s",(p1,))
 reject(rin,(co,bt,l2,50))
 reject(rin,(co,bt2,l1,50))
 reject(pin,(co,e4,i4),UniqueViolation)
 reject(pin,(other,e4,i4),ForeignKeyViolation)
 reject("UPDATE accounting.journal_entry SET posting_state='posted' WHERE id=%s",(e3,))
 reject("DELETE FROM accounting.business_proposal WHERE entry_id=%s",(e3,))
 # Force constraint check early, then mutate a parent: it must check again.
 try:
  with c.transaction():
   c.execute('SET CONSTRAINTS ALL IMMEDIATE');c.execute('UPDATE treasury.payment SET amount=10 WHERE id=%s',(p1,))
 except RaiseException:pass
 else:raise AssertionError('Early constraint bypass')
 assert scalar(c,'SELECT count(*) FROM operations.rc262_violations(%s)',(co,))==0
 # Concurrent reservations on independent invoices compete for a single payment.
 def race(payment,isolation):
  with connect() as a,connect() as b,ThreadPoolExecutor(max_workers=1) as pool:
   a.execute('BEGIN');b.execute('BEGIN ISOLATION LEVEL '+isolation)
   b.execute("SET LOCAL statement_timeout='10s'");b.execute('SELECT count(*) FROM treasury.payment').fetchone()
   a.execute(ins,(co,i2,payment,60,60));pid=b.info.backend_pid
   def attempt():
    try:b.execute(ins,(co,i3,payment,60,60));b.execute('COMMIT');return False
    except (RaiseException,SerializationFailure):b.execute('ROLLBACK');return True
   f=pool.submit(attempt)
   try:
    for _ in range(120):
     if scalar(c,'SELECT wait_event_type FROM pg_stat_activity WHERE pid=%s',(pid,))=='Lock':break
     if f.done():raise AssertionError('No serialization observed')
     time.sleep(.025)
    else:raise AssertionError('Lock observation timeout')
    a.execute('COMMIT');assert f.result(timeout=12),'Concurrent over-allocation accepted'
   finally:
    if a.info.transaction_status!=psycopg.pq.TransactionStatus.IDLE:a.execute('ROLLBACK')
  assert scalar(c,'SELECT sum(payment_amount) FROM operations.payment_allocation WHERE payment_id=%s',(payment,))==60
  # Void the first reservation before the next test.
  c.execute("UPDATE operations.payment_allocation SET validation_status='void' WHERE payment_id=%s",(payment,))
 race(p3,'READ COMMITTED');race(p4,'REPEATABLE READ')
 assert scalar(c,'SELECT count(*) FROM operations.rc262_violations(%s)',(co,))==0
 print('PASS PostgreSQL RC26.2: parent changes, caps, proposal origin constraints, early checks, concurrent reservations under RC/RR')
