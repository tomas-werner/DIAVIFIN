"""Result closing and allocation contract; optional disposable PostgreSQL recipe."""
from copy import deepcopy
from pathlib import Path
import json, os, secrets, sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from backend import normalized_result as m
from backend import normalized_statements as st
from test_normalized_statements_v5alpha import sample


def line(aid,code,n):
    return dict(account_id=aid,account_code=code,account_version=1,debit=m.money(max(n,0)),credit=m.money(max(-n,0)))


def close_fixture():
    a,source=sample()
    payload=dict(kind='close',fiscal_year_id=a['fiscal_year_id'],journal_id=12,accounting_date=a['end_date'],result_account_id=15,opening_request_id=None,destinations=[],mapping_version=a['mapping_version'],evidence_ref=a['preclosing_evidence'],distribution_evidence=None)
    lines=[line(x['account_id'],x['account_code'],m.ledger.cents(x['closing_credit'])-m.ledger.cents(x['closing_debit'])) for x in source['ledger']['balance'] if x['account_code'][0] in '67' and x['closing_debit']!=x['closing_credit']]
    lines.append(line(15,'1191',-3400000));r=dict(recipe_only=True,company_id=1,payload=payload,period_id=23,journal_version=1,result_amount='34000.00',lines=lines,source=source)
    return payload,r


def alloc_fixture(loss=False):
    result=-3400000 if loss else 3400000
    items=[(16,'1169',3400000)] if loss else [(16,'1140',400000),(17,'1161',2000000),(18,'4465',1000000)]
    p=dict(kind='allocate',fiscal_year_id=2026,journal_id=13,accounting_date='2026-01-20',result_account_id=15,opening_request_id='v5open_sample',destinations=[dict(account_id=i,amount=m.money(n)) for i,_,n in items],mapping_version=None,evidence_ref='Synthetic signed decision',distribution_evidence=None if loss else 'Synthetic reviewed distributability evidence')
    r=dict(recipe_only=True,company_id=1,payload=p,period_id=24,journal_version=1,result_amount=m.money(result),lines=[line(15,'1199' if loss else '1191',result)]+[line(i,c,n if loss else -n) for i,c,n in items],source=dict(source_year_id=2025,opening_request_id=p['opening_request_id'],opening_entry_id=45,closing_result_request_id='v5result_closing',result_account_id=15,result_amount=m.money(result)))
    return p,r


def modified_close(extra):
    p,r=close_fixture();s=r['source'];detail=s['ledger']['ledger']
    # Add an extra expense against cash; rederive all six columns and running balances.
    for lid,aid,n,ln in [(1001,7,extra,1),(1002,5,-extra,2)]:
        template=next(x for x in detail if x['account_id']==aid)
        detail.append({**template,'entry_id':999,'line_id':lid,'line_number':ln,'entry_number':'OD999','debit':m.money(max(n,0)),'credit':m.money(max(-n,0))})
    detail.sort(key=lambda x:(x['account_code'],x['account_id'],x['accounting_date'],x['entry_id'],x['line_number']))
    for b in s['ledger']['balance']:
        d=c=0
        for x in detail:
            if x['account_id']!=b['account_id']:continue
            d+=m.ledger.cents(x['debit']);c+=m.ledger.cents(x['credit']);x['running_balance']=m.money(d-c)
        b.update(movement_debit=m.money(d),movement_credit=m.money(c),closing_debit=m.money(max(d-c,0)),closing_credit=m.money(max(c-d,0)))
    result=3400000-extra;p['result_account_id']=15 if result else None
    r['result_amount']=m.money(result);r['lines']=[line(x['account_id'],x['account_code'],m.ledger.cents(x['closing_credit'])-m.ledger.cents(x['closing_debit'])) for x in s['ledger']['balance'] if x['account_code'][0] in '67' and x['closing_debit']!=x['closing_credit']]
    if result:r['lines'].append(line(15,'1191' if result>0 else '1199',-result))
    return p,r


