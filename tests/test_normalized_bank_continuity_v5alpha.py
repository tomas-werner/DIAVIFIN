"""Synthetic continuity contract; optional isolated PostgreSQL integration recipe."""
from copy import deepcopy
from pathlib import Path
import json, os, secrets, sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from backend import normalized_bank_reconciliation as bank
from backend import normalized_ledger_report as ledger


def sample():
    a={'action':'report','company_id':1,'bank_account_id':2,'fiscal_year_id':4,'as_of':'2025-01-31'}
    def br(i,st,date,s,allocated,residual,cheque=None):
        return dict(id=i,statement_id=st,date=date,value_date=None,label='Synthetic bank',bank_reference=None,cheque_number=cheque,signed_amount=s,allocated=allocated,residual=residual)
    def lr(i,e,date,s,allocated,residual):
        return dict(id=i,entry_id=e,date=date,entry_number='OD'+str(e),label='Synthetic book',eligibility='eligible',signed_amount=s,allocated=allocated,residual=residual)
    r={**{k:v for k,v in a.items() if k!='action'},'recipe_only':True,'account_id':10,'currency':'MAD','fiscal_year_start':'2025-01-01','statement_count':1,'source_year_id':3,'opening_entry_id':99,'book_opening':'800.00','carry_bank_net':'50.00','carry_book_net':'-200.00','bank_opening':'1050.00','bank_closing':'850.00','book_closing':'850.00','difference':'0.00','bank_unmatched_net':'-50.00','book_unmatched_net':'-50.00',
        'bank_lines':[br(1,11,'2024-12-27','50.00','50.00','0.00'),br(2,12,'2025-01-05','-200.00','150.00','50.00','000123')],
        'book_lines':[lr(3,13,'2024-12-29','-200.00','150.00','50.00'),lr(4,14,'2025-01-07','50.00','50.00','0.00')],
        'allocations':[dict(request_id='v5bank_part',reconciliation_id=21,bank_transaction_id=2,journal_line_id=3,amount='150.00'),dict(request_id='v5bank_receipt',reconciliation_id=22,bank_transaction_id=1,journal_line_id=4,amount='50.00')]}
    return a,r


