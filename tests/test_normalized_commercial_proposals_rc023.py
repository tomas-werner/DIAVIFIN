"""Local SQL fixture. No external connection, writes to fixture only."""
import copy,json,sys,tempfile
from pathlib import Path
from sqlalchemy import create_engine,text
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from backend import normalized_commercial_proposals as m

INTS={'id','company_id','row_version','source_document_id','active','fiscal_year_id','closed','is_customer','is_supplier','account_id','party_id','period_id','original_invoice_id','project_id','cost_center_id','invoice_id','line_number','bank_account_id','cash_account_id','bank_transaction_id'}
def fixture(conn):
    for schema in ('core','operations','treasury','accounting'):conn.exec_driver_sql(f"ATTACH DATABASE ':memory:' AS {schema}")
    for table,cols in m.COLS.items():conn.exec_driver_sql(f"CREATE TABLE {table} ({','.join(c+' '+('INTEGER' if c in INTS else 'TEXT') for c in cols.split(','))})")
    conn.exec_driver_sql('CREATE TABLE accounting.journal_entry (id INTEGER,company_id INTEGER,deleted_at TEXT,piece_reference TEXT,source_document_id INTEGER)')
    def ins(table,i,**kw):
        d={'id':i,'company_id':1,'row_version':1,'validation_status':'validated','deleted_at':None,'source_document_id':None,**kw}
        cols=m.COLS[table].split(',');d={c:d.get(c) for c in cols};conn.execute(text(f"INSERT INTO {table} ({','.join(cols)}) VALUES ({','.join(':'+c for c in cols)})"),d)
    ins('core.company',1,active=1,currency_code='MAD',accounting_standard='CGNC');ins('core.company',2,active=1,currency_code='MAD',accounting_standard='CGNC')
    ins('core.fiscal_year',1,start_date='2026-01-01',end_date='2026-12-31',closed=0);ins('core.period',1,fiscal_year_id=1,start_date='2026-03-01',end_date='2026-03-31',closed=0)
    for i,code in enumerate(['3421','4411','7111','7121','6111','4455','3455','5161','5141','4421','3411'],1):ins('accounting.account',i,code=code,active=1)
    ins('accounting.account',99,company_id=2,code='7111',active=1)
    for i,typ in enumerate(['sale','purchase','cash','bank'],1):ins('accounting.journal',i,journal_type=typ)
    ins('operations.party',1,code='C001',is_customer=1,is_supplier=0,account_id=1);ins('operations.party',2,code='F001',is_customer=0,is_supplier=1,account_id=2)
    ins('core.project',1);ins('core.project',2);ins('core.cost_center',1,active=1)
    base=dict(party_id=1,period_id=1,direction='sale',invoice_kind='invoice',invoice_date='2026-03-10',currency_code='MAD',fx_rate_to_base='1',project_id=1,cost_center_id=1)
    ins('operations.invoice',1,**base,invoice_number='FV-1',source_document_id=101)
    ins('operations.invoice',2,**{**base,'party_id':2,'direction':'purchase'},invoice_number='FA-1',source_document_id=102)
    ins('operations.invoice',3,**{**base,'invoice_kind':'credit_note'},invoice_number='AV-1',original_invoice_id=1)
    for i,inv,n,acc,net,tax,gross,proj in [(1,1,1,3,'100.00','20.00','120.00',None),(2,1,2,4,'200.00','40.00','240.00',2),(3,2,1,5,'80.00','16.00','96.00',None),(4,3,1,3,'30.00','6.00','36.00',None)]:
        ins('operations.invoice_line',i,invoice_id=inv,line_number=n,account_id=acc,label='Ligne '+str(i),net_amount=net,tax_amount=tax,gross_amount=gross,project_id=proj)
    ins('treasury.cash_account',1,currency_code='MAD',account_id=8);ins('treasury.bank_account',1,currency_code='MAD',account_id=9,active=1)
    pay=dict(period_id=1,payment_date='2026-03-11',cleared_on='2026-03-12',amount='120.00',currency_code='MAD',fx_rate_to_base='1',payment_state='cleared')
    ins('treasury.payment',1,**pay,party_id=1,direction='incoming',method='cash',cash_account_id=1,payment_reference='RC-1')
    ins('treasury.payment',2,**pay,party_id=2,direction='outgoing',method='cheque',bank_account_id=1,payment_reference='RP-2',cheque_number='000123')
    ins('treasury.payment',3,**{**pay,'payment_state':'pending','cleared_on':None},party_id=1,direction='incoming',method='cash',cash_account_id=1,payment_reference='RC-3')

