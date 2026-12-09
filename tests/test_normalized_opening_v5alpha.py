"""Opening carry-forward contract and optional isolated physical recipe."""
from copy import deepcopy
from pathlib import Path
import json,os,secrets,sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from backend import normalized_opening as m
SAMPLE=json.loads((ROOT/'integrations/neutral/v5_opening/02_REQUEST.example.json').read_text())
DECISION=json.loads((ROOT/'integrations/neutral/v5_opening/03_DECIDE.example.json').read_text())

def sample():
    return {**{k:SAMPLE[k] for k in m.TARGET},'recipe_only':True,'currency':'MAD','closure_request_id':'v5close_year','period_id':20,'opening_date':'2025-01-01','total_debit':'120.00','total_credit':'120.00','lines':[
        {'account_id':1,'account_code':'1111','source_line_id':None,'party_id':None,'auxiliary_code':None,'due_date':None,'debit':'0.00','credit':'100.00'},
        {'account_id':2,'account_code':'3421','source_line_id':21,'party_id':51,'auxiliary_code':'C001','due_date':'2024-12-20','debit':'60.00','credit':'0.00'},
        {'account_id':3,'account_code':'4411','source_line_id':22,'party_id':52,'auxiliary_code':'F001','due_date':'2025-01-20','debit':'0.00','credit':'20.00'},
        {'account_id':4,'account_code':'5161','source_line_id':None,'party_id':None,'auxiliary_code':None,'due_date':None,'debit':'60.00','credit':'0.00'}]}

def offline():
    n=0
    def reject(f):
        nonlocal n
        try:f()
        except (ValueError,TypeError,KeyError,ArithmeticError):n+=1;return
        raise AssertionError('Invalid opening contract accepted')
    assert m.parse(json.dumps(SAMPLE))==SAMPLE and m.parse(json.dumps(DECISION))==DECISION
    p=sample();assert m.check_plan(SAMPLE,p)==p
    r={'recipe_only':True,'company_id':1,'request_id':SAMPLE['request_id'],'author_id':7,'reason':SAMPLE['reason'],'submitted_at':'2025-01-01T10:00:00+00:00','plan':p,'state':'submitted','reviewer_id':None,'decision_reason':None,'decided_at':None,'entry_id':None}
    assert m.check_receipt(SAMPLE,r)==r
    for k,v in [('company_id',True),('company_id',0),('source_year_id',11),('source_year_id',1.0),('source_year_id',None),('target_year_id',10**18),('target_year_id',-1),('journal_id','12'),('request_id','bad'),('request_id','v5open_'),('request_id','v5open_'+'x'*74),('reason',' '),('reason','x'*501),('reason','a\0b'),('action','delete'),('action',[]),('amount','10.00'),('author_id',7)]:reject(lambda:m.parse(json.dumps({**SAMPLE,k:v})))
    reject(lambda:m.parse('{"action":"preview","action":"inspect"}'));reject(lambda:m.parse(' '*4097));reject(lambda:m.execute(json.dumps(SAMPLE),{}));reject(lambda:m.parse(json.dumps({**DECISION,'decision':'post'})))
    for k,v in [('company_id',2),('company_id',True),('source_year_id',5),('target_year_id',10),('journal_id',99),('period_id',0),('currency','EUR'),('recipe_only',False),('closure_request_id','arbitrary'),('opening_date','2025-02-29'),('total_debit','120.01'),('total_credit','120.01'),('lines',[]),('lines',p['lines'][:1]),('lines',p['lines']*126),('lines',list(reversed(p['lines']))),('unexpected',1)]:reject(lambda:m.check_plan(SAMPLE,{**p,k:v}))
    for i,k,v in [(0,'account_code','7111'),(0,'account_code','6'),(0,'account_id',False),(0,'due_date','2025-01-01'),(0,'source_line_id',11),(0,'party_id',5),(0,'auxiliary_code','X'),(0,'credit','100.000'),(0,'debit','0.01'),(1,'source_line_id',0),(1,'source_line_id',None),(1,'party_id',None),(1,'auxiliary_code',' '),(1,'due_date','2025-02-29'),(1,'debit','-60.00'),(1,'debit',60),(1,'debit','59.99'),(1,'credit','1.00'),(1,'unexpected','x'),(2,'source_line_id',21),(2,'account_id',2),(2,'account_code','3421'),(3,'debit','10000000000000000.00')]:
        z=deepcopy(p);z['lines'][i][k]=v;reject(lambda:m.check_plan(SAMPLE,z))
    for k,v in [('company_id',2),('request_id','v5open_other'),('author_id',0),('reason','Different'),('state','posted'),('reviewer_id',8),('decision_reason','R'),('decided_at','2025-01-01'),('entry_id',5)]:reject(lambda:m.check_receipt(SAMPLE,{**r,k:v}))
    for d,entry,state in [('approve',123,'approved'),('reject',None,'rejected')]:
        args={**DECISION,'decision':d};q={**r,'state':state,'reviewer_id':8,'decision_reason':args['reason'],'decided_at':'2025-01-02T10:00:00+00:00','entry_id':entry}
        assert m.check_receipt(args,q)==q
        reject(lambda:m.check_receipt(args,{**q,'reviewer_id':7}));reject(lambda:m.check_receipt(args,{**q,'entry_id':None if d=='approve' else 5}));reject(lambda:m.check_receipt(args,{**q,'decision_reason':'Different'}))
    # Independent centime example: partial settlement reduces residual, not the original amount.
    assert 10000-4000==m.ledger.cents(p['lines'][1]['debit'])
    assert 4000+2000==m.ledger.cents(p['lines'][3]['debit'])
    assert sum(m.ledger.cents(x['debit'])-m.ledger.cents(x['credit']) for x in p['lines'])==0
    sql=(ROOT/'integrations/neutral/v5_opening/01_INSTALL_RECETTE.sql').read_text()
    for marker in ('CREATE TABLE cloud4.opening_request','CREATE TABLE cloud4.opening_decision','CREATE TABLE cloud4.opening_lineage','v5_opening_once','cloud4.lock_company(p_company)','cloud4.ledger_report','cloud4.aging_report','cloud4.bank_reconciliation_report','Annual evidence changed','Target exercise must have no entries','actual IS DISTINCT FROM r.plan','r.author_id=who','Opening readback failed','v5_opening_journal_guard','FOREIGN KEY(company_id,source_line_id)','FOREIGN KEY(company_id,opening_line_id)','v5_opening_lineage_immutable','Complete target monthly calendar required'):
        assert marker in sql,marker
    assert not any(x in sql for x in ('DROP TABLE','DELETE FROM accounting.','EXECUTE format'))
    print(f'PASS offline: {n} invalid opening inputs/readbacks rejected; integer-cent residual example, separate approval and static SQL contract checked.')
    return n