def offline():
    n=0
    def reject(f):
        nonlocal n
        try:f()
        except (ValueError,TypeError,KeyError,ArithmeticError):n+=1;return
        raise AssertionError('Invalid continuity contract accepted')
    a,r=sample();assert bank.check_report(a,r)==r
    for k,v in [('source_year_id',4),('source_year_id',False),('opening_entry_id',0),('book_opening','800.01'),('bank_opening','1050.01'),('carry_bank_net','49.99'),('carry_book_net','-199.99'),('bank_closing','849.99'),('book_closing','850.01'),('difference','0.01'),('bank_unmatched_net','0.00'),('book_unmatched_net','0.00'),('statement_count',0),('statement_count',True),('currency','EUR'),('unexpected',1),('allocations',[])]:reject(lambda:bank.check_report(a,{**r,k:v}))
    for key in bank.CARRY_FIELDS:
        t=deepcopy(r);del t[key];reject(lambda:bank.check_report(a,t))
    for side,i,k,v in [('bank_lines',0,'date','2025-01-01'),('bank_lines',1,'date','2025-02-01'),('bank_lines',0,'signed_amount','51.00'),('bank_lines',1,'allocated','200.01'),('bank_lines',0,'id',2),('bank_lines',0,'statement_id',False),('book_lines',0,'date','2025-01-01'),('book_lines',0,'entry_id',99),('book_lines',1,'entry_id',99),('book_lines',0,'eligibility','blocked'),('book_lines',0,'residual','49.99'),('book_lines',1,'id',3),('book_lines',0,'signed_amount','200.00'),('allocations',0,'amount','150.01'),('allocations',0,'bank_transaction_id',1),('allocations',1,'journal_line_id',3),('allocations',1,'request_id','v5bank_part'),('allocations',1,'reconciliation_id',21)]:
        t=deepcopy(r);t[side][i][k]=v;reject(lambda:bank.check_report(a,t))
    # Full settlement: changing allocations does not change bank or book cash balances.
    t=deepcopy(r);t['allocations'].append(dict(request_id='v5bank_final',reconciliation_id=23,bank_transaction_id=2,journal_line_id=3,amount='50.00'))
    for item in (t['bank_lines'][1],t['book_lines'][0]):item.update(allocated='200.00',residual='0.00')
    t.update(bank_unmatched_net='0.00',book_unmatched_net='0.00');assert bank.check_report(a,t)==t
    # Correctly classify approved opening vs movements in separate ledger readback.
    la={'company_id':1,'fiscal_year_id':4,'start_date':'2025-01-01','end_date':'2025-01-31'}
    def bal(i,code,od,oc,md,mc,cd,cc):return dict(account_id=i,account_code=code,account_name=code,**dict(zip(ledger.AMOUNTS,(od,oc,md,mc,cd,cc))))
    def line(i,acc,code,num,d,c,rb):return dict(line_id=i,entry_id=14,line_number=num,account_id=acc,account_code=code,account_name=code,accounting_date='2025-01-07',entry_number='OD14',journal_code='OD',entry_label='Receipt',line_label='Receipt',debit=d,credit=c,running_balance=rb)
    lr={**la,'recipe_only':True,'currency':'MAD','fiscal_year_start':'2025-01-01','balance':[bal(11,'1111','0.00','800.00','0.00','50.00','0.00','850.00'),bal(10,'5141','800.00','0.00','50.00','0.00','850.00','0.00')], 'ledger':[line(5,11,'1111',2,'0.00','50.00','-850.00'),line(4,10,'5141',1,'50.00','0.00','850.00')]}
    assert ledger.check_result(la,lr)==lr
    for i,k,v in [(0,'opening_credit','799.99'),(1,'movement_debit','850.00'),(1,'opening_debit','0.00'),(0,'movement_credit','0.00')]:
        q=deepcopy(lr);q['balance'][i][k]=v;reject(lambda:ledger.check_result(la,q))
    q=deepcopy(lr);q['ledger'][1]['running_balance']='50.00';reject(lambda:ledger.check_result(la,q))
    s=(ROOT/'integrations/neutral/v5_bank_continuity/01_INSTALL_RECETTE.sql').read_text()
    for marker in ('bank_carry_evidence','Previous approved bank report changed','Statement opening differs from approved previous closing','Book opening differs from approved closing','e.id<>opening_id','e.id<>(evidence','Allocation exceeds bank or book residual','WHERE fiscal_year_id=target.id','cloud4.ledger_report_opening','bank_reconciliation_report_legacy','bank_match_validate_legacy','Unexplained opening difference or blocked bank carry item','FOR SHARE OF t,s,l,e,p,y','REVOKE ALL ON FUNCTION','ORDER BY (item->>\'account_code\')'):
        assert marker in s,marker
    assert s.count('BEGIN;')==1 and s.rstrip().endswith('COMMIT;') and 'DROP TABLE' not in s and 'INSERT INTO treasury.bank_transaction' not in s
    print(f'PASS offline: {n} invalid continuity/ledger contracts rejected; both carry directions, partial/full settlement, opening columns and static SQL markers checked.')
    return n


