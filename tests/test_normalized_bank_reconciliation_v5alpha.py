"""Offline exact bank reconciliation contracts plus isolated optional PostgreSQL recipe."""
from copy import deepcopy
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
import json, os, secrets, sys
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from backend import normalized_bank_reconciliation as m
from sqlalchemy.engine import URL

SAMPLE=json.loads((ROOT/'integrations/neutral/v5_bank_reconciliation/02_MATCH.example.json').read_text())
REPORT=json.loads((ROOT/'integrations/neutral/v5_bank_reconciliation/03_REPORT.example.json').read_text())

def receipt(a):
    return {**{k:v for k,v in a.items() if k!='action'},'recipe_only':True,'kind':'match','fiscal_year_id':5,'author_id':11,'submitted_at':'2028-02-20T12:00:00+00:00','state':'submitted','original_request_id':None,'reviewer_id':None,'decision_reason':None,'decided_at':None,'reconciliation_id':None,'replayed':False}


def report():
    bank=[dict(id=3,statement_id=7,date='2028-02-19',value_date='2028-02-20',label='Cheque',bank_reference='V001',cheque_number='000045',signed_amount='10000.00',allocated='6000.00',residual='4000.00'),dict(id=8,statement_id=7,date='2028-02-21',value_date=None,label='Payment',bank_reference=None,cheque_number=None,signed_amount='-3000.00',allocated='3000.00',residual='0.00')]
    book=[dict(id=4,entry_id=6,date='2028-02-18',entry_number='OD1',label='Receipt',eligibility='eligible',signed_amount='8000.00',allocated='6000.00',residual='2000.00'),dict(id=9,entry_id=10,date='2028-02-21',entry_number='OD2',label='Payment',eligibility='eligible',signed_amount='-4000.00',allocated='3000.00',residual='1000.00')]
    return {**{k:v for k,v in REPORT.items() if k!='action'},'recipe_only':True,'account_id':10,'currency':'MAD','fiscal_year_start':'2028-01-01','statement_count':2,'bank_opening':'1000.00','bank_closing':'8000.00','book_closing':'4000.00','difference':'4000.00','bank_unmatched_net':'4000.00','book_unmatched_net':'1000.00','bank_lines':bank,'book_lines':book,'allocations':[dict(request_id='v5bank_example',reconciliation_id=1,bank_transaction_id=3,journal_line_id=4,amount='6000.00'),dict(request_id='v5bank_pay',reconciliation_id=2,bank_transaction_id=8,journal_line_id=9,amount='3000.00')]}