def postgres():
    import psycopg
    from psycopg import sql
    from psycopg.types.json import Jsonb
    assert os.environ.get('DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST')=='1'
    assert os.environ.get('PGHOST')=='127.0.0.1' and os.environ.get('PGDATABASE')=='diavifin_test_normalized_cloud4'
    admin=dict(host='127.0.0.1',port=int(os.environ['PGPORT']),dbname=os.environ['PGDATABASE'],user=os.environ['PGUSER'],password=os.environ['PGPASSWORD']);password=secrets.token_hex(24)
    def one(c,q,args=()):return c.execute(q,args).fetchone()[0]
    with psycopg.connect(**admin) as c:
        org=one(c,"INSERT INTO core.organization(code,name) VALUES('V5_OPEN_RECIPE','Synthetic opening') RETURNING id")
        co=one(c,"INSERT INTO core.company(organization_id,code,legal_name) VALUES(%s,'V5_OPEN_A','Synthetic A') RETURNING id",(org,))
        other=one(c,"INSERT INTO core.company(organization_id,code,legal_name) VALUES(%s,'V5_OPEN_B','Synthetic B') RETURNING id",(org,))
        for name,roles,company,grant in [('author',('analyst','director'),co,True),('director',('director',),co,True),('reviewer',('reviewer',),co,True),('outside',('director',),other,True),('nogrant',('director',),co,False)]:
            login='v5open_'+name
            c.execute(sql.SQL('CREATE ROLE {} LOGIN PASSWORD {} NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS').format(sql.Identifier(login),sql.Literal(password)))
            for role in ('diavifin_cloud4_operator','diavifin_v5_close_operator','diavifin_v5_matching_operator')+ (('diavifin_v5_opening_operator',) if grant else ()):
                c.execute(sql.SQL('GRANT {} TO {}').format(sql.Identifier(role),sql.Identifier(login)))
            uid=one(c,'INSERT INTO core.app_user(external_subject,email,display_name) VALUES(%s,%s,%s) RETURNING id',(login,login+'@example.invalid',login))
            c.execute('INSERT INTO cloud4.login_scope(login_name,user_id) VALUES(%s,%s)',(login,uid))
            for role in roles:
                c.execute('INSERT INTO core.organization_member(organization_id,user_id,role_code) VALUES(%s,%s,%s)',(org,uid,role));c.execute('INSERT INTO core.company_access(organization_id,company_id,user_id,role_code) VALUES(%s,%s,%s,%s)',(org,company,uid,role))
        fy=one(c,"INSERT INTO core.fiscal_year(company_id,label,start_date,end_date) VALUES(%s,'Short 2023','2023-12-01','2023-12-31') RETURNING id",(co,))
        nxt=one(c,"INSERT INTO core.fiscal_year(company_id,label,start_date,end_date) VALUES(%s,'Short 2024','2024-01-01','2024-01-31') RETURNING id",(co,))
        dec=one(c,"INSERT INTO core.period(company_id,fiscal_year_id,label,period_type,start_date,end_date) VALUES(%s,%s,'Dec','month','2023-12-01','2023-12-31') RETURNING id",(co,fy))
        jan=one(c,"INSERT INTO core.period(company_id,fiscal_year_id,label,period_type,start_date,end_date) VALUES(%s,%s,'Jan','month','2024-01-01','2024-01-31') RETURNING id",(co,nxt))
        od=one(c,"INSERT INTO accounting.journal(company_id,code,name,journal_type,validation_status) VALUES(%s,'OD','General','general','validated') RETURNING id",(co,))
        an=one(c,"INSERT INTO accounting.journal(company_id,code,name,journal_type,validation_status) VALUES(%s,'AN','Opening','opening','validated') RETURNING id",(co,))
        def account(code,nature,aux=None):return one(c,"INSERT INTO accounting.account(company_id,code,name,account_class,nature,auxiliary_type,validation_status) VALUES(%s,%s,%s,%s,%s,%s,'validated') RETURNING id",(co,code,code,code[0],nature,aux))
        capital=account('1111','equity');cust=account('3421','asset','customer');sup=account('4411','liability','supplier');cash=account('5161','asset')
        customer=one(c,"INSERT INTO operations.party(company_id,code,legal_name,is_customer,account_id,validation_status) VALUES(%s,'C001','Customer',true,%s,'validated') RETURNING id",(co,cust))
        supplier=one(c,"INSERT INTO operations.party(company_id,code,legal_name,is_supplier,account_id,validation_status) VALUES(%s,'F001','Supplier',true,%s,'validated') RETURNING id",(co,sup))
        def post(c,period,date,number,lines):
            eid=one(c,"INSERT INTO accounting.journal_entry(company_id,journal_id,period_id,entry_number,accounting_date,label,validation_status) VALUES(%s,%s,%s,%s,%s,%s,'submitted') RETURNING id",(co,od,period,number,date,number))
            ids=[]
            for i,(acc,d,cr,aux,due) in enumerate(lines,1):
                ids.append(one(c,"INSERT INTO accounting.journal_line(company_id,entry_id,line_number,account_id,label,debit,credit,auxiliary_code,due_date,validation_status) VALUES(%s,%s,%s,%s,'Synthetic',%s,%s,%s,%s,'validated') RETURNING id",(co,eid,i,acc,d,cr,aux,due)))
            c.execute("UPDATE accounting.journal_entry SET posting_state='posted',validation_status='validated' WHERE id=%s",(eid,));return ids
        invoice=post(c,dec,'2023-12-05','OD1',[(cust,100,0,'C001','2023-12-20'),(capital,0,100,None,None)])[0]
        payment=post(c,dec,'2023-12-15','OD2',[(cash,40,0,None,None),(cust,0,40,'C001',None)])[1]
        debt=post(c,dec,'2023-12-20','OD3',[(cash,20,0,None,None),(sup,0,20,'F001','2024-01-20')])[1]
    def query(name,q,args=()):
        with psycopg.connect(**{**admin,'user':'v5open_'+name,'password':password}) as c:return one(c,q,args)
    def deny(name,q,args=()):
        try:query(name,q,args)
        except psycopg.Error:return
        raise AssertionError('Unexpected permission or workflow success')
    prev='SELECT cloud4.opening_preview(%s,%s,%s,%s)';req='SELECT cloud4.request_opening(%s,%s,%s,%s,%s,%s)';decide='SELECT cloud4.decide_opening(%s,%s,%s,%s)'
    deny('author',prev,(co,fy,nxt,an)) # source not closed
    query('author','SELECT cloud4.request_match(%s,%s,%s,%s,%s,%s,%s)',(co,'v5match_openfixture',invoice,payment,'40.00','2023-12-16','Partial receipt'))
    query('reviewer','SELECT cloud4.decide_match(%s,%s,%s,%s)',(co,'v5match_openfixture','approve','Review'))
    for period,key in [(dec,'v5close_open_month'),(None,'v5close_open_year')]:
        query('author','SELECT cloud4.request_closing(%s,%s,%s,%s,%s,%s)',(co,key,fy,period,'Synthetic closing','DOC'))
        query('director','SELECT cloud4.decide_closing(%s,%s,%s,%s)',(co,key,'approve','Reviewed'))
    for name in ('outside','nogrant'):deny(name,prev,(co,fy,nxt,an))
    deny('author',prev,(co,fy,nxt,od));deny('author',prev,(co,nxt,fy,an))
    plan=query('author',prev,(co,fy,nxt,an));m.check_plan({'company_id':co,'source_year_id':fy,'target_year_id':nxt,'journal_id':an},plan)
    assert plan['total_debit']==plan['total_credit']=='120.00'
    assert {x['source_line_id']:x['debit'] if x['debit']!='0.00' else x['credit'] for x in plan['lines'] if x['source_line_id'] is not None}=={invoice:'60.00',debt:'20.00'}
    # The generic submission cannot write to the opening journal.
    deny('author','SELECT cloud4.submit(%s,%s,%s,%s,%s,%s,%s,%s)',(co,'bypass',an,jan,'2024-01-01','Manual','Bypass',Jsonb([{'account_id':cash,'label':'D','debit':1,'credit':0},{'account_id':capital,'label':'C','debit':0,'credit':1}])))
    args=(co,'v5open_reject',fy,nxt,an,'Carry');r=query('author',req,args);assert query('author',req,args)==r
    deny('author',decide,(co,'v5open_reject','approve','Self'));deny('author',req,(co,'v5open_pending',fy,nxt,an,'Duplicate'))
    assert query('director',decide,(co,'v5open_reject','reject','Review again'))['state']=='rejected'
    query('author',req,(co,'v5open_final',fy,nxt,an,'Carry'));receipt=query('director',decide,(co,'v5open_final','approve','Approved'))
    assert receipt['state']=='approved' and receipt['entry_id'];eid=receipt['entry_id']
    deny('director',decide,(co,'v5open_final','approve','Duplicate'));deny('author',req,(co,'v5open_duplicate',fy,nxt,an,'Duplicate'))
    with psycopg.connect(**admin) as c:
        assert one(c,'SELECT posting_state FROM accounting.journal_entry WHERE id=%s',(eid,))=='posted'
        assert one(c,'SELECT sum(debit-credit) FROM accounting.journal_line WHERE entry_id=%s',(eid,))==0
        assert one(c,'SELECT count(*) FROM cloud4.opening_lineage WHERE company_id=%s',(co,))==2
        carried=one(c,'SELECT opening_line_id FROM cloud4.opening_lineage WHERE (company_id,source_line_id)=(%s,%s)',(co,invoice))
        assert one(c,'SELECT debit FROM accounting.journal_line WHERE id=%s',(carried,))==60
        assert one(c,'SELECT due_date::text FROM accounting.journal_line WHERE id=%s',(carried,))=='2023-12-20'
        nextpay=post(c,jan,'2024-01-10','OD4',[(cash,60,0,None,None),(cust,0,60,'C001',None)])[1]
    query('author','SELECT cloud4.request_match(%s,%s,%s,%s,%s,%s,%s)',(co,'v5match_open_next',carried,nextpay,'60.00','2024-01-10','Settlement after opening'))
    query('reviewer','SELECT cloud4.decide_match(%s,%s,%s,%s)',(co,'v5match_open_next','approve','Review'))
    aging=query('author','SELECT cloud4.aging_report(%s,%s,%s)',(co,nxt,'2024-01-10'))
    assert next(x for x in aging['lines'] if x['line_id']==carried)['residual']=='0.00'
    print('PASS physical: annual seal, partial auxiliary carry, rejection/retry, authorization, duplicate prevention, exact posting, lineage and N+1 settlement.')

if __name__=='__main__':
    offline()
    if '--postgres' in sys.argv:postgres()