def offline():
    n=0
    def reject(f):
        nonlocal n
        try:f()
        except (ValueError,TypeError,KeyError,ArithmeticError):n+=1;return
        raise AssertionError('Invalid result contract accepted')
    p,r=close_fixture();a=dict(action='request',company_id=1,request_id='v5result_test',payload=p)
    assert m.parse(json.dumps(a))==a and m.check_plan(1,p,r)==r
    assert sum(m.ledger.cents(x['debit']) for x in r['lines'])==8000000
    assert sum(m.ledger.cents(x['credit']) for x in r['lines'])==8000000
    for extra in (3400000,4400000):
        p2,r2=modified_close(extra);assert m.check_plan(1,p2,r2)==r2
    p2,r2=modified_close(3400000);p2['result_account_id']=15;reject(lambda:m.check_plan(1,p2,r2))
    for k,v in [('company_id',True),('company_id',0),('request_id','bad'),('request_id','v5result_'+'x'*71),('action','delete'),('action',[]),('unknown',1)]:reject(lambda:m.parse(json.dumps({**a,k:v})))
    for k,v in [('kind','post'),('fiscal_year_id',True),('journal_id',0),('accounting_date','2025-02-30'),('result_account_id','15'),('result_account_id',False),('opening_request_id','v5open_a'),('mapping_version',True),('mapping_version',0),('destinations',[{}]),('evidence_ref',' '),('evidence_ref','a\n'),('evidence_ref','x'*501),('distribution_evidence','not allowed'),('unexpected',1)]:reject(lambda:m.check_payload({**p,k:v}))
    for k,v in [('recipe_only',False),('company_id',True),('company_id',2),('period_id',0),('journal_version',True),('result_amount','34000.01'),('result_amount',34000),('result_amount','-34000.00'),('lines',[]),('lines',r['lines'][:1]),('lines',r['lines']+[r['lines'][0]]),('source',{}),('unknown',1)]:reject(lambda:m.check_plan(1,p,{**r,k:v}))
    for k,v in [('account_id',False),('account_id',999),('account_code','7111'),('account_version',0),('debit','0.001'),('debit',1),('credit','-1.00'),('credit','1.00'),('unknown',True)]:
        z=deepcopy(r);z['lines'][0][k]=v;reject(lambda:m.check_plan(1,p,z))
    z=deepcopy(r);z['lines'][-1]['account_code']='1199';reject(lambda:m.check_plan(1,p,z))
    z=deepcopy(r);z['lines'][-1]['account_code']='1111';reject(lambda:m.check_plan(1,p,z))
    z=deepcopy(r);z['source']['mappings'].pop();reject(lambda:m.check_plan(1,p,z))
    for loss in (False,True):
        q,t=alloc_fixture(loss);assert m.check_plan(1,q,t)==t
        for k,v in [('opening_request_id','bad'),('opening_request_id',None),('result_account_id',None),('mapping_version',1),('destinations',[]),('destinations',[q['destinations'][0]]*2),('destinations',[{'account_id':15,'amount':'1.00'}]),('destinations',[{'account_id':16,'amount':'0.00'}]),('destinations',[{'account_id':16,'amount':'-1.00'}]),('destinations',[{'account_id':16,'amount':1}]),('destinations',[{'account_id':16,'amount':'1.001'}])]:reject(lambda:m.check_payload({**q,k:v}))
        for k,v in [('source_year_id',2026),('opening_request_id','v5open_other'),('opening_entry_id',0),('closing_result_request_id','bad'),('result_account_id',99),('result_amount','0.00')]:reject(lambda:m.check_plan(1,q,{**t,'source':{**t['source'],k:v}}))
        z=deepcopy(t);z['lines'][1]['account_code']='5141';reject(lambda:m.check_plan(1,q,z))
        z=deepcopy(t);z['lines'][0]['account_code']='1191' if loss else '1199';reject(lambda:m.check_plan(1,q,z))
        z=deepcopy(q);z['destinations'][0]['amount']='1.00';reject(lambda:m.check_plan(1,z,{**t,'payload':z}))
        if not loss:
            z={**q,'distribution_evidence':None};reject(lambda:m.check_plan(1,z,{**t,'payload':z}))
    receipt=dict(recipe_only=True,company_id=1,request_id=a['request_id'],author_id=7,submitted_at='2025-12-31T12:00:00+00:00',plan=r,state='submitted',reviewer_id=None,decision_reason=None,decided_at=None,entry_id=None)
    assert m.check_receipt(a,receipt)==receipt
    for k,v in [('state','posted'),('reviewer_id',8),('entry_id',5),('decided_at','now'),('company_id',2),('author_id',0),('request_id','v5result_other')]:reject(lambda:m.check_receipt(a,{**receipt,k:v}))
    for decision,state,eid in [('approve','approved',42),('reject','rejected',None)]:
        arg=dict(action='decide',company_id=1,request_id=a['request_id'],decision=decision,reason='Reviewed')
        rr={**receipt,'state':state,'reviewer_id':8,'decision_reason':'Reviewed','decided_at':'2026-01-01','entry_id':eid}
        assert m.check_receipt(arg,rr)==rr
        reject(lambda:m.check_receipt(arg,{**rr,'reviewer_id':7}));reject(lambda:m.check_receipt(arg,{**rr,'entry_id':None if eid else 42}));reject(lambda:m.check_receipt(arg,{**rr,'decision_reason':'other'}))
    reject(lambda:m.parse('{"action":"preview","action":"inspect"}'));reject(lambda:m.parse(' '*64001));reject(lambda:m.execute(json.dumps(a),{}))
    sql=(ROOT/'integrations/neutral/v5_result/01_INSTALL_RECETTE.sql').read_text()
    for marker in ('CREATE TABLE cloud4.result_request','CREATE TABLE cloud4.result_decision','v5_result_one_approval','cloud4.lock_company','cloud4.closing_preview','cloud4.statement_source','cloud4.opening_decision','actual IS DISTINCT FROM q.plan','q.author_id=who','Result entry readback failed','Result closing balance check failed','Allocation balance check failed','v5_result_entry_guard','v5_result_month_guard','Distribution requires reviewed evidence','FOREIGN KEY(company_id,opening_request_id)','REVOKE ALL ON FUNCTION'):
        assert marker in sql,marker
    assert 'DROP TABLE' not in sql and 'DELETE FROM accounting.' not in sql and sql.rstrip().endswith('COMMIT;')
    print(f'PASS offline: {n} invalid result contracts rejected; profit/loss allocation, exact CPC reconciliation, dual control and SQL static contract checked.')
    return n