def offline():
    n=0
    def reject(f):
        nonlocal n
        try:f()
        except (ValueError,TypeError,ArithmeticError):n+=1;return
        raise AssertionError('Invalid input/readback accepted')
    assert m.parse(json.dumps(SAMPLE))==SAMPLE
    valid=receipt(SAMPLE);assert m.check_receipt(SAMPLE,valid)==valid
    reviewed={**valid,'replayed':True,'state':'approved','reviewer_id':12,'decision_reason':'Approved','decided_at':'2028-02-20T13:00:00+00:00','reconciliation_id':42}
    assert m.check_receipt(SAMPLE,reviewed)==reviewed
    unmatch={'action':'unmatch','company_id':1,'request_id':'v5bank_undo','original_request_id':SAMPLE['request_id'],'effective_on':'2028-03-01','reason':'Undo'}
    assert m.parse(json.dumps(unmatch))==unmatch
    undo={**valid,**{k:v for k,v in unmatch.items() if k!='action'},'kind':'unmatch'}
    assert m.check_receipt(unmatch,undo)==undo
    for k,v in [('company_id',True),('company_id',0),('bank_account_id',1.0),('bank_transaction_id',False),('journal_line_id',10**18),('request_id','bad'),('request_id','v5bank_'),('request_id','v5bank_'+'x'*71),('amount',6000),('amount','0.00'),('amount','-1.00'),('amount','1.001'),('amount','1e2'),('amount','01.00'),('amount','10000000000000000.00'),('amount','NaN'),('effective_on','2028-02-30'),('effective_on','2200-01-01'),('reason',' '),('reason','x'*191),('reason','x\0'),('reviewer_id',1),('action','delete')]:
        reject(lambda:m.parse(json.dumps({**SAMPLE,k:v})))
    reject(lambda:m.parse('{"action":"match","action":"report"}'));reject(lambda:m.parse(' '*4097));reject(lambda:m.parse(json.dumps({**unmatch,'original_request_id':unmatch['request_id']})))
    reject(lambda:m.parse(json.dumps({**unmatch,'amount':'1.00'})));reject(lambda:m.parse(json.dumps({'action':'decide','company_id':1,'request_id':'v5bank_example','decision':'pending','reason':'x'})))
    reject(lambda:m.execute(json.dumps(SAMPLE),{}))
    for k,v in [('recipe_only',False),('company_id',2),('company_id',True),('fiscal_year_id',0),('bank_account_id',3),('bank_transaction_id',4),('journal_line_id',5),('amount','6000.01'),('amount',6000),('effective_on','2028-02-21'),('request_id','v5bank_other'),('original_request_id','v5bank_x'),('kind','unmatch'),('reason','Other'),('author_id',False),('state','approved'),('reviewer_id',12),('reconciliation_id',42),('replayed','true'),('unexpected',1)]:
        reject(lambda:m.check_receipt(SAMPLE,{**valid,k:v}))
    for k,v in [('reviewer_id',11),('replayed',False),('reconciliation_id',None),('reconciliation_id',True),('state','rejected')]:reject(lambda:m.check_receipt(SAMPLE,{**reviewed,k:v}))
    assert m.parse(json.dumps(REPORT))==REPORT
    r=report();assert m.check_report(REPORT,r)==r
    for k,v in [('company_id',2),('bank_account_id',3),('fiscal_year_id',2),('as_of','2028-03-30'),('currency','EUR'),('recipe_only',False),('statement_count',0),('statement_count',True),('fiscal_year_start','2028-04-01'),('bank_opening','1000.01'),('bank_closing','8000.01'),('book_closing','3999.99'),('difference','4000.01'),('bank_unmatched_net','4000.01'),('book_unmatched_net','1000.01'),('allocations',[])]:reject(lambda:m.check_report(REPORT,{**r,k:v}))
    for k,v in [('id',8),('id',True),('statement_id',False),('date','2028-03-01'),('value_date','2028-02-30'),('bank_reference',4),('cheque_number',45),('signed_amount','9999.99'),('allocated','5999.99'),('residual','4000.01')]:
        b=deepcopy(r);b['bank_lines'][0][k]=v;reject(lambda:m.check_report(REPORT,b))
    for k,v in [('id',9),('entry_id',False),('entry_number',3),('eligibility','blocked'),('eligibility','unknown'),('signed_amount','-8000.00'),('residual','2000.01')]:
        b=deepcopy(r);b['book_lines'][0][k]=v;reject(lambda:m.check_report(REPORT,b))
    for k,v in [('request_id','v5bank_pay'),('reconciliation_id',2),('bank_transaction_id',8),('journal_line_id',9),('bank_transaction_id',999),('amount','6000.01'),('amount','0.00')]:
        b=deepcopy(r);b['allocations'][0][k]=v;reject(lambda:m.check_report(REPORT,b))
    b=deepcopy(r);b['allocations'].append(b['allocations'][0]);reject(lambda:m.check_report(REPORT,b))
    # Equal signed balances do not imply matching; residuals stay visible.
    z=deepcopy(r);z['bank_opening']='0.00';z['bank_lines']=[{**z['bank_lines'][0],'signed_amount':'8000.00','allocated':'0.00','residual':'8000.00'}];z['book_lines']=[{**z['book_lines'][0],'allocated':'0.00','residual':'8000.00'}];z['allocations']=[];z.update(bank_closing='8000.00',book_closing='8000.00',difference='0.00',bank_unmatched_net='8000.00',book_unmatched_net='8000.00');assert m.check_report(REPORT,z)==z
    # Bank and ledger numeric IDs can coincide across their different tables.
    z['bank_lines'][0]['id']=z['book_lines'][0]['id'];assert m.check_report(REPORT,z)==z
    sql=(ROOT/'integrations/neutral/v5_bank_reconciliation/01_INSTALL_RECETTE.sql').read_text()
    for marker in ('CREATE TABLE cloud4.bank_match_request','CREATE TABLE cloud4.bank_match_decision','cloud4.lock_company(p_company)','cloud4.bank_projection_check','cloud4.require_open','used_bank+p_amount>v.bank_amount','used_book+p_amount>v.book_amount','m.author_id=who','FOREIGN KEY(company_id,bank_transaction_id)','FOREIGN KEY(company_id,journal_line_id)','FOREIGN KEY(company_id,reconciliation_id)','v5_bank_request_immutable','v5_bank_decision_immutable','cloud4.ledger_report','REVOKE ALL ON TABLE','GRANT EXECUTE ON FUNCTION','u.effective_on<=p_asof','INSERT INTO treasury.reconciliation','UPDATE treasury.reconciliation SET deleted_at','stmt.start_date<>next_date','s.opening_balance+movement<>s.closing_balance','cheque_number','t.credit>0 AND t.debit=0 AND l.debit>0'):
        assert marker in sql,marker
    assert not any(x in sql for x in ('DROP TABLE','DELETE FROM accounting.','UPDATE accounting.','INSERT INTO accounting.','DELETE FROM treasury.','EXECUTE format'))
    print(f'PASS offline: {n} invalid inputs/readbacks/targets rejected; exact bank/book allocations, residuals, opening bridge, same-ID sources and static SQL contract checked.')
    return n


