"""Offline matching contract checks + optional isolated PostgreSQL integration."""
from copy import deepcopy
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from decimal import Decimal
from pathlib import Path
import json, os, secrets, sys
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from backend import normalized_matching as m
from sqlalchemy.engine import URL

SAMPLE=json.loads((ROOT/'integrations/neutral/v5_matching/02_MATCH.example.json').read_text())
AGING=json.loads((ROOT/'integrations/neutral/v5_matching/03_AGING.example.json').read_text())

def receipt(a):
    return {**{k:v for k,v in a.items() if k!='action'},'recipe_only':True,'kind':'match','fiscal_year_id':1,'account_id':3,'party_id':7,'author_id':11,'submitted_at':'2028-02-20T12:00:00+00:00','state':'submitted','original_request_id':None,'reviewer_id':None,'decision_reason':None,'decided_at':None,'replayed':False}

def report():
    rows=[dict(line_id=10,entry_id=2,account_id=3,account_code='3421',party_type='customer',party_id=7,auxiliary_code='C01',accounting_date='2028-01-15',due_date='2028-02-15',debit='10000.00',credit='0.00',allocated='6000.00',residual='4000.00',eligibility='eligible',bucket='31_60'),
          dict(line_id=20,entry_id=3,account_id=3,account_code='3421',party_type='customer',party_id=7,auxiliary_code='C01',accounting_date='2028-02-20',due_date=None,debit='0.00',credit='7000.00',allocated='6000.00',residual='1000.00',eligibility='eligible',bucket='opposite_side')]
    return {**{k:v for k,v in AGING.items() if k!='action'},'recipe_only':True,'currency':'MAD','fiscal_year_start':'2028-01-01','coverage_complete':True,'lines':rows,
            'summary':[{**{k:l[k] for k in m.GROUP},'residual_debit':l['residual'] if l['debit']!='0.00' else '0.00','residual_credit':l['residual'] if l['credit']!='0.00' else '0.00'} for l in rows],
            'book_balance':[{'account_id':3,'closing_debit':'3000.00','closing_credit':'0.00'}]}