def postgres():
    import psycopg
    from psycopg import sql
    from psycopg.types.json import Jsonb
    assert os.environ.get('DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST')=='1' and os.environ.get('PGHOST')=='127.0.0.1' and os.environ.get('PGDATABASE')=='diavifin_test_normalized_cloud4'
    admin=dict(host='127.0.0.1',port=int(os.environ['PGPORT']),dbname=os.environ['PGDATABASE'],user=os.environ['PGUSER'],password=os.environ['PGPASSWORD']);password=secrets.token_hex(24)
    def one(c,q,args=()):return c.execute(q,args).fetchone()[0]
    with psycopg.connect(**admin) as c:
        org=one(c,"INSERT INTO core.organization(code,name) VALUES('V5_RES_RECIPE','Synthetic result') RETURNING id")
        co=one(c,"INSERT INTO core.company(organization_id,code,legal_name) VALUES(%s,'V5_RES_A','Synthetic A') RETURNING id",(org,));other=one(c,"INSERT INTO core.company(organization_id,code,legal_name) VALUES(%s,'V5_RES_B','Synthetic B') RETURNING id",(org,))
        for name,roles,company in [('author',('analyst','director'),co),('director',('director',),co),('outside',('director',),other)]:
            login='v5res_'+name;c.execute(sql.SQL('CREATE ROLE {} LOGIN PASSWORD {} NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS').format(sql.Identifier(login),sql.Literal(password)))
            for role in ('diavifin_cloud4_operator','diavifin_v5_result_operator','diavifin_v5_close_operator','diavifin_v5_opening_operator','diavifin_v5_statement_reader'):
                c.execute(sql.SQL('GRANT {} TO {}').format(sql.Identifier(role),sql.Identifier(login)))
            uid=one(c,'INSERT INTO core.app_user(external_subject,email,display_name) VALUES(%s,%s,%s) RETURNING id',(login,login+'@example.invalid',login));c.execute('INSERT INTO cloud4.login_scope(login_name,user_id) VALUES(%s,%s)',(login,uid))
            for role in roles:
                c.execute('INSERT INTO core.organization_member(organization_id,user_id,role_code) VALUES(%s,%s,%s)',(org,uid,role));c.execute('INSERT INTO core.company_access(organization_id,company_id,user_id,role_code) VALUES(%s,%s,%s,%s)',(org,company,uid,role))
        fy=one(c,"INSERT INTO core.fiscal_year(company_id,label,start_date,end_date) VALUES(%s,'Short 2023','2023-12-01','2023-12-31') RETURNING id",(co,));nxt=one(c,"INSERT INTO core.fiscal_year(company_id,label,start_date,end_date) VALUES(%s,'Short 2024','2024-01-01','2024-01-31') RETURNING id",(co,))
        dec=one(c,"INSERT INTO core.period(company_id,fiscal_year_id,label,period_type,start_date,end_date) VALUES(%s,%s,'Dec','month','2023-12-01','2023-12-31') RETURNING id",(co,fy));jan=one(c,"INSERT INTO core.period(company_id,fiscal_year_id,label,period_type,start_date,end_date) VALUES(%s,%s,'Jan','month','2024-01-01','2024-01-31') RETURNING id",(co,nxt))
        journals={code:one(c,"INSERT INTO accounting.journal(company_id,code,name,journal_type,validation_status) VALUES(%s,%s,%s,%s,'validated') RETURNING id",(co,code,code,typ)) for code,typ in [('OD','general'),('AN','opening'),('RCL','result_closing'),('RAF','result_allocation')]}
        ids={}
        for code,nature,key in [('1111','equity','EQUITY_BASE'),('5161','asset','CASH_A'),('7121','income','PROD_SALES'),('6171','expense','PERSONNEL'),('1191','equity',None),('1140','equity',None),('1161','equity',None),('4465','liability',None)]:
            aid=one(c,"INSERT INTO accounting.account(company_id,code,name,account_class,nature,validation_status) VALUES(%s,%s,%s,%s,%s,'validated') RETURNING id",(co,code,code,code[0],nature));ids[code]=aid
            if key:
                spec=st.BUCKETS[key];c.execute("INSERT INTO accounting.mapping_rule(company_id,account_id,statement_type,line_code,sign_multiplier,mapping_version,valid_from,validation_status) VALUES(%s,%s,%s,%s,%s,1,'2023-01-01','validated')",(co,aid,spec[1],key,spec[3]))
        for i,(d,cr,amt) in enumerate([('5161','1111',100),('5161','7121',60),('6171','5161',20)],1):
            e=one(c,"INSERT INTO accounting.journal_entry(company_id,journal_id,period_id,entry_number,accounting_date,label,validation_status) VALUES(%s,%s,%s,%s,'2023-12-05','Synthetic','submitted') RETURNING id",(co,journals['OD'],dec,'OD'+str(i)))
            for k,code,deb,cre in [(1,d,amt,0),(2,cr,0,amt)]:c.execute("INSERT INTO accounting.journal_line(company_id,entry_id,line_number,account_id,label,debit,credit,validation_status) VALUES(%s,%s,%s,%s,'Synthetic',%s,%s,'validated')",(co,e,k,ids[code],deb,cre))
            c.execute("UPDATE accounting.journal_entry SET posting_state='posted',validation_status='validated' WHERE id=%s",(e,))
    def query(name,q,args=()):
        with psycopg.connect(**{**admin,'user':'v5res_'+name,'password':password}) as c:return one(c,q,args)
    def deny(name,q,args=()):
        try:query(name,q,args)
        except psycopg.Error:return
        raise AssertionError('Unexpected workflow or permission success')
    req='SELECT cloud4.request_result(%s,%s,%s)';decision='SELECT cloud4.decide_result(%s,%s,%s,%s)';prev='SELECT cloud4.result_preview(%s,%s)'
    payload=dict(kind='close',fiscal_year_id=fy,journal_id=journals['RCL'],accounting_date='2023-12-31',result_account_id=ids['1191'],opening_request_id=None,destinations=[],mapping_version=1,evidence_ref='Synthetic reviewed inventory',distribution_evidence=None)
    plan=query('author',prev,(co,Jsonb(payload)));m.check_plan(co,payload,plan);assert plan['result_amount']=='40.00'
    deny('outside',prev,(co,Jsonb(payload)));deny('author',prev,(co,Jsonb({**payload,'result_account_id':ids['1111']})))
    # Closing the last month while result accounts are nonzero must fail.
    query('author','SELECT cloud4.request_closing(%s,%s,%s,%s,%s,%s)',(co,'v5close_before_result',fy,dec,'Closing','Evidence'))
    deny('director','SELECT cloud4.decide_closing(%s,%s,%s,%s)',(co,'v5close_before_result','approve','Reviewed'))
    query('director','SELECT cloud4.decide_closing(%s,%s,%s,%s)',(co,'v5close_before_result','reject','Needs result transfer'))
    args=(co,'v5result_reject',Jsonb(payload));r=query('author',req,args);assert query('author',req,args)==r
    deny('author',decision,(co,'v5result_reject','approve','Self'));deny('author',req,(co,'v5result_duplicate',Jsonb(payload)))
    assert query('director',decision,(co,'v5result_reject','reject','Review again'))['state']=='rejected'
    query('author',req,(co,'v5result_close',Jsonb(payload)));closed=query('director',decision,(co,'v5result_close','approve','Reviewed'))
    assert closed['state']=='approved' and closed['plan']['result_amount']=='40.00';m.check_receipt(dict(action='decide',company_id=co,request_id='v5result_close',decision='approve',reason='Reviewed'),closed)
    deny('director',decision,(co,'v5result_close','approve','Again'));deny('author',prev,(co,Jsonb(payload)))
    generic='SELECT cloud4.submit(%s,%s,%s,%s,%s,%s,%s,%s)'
    manual=Jsonb([{'account_id':ids['5161'],'label':'D','debit':1,'credit':0},{'account_id':ids['1111'],'label':'C','debit':0,'credit':1}])
    deny('author',generic,(co,'late_result',journals['OD'],dec,'2023-12-31','OD99','Late',manual))
    for period,key in [(dec,'v5close_result_month'),(None,'v5close_result_year')]:
        query('author','SELECT cloud4.request_closing(%s,%s,%s,%s,%s,%s)',(co,key,fy,period,'Synthetic closing','Evidence'))
        query('director','SELECT cloud4.decide_closing(%s,%s,%s,%s)',(co,key,'approve','Reviewed'))
    query('author','SELECT cloud4.request_opening(%s,%s,%s,%s,%s,%s)',(co,'v5open_result',fy,nxt,journals['AN'],'Carry result'))
    opening=query('director','SELECT cloud4.decide_opening(%s,%s,%s,%s)',(co,'v5open_result','approve','Reviewed'));assert opening['state']=='approved'
    p=dict(kind='allocate',fiscal_year_id=nxt,journal_id=journals['RAF'],accounting_date='2024-01-15',result_account_id=ids['1191'],opening_request_id='v5open_result',destinations=[dict(account_id=ids['1140'],amount='4.00'),dict(account_id=ids['1161'],amount='26.00'),dict(account_id=ids['4465'],amount='10.00')],mapping_version=None,evidence_ref='Synthetic meeting decision',distribution_evidence='Synthetic distributability review')
    deny('author',prev,(co,Jsonb({**p,'distribution_evidence':None})));deny('author',prev,(co,Jsonb({**p,'destinations':[dict(account_id=ids['5161'],amount='40.00')]})))
    m.check_plan(co,p,query('author',prev,(co,Jsonb(p))))
    deny('author',generic,(co,'bypass_result',journals['RAF'],jan,'2024-01-15','BAD','Bypass',manual))
    query('author',req,(co,'v5result_allocate',Jsonb(p)));allocation=query('director',decision,(co,'v5result_allocate','approve','Reviewed'));assert allocation['state']=='approved'
    deny('author',req,(co,'v5result_alloc_duplicate',Jsonb(p)))
    with psycopg.connect(**admin) as c:
        for receipt in (closed,allocation):
            assert one(c,'SELECT posting_state FROM accounting.journal_entry WHERE id=%s',(receipt['entry_id'],))=='posted'
            assert one(c,'SELECT sum(debit-credit) FROM accounting.journal_line WHERE entry_id=%s',(receipt['entry_id'],))==0
        assert one(c,'SELECT sum(l.debit-l.credit) FROM accounting.journal_line l JOIN accounting.journal_entry e ON e.id=l.entry_id WHERE l.account_id=%s AND e.period_id=%s',(ids['1191'],jan))==0
        assert one(c,'SELECT credit FROM accounting.journal_line WHERE entry_id=%s AND account_id=%s',(allocation['entry_id'],ids['4465']))==10
    print('PASS physical: result closing, archived preclosing source, monthly/annual close, opening, gross allocation, access and duplicate guards')


if __name__=='__main__':
    offline()
    if '--postgres' in sys.argv:postgres()