def postgres():
    import psycopg
    from psycopg import sql
    from sqlalchemy.exc import DBAPIError
    assert os.environ.get('DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST')=='1'
    assert os.environ.get('PGHOST')=='127.0.0.1' and os.environ.get('PGDATABASE')=='diavifin_test_normalized_cloud4'
    db=os.environ['PGDATABASE'];port=int(os.environ['PGPORT']);password=secrets.token_hex(24)
    admin=dict(host='127.0.0.1',port=port,dbname=db,user=os.environ['PGUSER'],password=os.environ['PGPASSWORD'])
    def one(c,q,args=()):return c.execute(q,args).fetchone()[0]
    with psycopg.connect(**admin) as c:
        org=one(c,"INSERT INTO core.organization(code,name) VALUES('V5_BANK_RECIPE','Synthetic bank') RETURNING id")
        co=one(c,"INSERT INTO core.company(organization_id,code,legal_name) VALUES(%s,'V5_BANK_A','Synthetic A') RETURNING id",(org,))
        other=one(c,"INSERT INTO core.company(organization_id,code,legal_name) VALUES(%s,'V5_BANK_B','Synthetic B') RETURNING id",(org,))
        for name,roles,company,active in [('author',('analyst','reviewer'),co,True),('reviewer',('reviewer',),co,True),('director',('director',),co,True),('outside',('analyst',),other,True),('inactive',('analyst',),co,False),('nogrant',('analyst',),co,True)]:
            login='v5bank_'+name
            c.execute(sql.SQL('CREATE ROLE {} LOGIN PASSWORD {} NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS').format(sql.Identifier(login),sql.Literal(password)))
            if name!='nogrant':c.execute(sql.SQL('GRANT diavifin_v5_bank_operator TO {}').format(sql.Identifier(login)))
            uid=one(c,'INSERT INTO core.app_user(external_subject,email,display_name,active) VALUES(%s,%s,%s,%s) RETURNING id',(login,login+'@example.invalid',login,active))
            c.execute('INSERT INTO cloud4.login_scope(login_name,user_id) VALUES(%s,%s)',(login,uid))
            for role in roles:
                c.execute('INSERT INTO core.organization_member(organization_id,user_id,role_code) VALUES(%s,%s,%s)',(org,uid,role))
                c.execute('INSERT INTO core.company_access(organization_id,company_id,user_id,role_code) VALUES(%s,%s,%s,%s)',(org,company,uid,role))
        fy=one(c,"INSERT INTO core.fiscal_year(company_id,label,start_date,end_date) VALUES(%s,'2028','2028-01-01','2028-12-31') RETURNING id",(co,))
        jan=one(c,"INSERT INTO core.period(company_id,fiscal_year_id,label,period_type,start_date,end_date) VALUES(%s,%s,'Jan','month','2028-01-01','2028-01-31') RETURNING id",(co,fy))
        feb=one(c,"INSERT INTO core.period(company_id,fiscal_year_id,label,period_type,start_date,end_date) VALUES(%s,%s,'Feb','month','2028-02-01','2028-02-29') RETURNING id",(co,fy))
        mar=one(c,"INSERT INTO core.period(company_id,fiscal_year_id,label,period_type,start_date,end_date) VALUES(%s,%s,'Mar','month','2028-03-01','2028-03-31') RETURNING id",(co,fy))
        j=one(c,"INSERT INTO accounting.journal(company_id,code,name,journal_type,validation_status) VALUES(%s,'BQ','Bank','bank','validated') RETURNING id",(co,))
        ac=one(c,"INSERT INTO accounting.account(company_id,code,name,account_class,nature,validation_status) VALUES(%s,'5141','Bank','5','asset','validated') RETURNING id",(co,))
        counter=one(c,"INSERT INTO accounting.account(company_id,code,name,account_class,nature,validation_status) VALUES(%s,'7111','Counter','7','income','validated') RETURNING id",(co,))
        bank=one(c,"INSERT INTO treasury.bank_account(company_id,code,bank_name,account_label,currency_code,account_id,validation_status) VALUES(%s,'B001','Synthetic Bank','MAD account','MAD',%s,'validated') RETURNING id",(co,ac))
        def statement(start,end,opening,closing):
            return one(c,"INSERT INTO treasury.bank_statement(company_id,bank_account_id,start_date,end_date,opening_balance,closing_balance,validation_status) VALUES(%s,%s,%s,%s,%s,%s,'validated') RETURNING id",(co,bank,start,end,opening,closing))
        s1=statement('2028-01-01','2028-01-31',0,10000);s2=statement('2028-02-01','2028-02-29',10000,12000);s3=statement('2028-03-01','2028-03-31',12000,12000)
        def transaction(s,num,date,d,cr,balance,cheque=None):
            return one(c,"INSERT INTO treasury.bank_transaction(company_id,statement_id,line_number,operation_date,original_label,cheque_number,debit,credit,reported_balance,validation_status) VALUES(%s,%s,%s,%s,'Synthetic movement',%s,%s,%s,%s,'validated') RETURNING id",(co,s,num,date,cheque,d,cr,balance))
        t1=transaction(s1,1,'2028-01-25',0,10000,10000,'000123');t2=transaction(s2,1,'2028-02-18',0,5000,15000);t3=transaction(s2,2,'2028-02-22',3000,0,12000)
        def line(name,period,day,debit,credit):
            entry=one(c,"INSERT INTO accounting.journal_entry(company_id,journal_id,period_id,entry_number,accounting_date,label,validation_status) VALUES(%s,%s,%s,%s,%s,%s,'validated') RETURNING id",(co,j,period,name,day,name))
            lid=one(c,"INSERT INTO accounting.journal_line(company_id,entry_id,line_number,account_id,label,debit,credit,validation_status) VALUES(%s,%s,1,%s,%s,%s,%s,'validated') RETURNING id",(co,entry,ac,name,debit,credit))
            cid=one(c,"INSERT INTO accounting.journal_line(company_id,entry_id,line_number,account_id,label,debit,credit,validation_status) VALUES(%s,%s,2,%s,'Counterpart',%s,%s,'validated') RETURNING id",(co,entry,counter,credit,debit))
            c.execute("UPDATE accounting.journal_entry SET posting_state='posted' WHERE id=%s",(entry,));return lid,cid
        l1,wrong=line('Receipt1',jan,'2028-01-24',10000,0);l2,_=line('Receipt2',feb,'2028-02-16',2000,0);l3,_=line('Receipt3',feb,'2028-02-17',3000,0);l4,_=line('Payment',feb,'2028-02-21',0,4000)
    def login(name):return psycopg.connect(**{**admin,'user':'v5bank_'+name,'password':password})
    def env(name):return {'DIAVIFIN_DB_MODE':'sqlite','DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST':'1','DIAVIFIN_CLOUD4_DATABASE_URL':URL.create('postgresql+psycopg',username='v5bank_'+name,password=password,host='127.0.0.1',port=port,database=db).render_as_string(hide_password=False)}
    def run(a,user='author'):return m.execute(json.dumps(a),env(user))
    def obj(req,t=t1,l=l1,amt='6000.00',on='2028-01-26'):return {'action':'match','company_id':co,'bank_account_id':bank,'request_id':'v5bank_'+req,'bank_transaction_id':t,'journal_line_id':l,'amount':amt,'effective_on':on,'reason':'Synthetic match'}
    def decision(req,decision='approve',user='reviewer'):return run({'action':'decide','company_id':co,'request_id':'v5bank_'+req,'decision':decision,'reason':'Synthetic review'},user)
    def undo(req,original,on='2028-03-01'):return run({'action':'unmatch','company_id':co,'request_id':'v5bank_'+req,'original_request_id':'v5bank_'+original,'effective_on':on,'reason':'Synthetic undo'})
    def situation(cut='2028-02-29'):return run({'action':'report','company_id':co,'bank_account_id':bank,'fiscal_year_id':fy,'as_of':cut},'reviewer')
    def denied(f):
        try:f()
        except DBAPIError as e:assert e.orig.sqlstate in ('42501','55000','22023','23505','23514','40001','P0001'),e.orig.sqlstate;return
        except psycopg.Error as e:assert e.sqlstate in ('42501','55000','22023','23505','23514','40001','P0001'),e.sqlstate;return
        except ValueError:return
        raise AssertionError('Forbidden operation accepted')
    for user in ('reviewer','director','outside','inactive','nogrant'):denied(lambda:run(obj('denied'),user))
    denied(lambda:run({**obj('cross'),'company_id':other},'outside'));denied(lambda:run(obj('wrongaccount',l=wrong)));denied(lambda:run(obj('wrongside',t=t3,l=l2,amt='1.00',on='2028-02-25')));denied(lambda:run(obj('over',amt='10000.01')));denied(lambda:run(obj('early',on='2028-01-24')));denied(lambda:situation('2028-02-20'))
    first=obj('first');assert run(first)['state']=='submitted';assert run(first)['replayed'] is True;denied(lambda:run({**first,'amount':'1.00'}));denied(lambda:decision('first',user='author'))
    assert situation()['allocations']==[];d=decision('first');assert d['state']=='approved' and d['reconciliation_id'];denied(lambda:decision('first'));denied(lambda:run(obj('over',amt='4000.01')))
    for name in ('race1','race2'):run(obj(name,amt='4000.00',on='2028-01-27'))
    barrier=Barrier(2)
    def race(name):
        barrier.wait(timeout=10)
        try:decision(name);return True
        except DBAPIError as e:assert e.orig.sqlstate=='23514';return False
    with ThreadPoolExecutor(2) as pool:out=list(pool.map(race,('race1','race2')))
    assert sorted(out)==[False,True]
    for name,t,l,amount in [('split1',t2,l2,'2000.00'),('split2',t2,l3,'3000.00'),('pay',t3,l4,'3000.00')]:run(obj(name,t,l,amount,'2028-02-25'));decision(name)
    r=situation();assert (r['bank_closing'],r['book_closing'],r['difference'],r['book_unmatched_net'])==('12000.00','11000.00','1000.00','-1000.00');assert len(r['allocations'])==5;assert next(x for x in r['bank_lines'] if x['id']==t1)['cheque_number']=='000123'
    assert undo('undo','first')['state']=='submitted';assert decision('undo')['reconciliation_id']==d['reconciliation_id'];denied(lambda:undo('undo2','first'));assert len(situation()['allocations'])==5;assert len(situation('2028-03-31')['allocations'])==4
    run(obj('reject',amt='100.00',on='2028-03-03'));assert decision('reject','reject')['state']=='rejected';assert len(situation('2028-03-31')['allocations'])==4
    def direct(q):
        with login('author') as c:c.execute(q)
    denied(lambda:direct('SELECT * FROM cloud4.bank_match_request'));denied(lambda:direct('SELECT * FROM treasury.reconciliation'));denied(lambda:direct('SELECT cloud4.bank_active(1,1,CURRENT_DATE)'))
    with psycopg.connect(**admin) as c:
        assert one(c,'SELECT deleted_at IS NOT NULL FROM treasury.reconciliation WHERE id=%s',(d['reconciliation_id'],))
        assert one(c,'SELECT count(*) FROM treasury.reconciliation WHERE company_id=%s AND deleted_at IS NULL',(co,))==4
        c.execute('UPDATE treasury.bank_statement SET closing_balance=12001 WHERE id=%s',(s3,))
    denied(lambda:situation('2028-03-31'))
    with psycopg.connect(**admin) as c:c.execute('UPDATE treasury.bank_statement SET closing_balance=12000 WHERE id=%s',(s3,))
    assert situation('2028-03-31')['difference']=='1000.00'
    with psycopg.connect(**admin) as c:
        c.execute("INSERT INTO treasury.reconciliation(company_id,bank_transaction_id,journal_line_id,matched_on,matched_amount_base,validation_status) VALUES(%s,%s,%s,'2028-03-03',1,'validated')",(co,t1,l1))
    denied(lambda:situation('2028-03-31'))
    print('PASS physical: bank receipts/payments, split and concurrent allocation, history, scope, statement continuity, exact bank/book report, legacy refusal.')


if __name__=='__main__':
    offline()
    if '--postgres' in sys.argv:postgres()