def offline():
    n=0
    def reject(f):
        nonlocal n
        try:f()
        except (ValueError,TypeError,ArithmeticError):n+=1;return
        raise AssertionError('Invalid input/readback accepted')
    assert m.parse(json.dumps(SAMPLE))==SAMPLE
    valid=receipt(SAMPLE);assert m.check_receipt(SAMPLE,valid)==valid
    reviewed={**valid,'replayed':True,'state':'approved','reviewer_id':12,'decision_reason':'Approved','decided_at':'2028-02-20T13:00:00+00:00'}
    assert m.check_receipt(SAMPLE,reviewed)==reviewed
    unmatch={'action':'unmatch','company_id':1,'request_id':'v5match_undo','original_request_id':SAMPLE['request_id'],'effective_on':'2028-03-01','reason':'Undo'}
    assert m.parse(json.dumps(unmatch))==unmatch
    undo={**valid,**{k:v for k,v in unmatch.items() if k!='action'},'kind':'unmatch'}
    assert m.check_receipt(unmatch,undo)==undo
    for k,v in [('company_id',True),('company_id',0),('debit_line_id',1.0),('credit_line_id',10),('credit_line_id',10**18),('request_id','bad'),('request_id','v5match_'),('request_id','v5match_'+'x'*71),('amount',6000),('amount','0.00'),('amount','-1.00'),('amount','1.001'),('amount','1e2'),('amount','01.00'),('amount','10000000000000000.00'),('amount','NaN'),('effective_on','2028-02-30'),('effective_on','2200-01-01'),('reason',' '),('reason','x'*191),('reason','x\0'),('party_id',1),('action','delete')]:
        reject(lambda:m.parse(json.dumps({**SAMPLE,k:v})))
    reject(lambda:m.parse('{"action":"match","action":"aging"}'));reject(lambda:m.parse(' '*4097))
    reject(lambda:m.parse(json.dumps({**unmatch,'original_request_id':unmatch['request_id']})))
    reject(lambda:m.parse(json.dumps({**unmatch,'amount':'1.00'})))
    reject(lambda:m.parse(json.dumps({'action':'decide','company_id':1,'request_id':'v5match_example','decision':'approve','reason':''})))
    reject(lambda:m.parse(json.dumps({'action':'decide','company_id':1,'request_id':'v5match_example','decision':'pending','reason':'x'})))
    reject(lambda:m.execute(json.dumps(SAMPLE),{}))
    for k,v in [('recipe_only',False),('company_id',2),('company_id',True),('party_id',0),('debit_line_id',20),('credit_line_id',21),('amount','6000.01'),('amount',6000),('effective_on','2028-02-21'),('request_id','v5match_other'),('original_request_id','v5match_x'),('kind','unmatch'),('reason','Other'),('author_id',False),('state','approved'),('reviewer_id',12),('replayed','true'),('unexpected',1)]:
        reject(lambda:m.check_receipt(SAMPLE,{**valid,k:v}))
    reject(lambda:m.check_receipt(SAMPLE,{**reviewed,'reviewer_id':11}));reject(lambda:m.check_receipt(SAMPLE,{**reviewed,'replayed':False}))
    assert m.parse(json.dumps(AGING))==AGING
    r=report();assert m.check_aging(AGING,r)==r
    exposure=m.cash_exposure(AGING,r)
    assert exposure['source_residuals_conserved'] and not exposure['cash_flows_generated']
    assert exposure['dated_maturities']==[dict(direction='incoming',due_date='2028-02-15',category='overdue',residual_amount='4000.00',line_count=1)]
    assert next(x for x in exposure['summary'] if x['party_type']=='customer' and x['category']=='opposite_side')['residual_credit']=='1000.00'
    assert not exposure['production_authorized'] and not exposure['payment_dates_predicted']
    from backend import normalized_cash_plan as cash
    scenario=dict(aging=AGING,aging_digest=cash.digest(r),through='2028-06-30',
        allocations=[dict(line_id=10,forecast_on='2028-04-15',amount='2500.00',reason='Synthetic assumption'),
                     dict(line_id=10,forecast_on='2028-05-15',amount='1000.00',reason='Synthetic assumption')])
    preview=cash.preview(scenario,r)
    assert preview['amounts_conserved'] and not preview['plan_persisted']
    assert preview['summary'][0]['unallocated']=='500.00'
    assert [x['incoming'] for x in preview['monthly']]==['0.00','2500.00','1000.00','0.00']
    assert not preview['closing_cash_computed'] and not preview['commercial_flows_added']
    for change in (dict(aging_digest='0'*64),dict(through='2029-04-01'),
                   dict(allocations=[dict(scenario['allocations'][0],amount='4000.01')]),
                   dict(allocations=[dict(scenario['allocations'][0],line_id=20)]),
                   dict(allocations=[scenario['allocations'][0]]*2),
                   dict(allocations=[dict(scenario['allocations'][0],forecast_on=AGING['as_of'])])):
        reject(lambda:cash.preview(dict(scenario,**change),r))
    reject(lambda:cash.preview(dict(scenario,allocations=[scenario['allocations'][0],dict(scenario['allocations'][1],amount='1500.01')]),r))
    for due,category in [('2028-03-31','due_today'),('2028-04-01','future_due')]:
        q=deepcopy(r);q['lines'][0].update(due_date=due,bucket='not_due');q['summary'][0]['bucket']='not_due'
        assert m.cash_exposure(AGING,q)['dated_maturities'][0]['category']==category
    q=deepcopy(r);q['lines'][0].update(due_date=None,bucket='unknown_due');q['summary'][0]['bucket']='unknown_due';q['coverage_complete']=False
    assert m.cash_exposure(AGING,q)['dated_maturities']==[]
    q=deepcopy(r);q['summary'][0]['residual_debit']='3999.99'
    reject(lambda:m.cash_exposure(AGING,q))
    for k,v in [('company_id',2),('fiscal_year_id',2),('as_of','2028-03-30'),('currency','EUR'),('recipe_only',False),('coverage_complete',False),('summary',[]),('book_balance',[]),('fiscal_year_start','2028-04-01')]:
        reject(lambda:m.check_aging(AGING,{**r,k:v}))
    for k,v in [('line_id',20),('party_id',8),('party_id',None),('auxiliary_code',None),('account_id',4),('account_code','4411'),('accounting_date','2028-04-01'),('debit','9999.99'),('credit','0.01'),('allocated','5999.99'),('residual','4000.01'),('bucket','1_30'),('eligibility','legacy_matching'),('due_date',None)]:
        b=deepcopy(r);b['lines'][0][k]=v;reject(lambda:m.check_aging(AGING,b))
    b=deepcopy(r);b['summary'][0]['residual_debit']='3999.99';reject(lambda:m.check_aging(AGING,b))
    b=deepcopy(r);b['book_balance'][0]['closing_debit']='3000.01';reject(lambda:m.check_aging(AGING,b))
    b=deepcopy(r);b['summary'].append(b['summary'][0]);reject(lambda:m.check_aging(AGING,b))
    # Check aging edges and distinct unknown/opposite-side balances.
    l=r['lines'][0];assert m.bucket_for({**l,'due_date':'2028-03-31'},'2028-03-31',1)=='not_due'
    for day,bucket in [('2028-03-30','1_30'),('2028-03-01','1_30'),('2028-02-29','31_60'),('2028-01-31','31_60'),('2028-01-30','61_90'),('2028-01-01','61_90'),('2027-12-31','over_90'),(None,'unknown_due')]:
        assert m.bucket_for({**l,'due_date':day},'2028-03-31',1)==bucket
    assert m.bucket_for(r['lines'][1],'2028-03-31',1)=='opposite_side'
    assert m.bucket_for(l,'2028-03-31',0)=='settled'
    assert m.bucket_for({**l,'eligibility':'legacy_matching'},'2028-03-31',1)=='blocked'
    # A balanced advance and debt are not considered matched merely because their net is zero.
    z=deepcopy(r);z['lines'][0].update(debit='7000.00',allocated='0.00',residual='7000.00');z['lines'][1].update(allocated='0.00',residual='7000.00');z['summary'][0]['residual_debit']='7000.00';z['summary'][1]['residual_credit']='7000.00';z['book_balance'][0]['closing_debit']='0.00'
    assert m.check_aging(AGING,z)==z
    # Explicit incomplete coverage for unvalidated auxiliary or missing due date.
    for kind in ('missing_or_unvalidated_party','unknown_due'):
        q=deepcopy(z);q['coverage_complete']=False
        if kind=='unknown_due':q['lines'][0].update(due_date=None,bucket='unknown_due');q['summary'][0]['bucket']='unknown_due'
        else:q['lines'][0].update(party_id=None,eligibility=kind,bucket='blocked');q['summary'][0].update(party_id=None,bucket='blocked')
        assert m.check_aging(AGING,q)==q
    # Batch contract reuses the strict single-action parser and refuses mixed scope.
    batch=lambda *ops:json.dumps({'operations':list(ops)})
    second={**SAMPLE,'request_id':'v5match_second','amount':'1.00'}
    assert m.parse_batch(batch(SAMPLE,second))==[SAMPLE,second]
    reject(lambda:m.parse_batch(batch(SAMPLE)))
    reject(lambda:m.parse_batch(batch(SAMPLE,SAMPLE)))
    reject(lambda:m.parse_batch(batch(SAMPLE,{**second,'company_id':2})))
    reject(lambda:m.parse_batch(batch(SAMPLE,{**second,'effective_on':'2028-02-19'})))
    reject(lambda:m.parse_batch(batch(SAMPLE,unmatch)))
    reject(lambda:m.parse_batch(batch(SAMPLE,{**second,'amount':'0.00'})))
    reject(lambda:m.parse_batch(batch(*[{**SAMPLE,'request_id':f'v5match_{i}'} for i in range(11)])))
    reject(lambda:m.parse_batch(batch(AGING,{**AGING,'company_id':2})))
    reject(lambda:m.parse_batch(batch(unmatch,{**unmatch,'request_id':'v5match_undo2'})))
    da={'action':'decide','company_id':1,'request_id':'v5match_first','decision':'approve','reason':'Review'}
    db={**da,'request_id':'v5match_second'}
    assert m.parse_batch(batch(da,db))==[da,db]
    reject(lambda:m.parse_batch(batch(da,{**db,'decision':'reject'})))
    reject(lambda:m.execute_batch(batch(SAMPLE,second),{}))
    # Independent before/after proof: no unrelated line or ledger change.
    before=report();after=deepcopy(before)
    for row in after['lines']:
        row['allocated']='6500.00'
        row['residual']='3500.00' if row['debit']!='0.00' else '500.00'
    after['summary'][0]['residual_debit']='3500.00'
    after['summary'][1]['residual_credit']='500.00'
    decision=dict(request_id='v5match_transition',company_id=before['company_id'],
        fiscal_year_id=before['fiscal_year_id'],effective_on=before['as_of'],kind='match',
        state='approved',amount='500.00',account_id=3,party_id=7,debit_line_id=10,credit_line_id=20)
    assert m.verify_decision_transition(before,after,[decision])['lines_changed']==2
    assert m.verify_decision_transition(after,before,[dict(decision,kind='unmatch')])['residual_transition_verified']
    reject(lambda:m.verify_decision_transition(before,after,[dict(decision,amount='499.99')]))
    reject(lambda:m.verify_decision_transition(before,after,[dict(decision,state='rejected')]))
    assert m.verify_decision_transition(before,before,[dict(decision,state='rejected')])['lines_changed']==0
    # Independent integer-cent residual scenario; cancellation is dated, not deletion.
    allocs=[('2028-02-20',600000,None),('2028-02-25',300000,'2028-03-01')]
    def active(cut):return sum(v for start,v,end in allocs if start<=cut and (end is None or end>cut))
    assert [1000000-active(cut) for cut in ('2028-02-19','2028-02-20','2028-02-28','2028-03-01')]==[1000000,400000,100000,400000]
    sql=(ROOT/'integrations/neutral/v5_matching/01_INSTALL_RECETTE.sql').read_text()
    for marker in ('CREATE TABLE cloud4.match_request','CREATE TABLE cloud4.match_decision','cloud4.lock_company(p_company)','cloud4.match_active','cloud4.require_open','used_debit+p_amount>v.debit','used_credit+p_amount>v.credit','m.author_id=who','FOREIGN KEY(company_id,debit_line_id)','FOREIGN KEY(company_id,credit_line_id)','FOREIGN KEY(company_id,party_id)','v5_match_immutable','v5_decision_immutable','cloud4.ledger_report','REVOKE ALL ON TABLE','GRANT EXECUTE ON FUNCTION','u.effective_on<=p_asof','Auxiliary balances do not reconcile'):
        assert marker in sql,marker
    assert not any(x in sql for x in ('DROP TABLE','DELETE FROM accounting.','UPDATE accounting.','INSERT INTO accounting.','EXECUTE format'))
    print(f'PASS offline: {n} invalid inputs/readbacks/targets rejected; age boundaries, exact residual, symmetry, net-zero without matching and static SQL contract checked.')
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
        org=one(c,"INSERT INTO core.organization(code,name) VALUES('V5_MATCH_RECIPE','Synthetic matching') RETURNING id")
        co=one(c,"INSERT INTO core.company(organization_id,code,legal_name) VALUES(%s,'V5_MATCH_A','Synthetic A') RETURNING id",(org,))
        other=one(c,"INSERT INTO core.company(organization_id,code,legal_name) VALUES(%s,'V5_MATCH_B','Synthetic B') RETURNING id",(org,))
        for name,roles,company,active in [('author',('analyst','reviewer'),co,True),('reviewer',('reviewer',),co,True),('peer',('analyst',),co,True),('director',('director',),co,True),('outside',('analyst',),other,True),('inactive',('analyst',),co,False),('nogrant',('analyst',),co,True)]:
            login='v5match_'+name
            c.execute(sql.SQL('CREATE ROLE {} LOGIN PASSWORD {} NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS').format(sql.Identifier(login),sql.Literal(password)))
            c.execute(sql.SQL('GRANT diavifin_cloud4_operator,diavifin_v5_ledger_reader TO {}').format(sql.Identifier(login)))
            if name!='nogrant':c.execute(sql.SQL('GRANT diavifin_v5_matching_operator TO {}').format(sql.Identifier(login)))
            uid=one(c,'INSERT INTO core.app_user(external_subject,email,display_name,active) VALUES(%s,%s,%s,%s) RETURNING id',(login,login+'@example.invalid',login,active))
            c.execute('INSERT INTO cloud4.login_scope(login_name,user_id) VALUES(%s,%s)',(login,uid))
            for role in roles:
                c.execute('INSERT INTO core.organization_member(organization_id,user_id,role_code) VALUES(%s,%s,%s)',(org,uid,role))
                c.execute('INSERT INTO core.company_access(organization_id,company_id,user_id,role_code) VALUES(%s,%s,%s,%s)',(org,company,uid,role))
        fy=one(c,"INSERT INTO core.fiscal_year(company_id,label,start_date,end_date) VALUES(%s,'2028','2028-01-01','2028-12-31') RETURNING id",(co,))
        jan=one(c,"INSERT INTO core.period(company_id,fiscal_year_id,label,period_type,start_date,end_date) VALUES(%s,%s,'Jan','month','2028-01-01','2028-01-31') RETURNING id",(co,fy))
        feb=one(c,"INSERT INTO core.period(company_id,fiscal_year_id,label,period_type,start_date,end_date) VALUES(%s,%s,'Feb','month','2028-02-01','2028-02-29') RETURNING id",(co,fy))
        mar=one(c,"INSERT INTO core.period(company_id,fiscal_year_id,label,period_type,start_date,end_date) VALUES(%s,%s,'Mar','month','2028-03-01','2028-03-31') RETURNING id",(co,fy))
        j=one(c,"INSERT INTO accounting.journal(company_id,code,name,journal_type,validation_status) VALUES(%s,'OD','General','general','validated') RETURNING id",(co,))
        ac=one(c,"INSERT INTO accounting.account(company_id,code,name,account_class,nature,auxiliary_type,validation_status) VALUES(%s,'3421','Customers','3','asset','customer','validated') RETURNING id",(co,))
        sp=one(c,"INSERT INTO accounting.account(company_id,code,name,account_class,nature,auxiliary_type,validation_status) VALUES(%s,'4411','Suppliers','4','liability','supplier','validated') RETURNING id",(co,))
        bank=one(c,"INSERT INTO accounting.account(company_id,code,name,account_class,nature,validation_status) VALUES(%s,'5141','Bank','5','asset','validated') RETURNING id",(co,))
        for code,account,customer,supplier in [('C01',ac,True,False),('C02',ac,True,False),('C03',ac,True,False),('S01',sp,False,True)]:
            one(c,"INSERT INTO operations.party(company_id,code,legal_name,is_customer,is_supplier,account_id,validation_status) VALUES(%s,%s,%s,%s,%s,%s,'validated') RETURNING id",(co,code,code,customer,supplier,account))
        def line(name,period,day,account,aux,debit,credit,due=None,legacy=None):
            entry=one(c,"INSERT INTO accounting.journal_entry(company_id,journal_id,period_id,entry_number,accounting_date,label,validation_status) VALUES(%s,%s,%s,%s,%s,%s,'validated') RETURNING id",(co,j,period,name,day,name))
            lid=one(c,"INSERT INTO accounting.journal_line(company_id,entry_id,line_number,account_id,auxiliary_code,label,debit,credit,due_date,matching_code,validation_status) VALUES(%s,%s,1,%s,%s,%s,%s,%s,%s,%s,'validated') RETURNING id",(co,entry,account,aux,name,debit,credit,due,legacy))
            c.execute("INSERT INTO accounting.journal_line(company_id,entry_id,line_number,account_id,label,debit,credit,validation_status) VALUES(%s,%s,2,%s,'Counterpart',%s,%s,'validated')",(co,entry,bank,credit,debit))
            c.execute("UPDATE accounting.journal_entry SET posting_state='posted' WHERE id=%s",(entry,))
            return lid
        d1=line('invoice1',jan,'2028-01-15',ac,'C01',10000,0,'2028-02-15')
        d2=line('invoice2',feb,'2028-02-01',ac,'C01',3000,0,'2028-03-15')
        cr=line('payment',feb,'2028-02-20',ac,'C01',0,12000)
        wrong=line('otherparty',feb,'2028-02-20',ac,'C02',0,10000)
        missing=line('missing',feb,'2028-02-21',ac,None,100,0)
        legacy=line('legacy',feb,'2028-02-22',ac,'C01',0,100,legacy='OLD')
        supcr=line('supplierinvoice',feb,'2028-02-01',sp,'S01',0,5000,'2028-03-01')
        supd=line('supplierpayment',feb,'2028-02-21',sp,'S01',2000,0)
        bd1=line('batch_invoice1',feb,'2028-02-01',ac,'C03',6000,0,'2028-03-01')
        bd2=line('batch_invoice2',feb,'2028-02-02',ac,'C03',4000,0,'2028-03-02')
        bc=line('batch_payment',feb,'2028-02-20',ac,'C03',0,10000)
    def login(name):return psycopg.connect(**{**admin,'user':'v5match_'+name,'password':password})
    def env(name):return {'DIAVIFIN_DB_MODE':'sqlite','DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST':'1','DIAVIFIN_CLOUD4_DATABASE_URL':URL.create('postgresql+psycopg',username='v5match_'+name,password=password,host='127.0.0.1',port=port,database=db).render_as_string(hide_password=False)}
    def run(a,user='author'):return m.execute(json.dumps(a),env(user))
    def obj(req,d=d1,c=cr,amt='6000.00',on='2028-02-25',**kw):return {'action':'match','company_id':co,'request_id':'v5match_'+req,'debit_line_id':d,'credit_line_id':c,'amount':amt,'effective_on':on,'reason':'Synthetic match',**kw}
    def decision(req,decision='approve',user='reviewer'):return run({'action':'decide','company_id':co,'request_id':'v5match_'+req,'decision':decision,'reason':'Synthetic review'},user)
    def undo(req,original,on='2028-03-01'):return run({'action':'unmatch','company_id':co,'request_id':'v5match_'+req,'original_request_id':'v5match_'+original,'effective_on':on,'reason':'Synthetic undo'})
    def aging(cut):return run({'action':'aging','company_id':co,'fiscal_year_id':fy,'as_of':cut},'reviewer')
    def by(cut):return {l['line_id']:l for l in aging(cut)['lines']}
    def denied(f):
        try:f()
        except DBAPIError as e:assert e.orig.sqlstate in ('42501','55000','22023','23505','23514','40001','P0001'),e.orig.sqlstate;return
        except psycopg.Error as e:assert e.sqlstate in ('42501','55000','22023','23505','23514','40001','P0001'),e.sqlstate;return
        except ValueError:return
        raise AssertionError('Forbidden operation accepted')
    for user in ('reviewer','director','outside','inactive','nogrant'):denied(lambda:run(obj('denied'),user))
    for a in (obj('wrong',c=wrong),obj('missing',d=missing),obj('legacy',c=legacy),obj('swap',d=cr,c=d1),obj('excess',amt='10000.01'),obj('tooearly',on='2028-02-19'),obj('crossaccount',c=supcr)):
        denied(lambda:run(a))
    denied(lambda:run({**obj('otherco'),'company_id':other},'outside'))
    first=obj('first');assert run(first)['state']=='submitted';assert run(first)['replayed']
    denied(lambda:run({**first,'amount':'6000.01'}));denied(lambda:run(first,'peer'));denied(lambda:decision('first',user='author'))
    assert by('2028-02-25')[d1]['residual']=='10000.00'
    assert decision('first')['state']=='approved';assert by('2028-02-25')[d1]['residual']=='4000.00'
    assert by('2028-02-24')[d1]['residual']=='10000.00'
    denied(lambda:decision('first'));denied(lambda:run(obj('backdate',amt='1.00',on='2028-02-24')))
    # Two pending requests compete for the same remaining debit amount. At most one can be approved.
    assert run(obj('race1',amt='4000.00'))['state']=='submitted';assert run(obj('race2',amt='4000.00'))['state']=='submitted'
    gate=Barrier(2)
    def approve_race(req):
        gate.wait(timeout=10)
        try:return decision(req)['state']
        except DBAPIError as e:
            assert e.orig.sqlstate in ('23514','40001');return 'blocked'
    with ThreadPoolExecutor(2) as pool:out=list(pool.map(approve_race,('race1','race2')))
    assert sorted(out)==['approved','blocked'];winner=('race1','race2')[out.index('approved')];loser=('race1','race2')[out.index('blocked')]
    assert decision(loser,'reject')['state']=='rejected'
    assert by('2028-02-28')[d1]['residual']=='0.00'
    assert run(obj('second_invoice',d=d2,amt='2000.00',on='2028-02-26'))['state']=='submitted';decision('second_invoice')
    before=by('2028-02-28');assert before[d2]['residual']=='1000.00' and before[cr]['residual']=='0.00'
    assert run(obj('supplier',d=supd,c=supcr,amt='2000.00',on='2028-02-26'))['state']=='submitted';decision('supplier')
    assert by('2028-02-28')[supcr]['residual']=='3000.00'
    assert undo('undo1',winner)['state']=='submitted';assert by('2028-03-01')[d1]['residual']=='0.00'
    decision('undo1');assert by('2028-03-01')[d1]['residual']=='4000.00';assert by('2028-02-28')[d1]['residual']=='0.00'
    denied(lambda:undo('undo2',winner));denied(lambda:undo('undo_unmatch','undo1'))
    exposure=m.execute(json.dumps(dict(action='aging',company_id=co,fiscal_year_id=fy,as_of='2028-03-31')),env('reviewer'),include_cash_exposure=True)
    assert exposure['cash_exposure']['source_residuals_conserved'] and not exposure['cash_exposure']['cash_flows_generated']
    assert any(x['direction']=='outgoing' and x['residual_amount']=='3000.00' for x in exposure['cash_exposure']['dated_maturities'])
    from backend import normalized_cash_plan as cash
    scenario=dict(aging=dict(action='aging',company_id=co,fiscal_year_id=fy,as_of='2028-03-31'),
        aging_digest=cash.digest(exposure['aging']),through='2028-05-31',
        allocations=[dict(line_id=supcr,forecast_on='2028-04-15',amount='2000.00',reason='Synthetic supplier forecast')])
    projected=cash.execute(json.dumps(scenario),env('reviewer'))
    assert projected['monthly'][1]['outgoing']=='2000.00' and projected['monthly'][1]['net_variation']=='-2000.00'
    assert not projected['write_authorized'] and projected['amounts_conserved']
    assert next(x for x in projected['remaining'] if x['line_id']==supcr)['unallocated']=='1000.00'
    r=aging('2028-03-31');assert not r['coverage_complete'];a={l['line_id']:l for l in r['lines']};assert a[missing]['eligibility']=='missing_or_unvalidated_party' and a[legacy]['eligibility']=='legacy_matching'
    with login('author') as c:
        denied(lambda:one(c,'SELECT count(*) FROM cloud4.match_request'));c.rollback()
    with psycopg.connect(**admin) as c:
        denied(lambda:c.execute("UPDATE cloud4.match_request SET reason='changed' WHERE company_id=%s",(co,)));c.rollback()
        denied(lambda:c.execute("DELETE FROM cloud4.match_decision WHERE company_id=%s",(co,)));c.rollback()
        assert one(c,'SELECT debit FROM accounting.journal_line WHERE id=%s',(d1,))==Decimal('10000.0000')
        assert one(c,'SELECT matching_code FROM accounting.journal_line WHERE id=%s',(d1,)) is None
    # Atomic multi-invoice batch: invalid second submission rolls back first.
    def batch_run(ops,user='author',**kw):
        return m.execute_batch(json.dumps({'operations':ops}),env(user),**kw)
    def decision_obj(req,decision='approve'):
        return dict(action='decide',company_id=co,request_id='v5match_'+req,decision=decision,reason='Synthetic batch review')
    def inspect(req):
        return run(dict(action='inspect',company_id=co,request_id='v5match_'+req))
    a1=obj('batch1',d=bd1,c=bc,amt='6000.00')
    a2=obj('batch2',d=bd2,c=bc,amt='4000.00')
    denied(lambda:batch_run([a1,{**a2,'credit_line_id':wrong}]))
    denied(lambda:inspect('batch1'))
    result=batch_run([a1,a2])
    assert result['operation_count']==2 and all(x['state']=='submitted' and not x['replayed'] for x in result['receipts'])
    assert all(x['replayed'] for x in batch_run([a1,a2])['receipts'])
    assert by('2028-02-25')[bc]['residual']=='10000.00'
    denied(lambda:batch_run([decision_obj('batch1'),decision_obj('nonexistent')],'reviewer'))
    assert inspect('batch1')['state']=='submitted'
    assert by('2028-02-25')[bd1]['residual']=='6000.00'
    checked=batch_run([decision_obj('batch1'),decision_obj('batch2')],'reviewer',verify_aging=True)
    assert all(x['state']=='approved' for x in checked['receipts'])
    assert checked['aging_transition']['lines_changed']==3 and checked['aging_transition']['book_balance_unchanged']
    assert all(by('2028-02-25')[i]['residual']=='0.00' for i in (bd1,bd2,bc))
    def undo_obj(req,original):
        return dict(action='unmatch',company_id=co,request_id='v5match_'+req,
            original_request_id='v5match_'+original,effective_on='2028-03-01',reason='Synthetic batch undo')
    assert all(x['state']=='submitted' for x in batch_run([undo_obj('batchundo1','batch1'),undo_obj('batchundo2','batch2')])['receipts'])
    checked=batch_run([decision_obj('batchundo1'),decision_obj('batchundo2')],'reviewer',verify_aging=True)
    assert all(x['state']=='approved' for x in checked['receipts'])
    assert checked['aging_transition']['lines_changed']==3 and checked['aging_transition']['residual_transition_verified']
    assert by('2028-02-29')[bc]['residual']=='0.00' and by('2028-03-01')[bc]['residual']=='10000.00'
    # Two individually eligible pending requests exceed the same line together.
    over1=obj('over1',d=bd1,c=bc,amt='4000.00',on='2028-03-01')
    over2=obj('over2',d=bd1,c=bc,amt='3000.00',on='2028-03-01')
    batch_run([over1,over2])
    denied(lambda:batch_run([decision_obj('over1'),decision_obj('over2')],'reviewer'))
    assert all(inspect(x)['state']=='submitted' for x in ('over1','over2'))
    assert by('2028-03-01')[bd1]['residual']=='6000.00'
    batch_run([decision_obj('over1','reject'),decision_obj('over2','reject')],'reviewer')
    # Closing the event period prevents approval, but retains the pending request for rejection.
    assert run(obj('close_pending',amt='1.00',on='2028-03-02'))['state']=='submitted'
    with login('director') as c:one(c,'SELECT cloud4.close_period(%s,%s,%s)',(co,mar,'Synthetic closure'))
    denied(lambda:decision('close_pending'));assert decision('close_pending','reject')['state']=='rejected'
    print('PASS physical: isolated partial/full matching, split, supplier, review, race, unmatch, aging history, company scope, immutability and closure.')

if __name__=='__main__':
    offline()
    if '--postgres' in sys.argv:postgres()