def req(kind='invoice',source=1,journal=1,party=1,tax=6,purpose='settlement',**kw):return dict(kind=kind,source_id=source,journal_id=journal,party_account_id=party,tax_account_id=tax,payment_purpose=purpose,confirm_no_duplicate=True,**kw)
def main():
    engine=create_engine('sqlite://');passed=0
    with engine.begin() as conn:
        fixture(conn)
        def preview(r=None,co=1):return m.preview(conn,co,r or req())
        a=preview();assert a==preview() and a['total']=='360.00' and a['net']=='300.00' and a['tax']=='60.00' and len(a['lines'])==5
        assert a['lines'][0]['debit']=='360.00' and a['lines'][0]['auxiliary_code']=='C001';assert [r['project_id'] for r in a['lines'][1:]]==[1,2,1,2];assert a['sha256']==m.digest({k:v for k,v in a.items() if k!='sha256'});passed+=1
        p=preview(req(source=2,journal=2,party=2,tax=7));assert p['lines'][0]['credit']=='96.00' and p['lines'][1]['debit']=='80.00';passed+=1
        p=preview(req(source=3));assert p['lines'][0]['credit']=='36.00' and p['lines'][1]['debit']=='30.00';passed+=1
        p=preview(req('payment',1,3,1,None));assert p['lines'][0]['account_code']=='5161' and p['lines'][0]['debit']=='120.00' and p['lines'][1]['credit']=='120.00';passed+=1
        p=preview(req('payment',2,4,2,None));assert p['lines'][0]['credit']=='120.00' and p['lines'][1]['debit']=='120.00' and p['lines'][0]['account_code']=='5141';passed+=1
        p=preview(req('payment',1,3,10,None,'advance'));assert p['lines'][1]['account_code']=='4421';passed+=1
        p=preview(req('payment',2,4,11,None,'advance'));assert p['lines'][1]['account_code']=='3411';passed+=1
        assert not any(a[k] for k in ['production_authorized','posting_authorized','bank_evidence_certified','allocation_certified','postgresql_runtime_verified']);assert conn.execute(text('SELECT count(*) FROM accounting.journal_entry')).scalar_one()==0;passed+=1
        def reject(r=None,co=1,sql=None):
            nonlocal passed
            with conn.begin_nested() as sp:
                if sql:conn.exec_driver_sql(sql)
                try:preview(r,co)
                except ValueError:passed+=1
                else:raise AssertionError(('accepted invalid input',r,co,sql))
                sp.rollback()
        for r in [dict(req(),confirm_no_duplicate=False),req(journal=2),req(party=2),req(tax=None),req(tax=7),req('payment',3,3,1,None),req('payment',1,4,1,None),req('payment',2,4,2,7),req('payment',1,3,2,None),dict(req(),source_id=True),dict(req(),company_id=2)]:reject(r)
        reject(co=2)
        for sql in ["UPDATE operations.invoice SET validation_status='draft' WHERE id=1","UPDATE operations.invoice SET currency_code='EUR' WHERE id=1","UPDATE operations.invoice_line SET account_id=99 WHERE id=1","UPDATE operations.invoice_line SET validation_status='submitted' WHERE id=1","UPDATE operations.invoice_line SET net_amount='100.0001' WHERE id=1","UPDATE operations.invoice_line SET gross_amount='121.00' WHERE id=1","UPDATE operations.invoice_line SET project_id=99 WHERE id=1","UPDATE accounting.account SET active=0 WHERE id=3","UPDATE core.cost_center SET active=0 WHERE id=1","UPDATE core.period SET closed=1","UPDATE core.fiscal_year SET closed=1","UPDATE operations.invoice SET invoice_date='2026-04-01' WHERE id=1","UPDATE operations.invoice_line SET line_number=1 WHERE id=2","INSERT INTO accounting.journal_entry VALUES(1,1,NULL,'FV-1',NULL)","INSERT INTO accounting.journal_entry VALUES(1,1,NULL,'different',101)","UPDATE operations.party SET account_id=NULL WHERE id=1"]:reject(sql=sql)
        reject(req(source=3),sql='UPDATE operations.invoice SET original_invoice_id=NULL WHERE id=3')
        reject(req('payment',2,4,2,None),sql="UPDATE treasury.payment SET cheque_number=NULL WHERE id=2")
        reject(req('payment',1,3,1,None),sql='UPDATE treasury.payment SET bank_account_id=1 WHERE id=1')
        # Same reference in another company cannot leak or prevent preview.
        conn.exec_driver_sql("INSERT INTO accounting.journal_entry VALUES(2,2,NULL,'FV-1',101)");assert preview()==a;passed+=1
        conn.exec_driver_sql('UPDATE operations.invoice_line SET row_version=2 WHERE id=1');b=preview();assert a['source_digest']!=b['source_digest'] and a['sha256']!=b['sha256'] and a['lines']==b['lines'];passed+=1
        assert conn.execute(text('SELECT count(*) FROM accounting.journal_entry WHERE company_id=1')).scalar_one()==0;passed+=1
        # All SQL queries must use columns that actually exist in cumulative reference.
        from tools.v5_rc02_audit import inventory
        cols={(t,k) for t,k,*_ in inventory()['columns']}
        assert all((t,k) in cols for t,keys in m.COLS.items() for k in keys.split(','));passed+=1
    with tempfile.TemporaryDirectory() as d:
        fileengine=create_engine('sqlite:///'+str(Path(d)/'not_recipe.db'))
        with fileengine.begin() as conn:
            try:m.preview(conn,1,req())
            except ValueError:passed+=1
            else:raise AssertionError('Persistent DB accepted')
        fileengine.dispose()
    engine.dispose()
    print(json.dumps({'status':'PASS','checks':passed,'postgresql_runtime_verified':False,'production_authorized':False}))
if __name__=='__main__':main()