def postgres():
    import psycopg
    from psycopg import sql
    assert os.environ.get('DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST')=='1'
    assert os.environ.get('PGHOST')=='127.0.0.1' and os.environ.get('PGDATABASE')=='diavifin_test_normalized_cloud4'
    admin=dict(host='127.0.0.1',port=int(os.environ['PGPORT']),dbname=os.environ['PGDATABASE'],user=os.environ['PGUSER'],password=os.environ['PGPASSWORD']);password=secrets.token_hex(24)
    def one(c,q,args=()):return c.execute(q,args).fetchone()[0]
    with psycopg.connect(**admin) as c:
        org=one(c,"INSERT INTO core.organization(code,name) VALUES('V5_CONT_RECIPE','Synthetic continuity') RETURNING id")
        co=one(c,"INSERT INTO core.company(organization_id,code,legal_name) VALUES(%s,'V5_CONT_A','Synthetic A') RETURNING id",(org,));other=one(c,"INSERT INTO core.company(organization_id,code,legal_name) VALUES(%s,'V5_CONT_B','Synthetic B') RETURNING id",(org,))
        for name,role,company in [('author','analyst',co),('reviewer','reviewer',co),('director','director',co),('outside','analyst',other)]:
            login='v5cont_'+name;c.execute(sql.SQL('CREATE ROLE {} LOGIN PASSWORD {} NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS').format(sql.Identifier(login),sql.Literal(password)))
            for g in ('diavifin_v5_close_operator','diavifin_v5_opening_operator','diavifin_v5_bank_operator','diavifin_v5_ledger_reader'):
                c.execute(sql.SQL('GRANT {} TO {}').format(sql.Identifier(g),sql.Identifier(login)))
            uid=one(c,'INSERT INTO core.app_user(external_subject,email,display_name) VALUES(%s,%s,%s) RETURNING id',(login,login+'@example.invalid',login));c.execute('INSERT INTO cloud4.login_scope(login_name,user_id) VALUES(%s,%s)',(login,uid));c.execute('INSERT INTO core.organization_member(organization_id,user_id,role_code) VALUES(%s,%s,%s)',(org,uid,role));c.execute('INSERT INTO core.company_access(organization_id,company_id,user_id,role_code) VALUES(%s,%s,%s,%s)',(org,company,uid,role))
        fy=one(c,"INSERT INTO core.fiscal_year(company_id,label,start_date,end_date) VALUES(%s,'Short 2024','2024-12-01','2024-12-31') RETURNING id",(co,));nxt=one(c,"INSERT INTO core.fiscal_year(company_id,label,start_date,end_date) VALUES(%s,'Short 2025','2025-01-01','2025-01-31') RETURNING id",(co,))
        dec=one(c,"INSERT INTO core.period(company_id,fiscal_year_id,label,period_type,start_date,end_date) VALUES(%s,%s,'Dec','month','2024-12-01','2024-12-31') RETURNING id",(co,fy));jan=one(c,"INSERT INTO core.period(company_id,fiscal_year_id,label,period_type,start_date,end_date) VALUES(%s,%s,'Jan','month','2025-01-01','2025-01-31') RETURNING id",(co,nxt))
        od=one(c,"INSERT INTO accounting.journal(company_id,code,name,journal_type,validation_status) VALUES(%s,'OD','General','general','validated') RETURNING id",(co,));an=one(c,"INSERT INTO accounting.journal(company_id,code,name,journal_type,validation_status) VALUES(%s,'AN','Opening','opening','validated') RETURNING id",(co,))
        ac=one(c,"INSERT INTO accounting.account(company_id,code,name,account_class,nature,validation_status) VALUES(%s,'5141','Bank','5','asset','validated') RETURNING id",(co,));cap=one(c,"INSERT INTO accounting.account(company_id,code,name,account_class,nature,validation_status) VALUES(%s,'1111','Capital','1','equity','validated') RETURNING id",(co,))
        ba=one(c,"INSERT INTO treasury.bank_account(company_id,code,bank_name,account_label,currency_code,account_id,validation_status) VALUES(%s,'B001','Synthetic Bank','MAD account','MAD',%s,'validated') RETURNING id",(co,ac))
        def statement(c,start,end,opening,closing):return one(c,"INSERT INTO treasury.bank_statement(company_id,bank_account_id,start_date,end_date,opening_balance,closing_balance,validation_status) VALUES(%s,%s,%s,%s,%s,%s,'validated') RETURNING id",(co,ba,start,end,opening,closing))
        def tx(c,s,num,day,d,cr,balance,cheque=None):return one(c,"INSERT INTO treasury.bank_transaction(company_id,statement_id,line_number,operation_date,original_label,cheque_number,debit,credit,reported_balance,validation_status) VALUES(%s,%s,%s,%s,'Synthetic',%s,%s,%s,%s,'validated') RETURNING id",(co,s,num,day,cheque,d,cr,balance))
        def post(c,period,day,num,d,cr):
            e=one(c,"INSERT INTO accounting.journal_entry(company_id,journal_id,period_id,entry_number,accounting_date,label,validation_status) VALUES(%s,%s,%s,%s,%s,%s,'submitted') RETURNING id",(co,od,period,num,day,num));l=one(c,"INSERT INTO accounting.journal_line(company_id,entry_id,line_number,account_id,label,debit,credit,validation_status) VALUES(%s,%s,1,%s,'Synthetic',%s,%s,'validated') RETURNING id",(co,e,ac,d,cr));c.execute("INSERT INTO accounting.journal_line(company_id,entry_id,line_number,account_id,label,debit,credit,validation_status) VALUES(%s,%s,2,%s,'Counterpart',%s,%s,'validated')",(co,e,cap,cr,d));c.execute("UPDATE accounting.journal_entry SET posting_state='posted',validation_status='validated' WHERE id=%s",(e,));return l
        st=statement(c,'2024-12-01','2024-12-31',0,1050);dep=tx(c,st,1,'2024-12-10',0,1000,1000);oldtx=tx(c,st,2,'2024-12-27',0,50,1050);ld=post(c,dec,'2024-12-10','OD1',1000,0);oldline=post(c,dec,'2024-12-29','OD2',0,200)
    def query(name,q,args=()):
        with psycopg.connect(**{**admin,'user':'v5cont_'+name,'password':password}) as c:return one(c,q,args)
    def deny(name,q,args=()):
        try:query(name,q,args)
        except psycopg.Error:return
        raise AssertionError('Unexpected workflow success')
    br='SELECT cloud4.bank_reconciliation_report(%s,%s,%s,%s)';req='SELECT cloud4.request_bank_match(%s,%s,%s,%s,%s,%s,%s,%s)';decision='SELECT cloud4.decide_bank_match(%s,%s,%s,%s)'
    def match(key,t,l,amount,date):
        q=query('author',req,(co,key,ba,t,l,amount,date,'Synthetic match'));assert q['state']=='submitted';return query('reviewer',decision,(co,key,'approve','Reviewed'))
    match('v5bank_cont_old',dep,ld,'1000.00','2024-12-10');prior=query('author',br,(co,ba,fy,'2024-12-31'));assert prior['difference']=='250.00'
    for period,key in [(dec,'v5close_cont_month'),(None,'v5close_cont_year')]:
        query('author','SELECT cloud4.request_closing(%s,%s,%s,%s,%s,%s)',(co,key,fy,period,'Synthetic closing','DOC'));query('director','SELECT cloud4.decide_closing(%s,%s,%s,%s)',(co,key,'approve','Reviewed'))
    plan=query('author','SELECT cloud4.opening_preview(%s,%s,%s,%s)',(co,fy,nxt,an));assert plan['total_debit']==plan['total_credit']=='800.00'
    query('author','SELECT cloud4.request_opening(%s,%s,%s,%s,%s,%s)',(co,'v5open_cont',fy,nxt,an,'Carry'));receipt=query('director','SELECT cloud4.decide_opening(%s,%s,%s,%s)',(co,'v5open_cont','approve','Reviewed'));eid=receipt['entry_id']
    with psycopg.connect(**admin) as c:
        st2=statement(c,'2025-01-01','2025-01-31',1050,850);newtx=tx(c,st2,1,'2025-01-05',200,0,850,'000123');newl=post(c,jan,'2025-01-07','OD3',50,0);anline=one(c,'SELECT id FROM accounting.journal_line WHERE (company_id,entry_id,account_id)=(%s,%s,%s)',(co,eid,ac))
    def report():
        a={'action':'report','company_id':co,'bank_account_id':ba,'fiscal_year_id':nxt,'as_of':'2025-01-31'};r=query('author',br,(co,ba,nxt,'2025-01-31'));return bank.check_report(a,r)
    r=report();assert (r['book_opening'],r['bank_opening'],r['difference'])==('800.00','1050.00','0.00') and r['opening_entry_id']==eid
    deny('outside',br,(co,ba,nxt,'2025-01-31'));deny('author',req,(co,'v5bank_cont_an',ba,oldtx,anline,'1.00','2025-01-07','AN forbidden'));deny('author',req,(co,'v5bank_cont_fullold',ba,dep,newl,'1.00','2025-01-07','Already reconciled'))
    match('v5bank_cont_1',newtx,oldline,'150.00','2025-01-07');match('v5bank_cont_2',oldtx,newl,'50.00','2025-01-07');assert report()['book_unmatched_net']=='-50.00'
    deny('author',req,(co,'v5bank_cont_over',ba,newtx,oldline,'50.01','2025-01-08','Exceeds residual'));match('v5bank_cont_3',newtx,oldline,'50.00','2025-01-08');r=report();assert r['bank_unmatched_net']==r['book_unmatched_net']=='0.00'
    assert query('author',br,(co,ba,fy,'2024-12-31'))==prior
    lg=query('author','SELECT cloud4.ledger_report_opening(%s,%s,%s,%s)',(co,nxt,'2025-01-01','2025-01-31'));ledger.check_result({'company_id':co,'fiscal_year_id':nxt,'start_date':'2025-01-01','end_date':'2025-01-31'},lg);b=next(x for x in lg['balance'] if x['account_id']==ac);assert (b['opening_debit'],b['movement_debit'],b['closing_debit'])==('800.00','50.00','850.00');assert all(x['entry_id']!=eid for x in lg['ledger'])
    query('author','SELECT cloud4.request_bank_unmatch(%s,%s,%s,%s,%s)',(co,'v5bank_cont_undo','v5bank_cont_3','2025-01-09','Undo'));query('reviewer',decision,(co,'v5bank_cont_undo','approve','Reviewed'));assert report()['book_unmatched_net']=='-50.00';assert query('author',br,(co,ba,fy,'2024-12-31'))==prior
    deny('author','SELECT cloud4.request_bank_unmatch(%s,%s,%s,%s,%s)',(co,'v5bank_cont_undo_old','v5bank_cont_old','2025-01-09','Forbidden previous year'))
    with psycopg.connect(**admin) as c:c.execute('UPDATE treasury.bank_statement SET opening_balance=1051,closing_balance=851 WHERE id=%s',(st2,))
    deny('author',br,(co,ba,nxt,'2025-01-31'))
    print('PASS physical continuity: both directions, partial and full allocation, same-year undo, source history unchanged, AN excluded, opening columns, incorrect first statement rejected.')

if __name__=='__main__':
    offline()
    if '--postgres' in sys.argv:postgres()
