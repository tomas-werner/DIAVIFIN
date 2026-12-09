"""Closing contract and optional isolated physical PostgreSQL recipe."""
from copy import deepcopy
from pathlib import Path
import json, os, secrets, sys
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from backend import normalized_closing as m
SAMPLE=json.loads((ROOT/'integrations/neutral/v5_closure/02_REQUEST.example.json').read_text())
ANNUAL=json.loads((ROOT/'integrations/neutral/v5_closure/03_ANNUAL.example.json').read_text())

def sample_snapshot(a):
    scope={k:a[k] for k in m.TARGET};annual=a['period_id'] is None
    cutoff='2024-12-31' if annual else '2024-01-31'
    yscope={k:a[k] for k in ('company_id','fiscal_year_id')}
    common={**yscope,'recipe_only':True,'currency':'MAD','fiscal_year_start':'2024-01-01'}
    balance=[dict(account_id=11,account_code='5161',account_name='Cash',opening_debit='0.00',opening_credit='0.00',movement_debit='100.25',movement_credit='0.00',closing_debit='100.25',closing_credit='0.00'),dict(account_id=12,account_code='7111',account_name='Sales',opening_debit='0.00',opening_credit='0.00',movement_debit='0.00',movement_credit='100.25',closing_debit='0.00',closing_credit='100.25')]
    lines=[dict(line_id=i,entry_id=5,line_number=i-10,account_id=i,account_code=b['account_code'],account_name=b['account_name'],accounting_date='2024-01-15',entry_number='OD1',journal_code='OD',entry_label='Sale',line_label=b['account_name'],debit=b['movement_debit'],credit=b['movement_credit'],running_balance='100.25' if i==11 else '-100.25') for i,b in zip((11,12),balance)]
    return {**scope,'recipe_only':True,'currency':'MAD','kind':'year' if annual else 'month','start_date':'2024-01-01','end_date':cutoff,'manual_review_required':True,'ledger':{**common,'start_date':'2024-01-01','end_date':cutoff,'balance':balance,'ledger':lines},'aging':{**common,'as_of':cutoff,'coverage_complete':True,'lines':[],'summary':[],'book_balance':[]},'banks':[],'prior_months':[dict(period_id=i+100,request_id=f'v5close_month{i}',reviewer_id=8) for i in range(12)] if annual else []}

def receipt(a):
    return {**{k:v for k,v in a.items() if k!='action'},'recipe_only':True,'author_id':7,'submitted_at':'2025-01-01T10:00:00+00:00','snapshot':sample_snapshot(a),'state':'submitted','reviewer_id':None,'decision_reason':None,'decided_at':None}

def offline():
    n=0
    def reject(f):
        nonlocal n
        try:f()
        except (ValueError,TypeError,KeyError,ArithmeticError):n+=1;return
        raise AssertionError('Invalid closure contract accepted')
    assert m.parse(json.dumps(SAMPLE))==SAMPLE and m.parse(json.dumps(ANNUAL))==ANNUAL
    preview={'action':'preview',**{k:SAMPLE[k] for k in m.TARGET}}
    assert m.parse(json.dumps(preview))==preview
    valid=receipt(SAMPLE);assert m.check_receipt(SAMPLE,valid)==valid
    annual=receipt(ANNUAL);assert m.check_receipt(ANNUAL,annual)==annual
    for k,v in [('company_id',True),('company_id',0),('fiscal_year_id',1.0),('fiscal_year_id',10**18),('period_id',False),('period_id',-1),('period_id','3'),('request_id','bad'),('request_id','v5close_'),('request_id','v5close_'+'x'*73),('reason',' '),('reason','x'*501),('reason','x\0'),('evidence_ref',''),('evidence_ref','x'*241),('evidence_ref',4),('author_id',1),('action','delete'),('action',[])]:reject(lambda:m.parse(json.dumps({**SAMPLE,k:v})))
    reject(lambda:m.parse('{"action":"preview","action":"inspect"}'));reject(lambda:m.parse(' '*4097));reject(lambda:m.execute(json.dumps(SAMPLE),{}))
    for k,v in [('company_id',2),('company_id',True),('fiscal_year_id',5),('period_id',None),('kind','year'),('recipe_only',False),('manual_review_required',False),('currency','EUR'),('start_date','2024-02-01'),('end_date','2024-01-30'),('ledger',[]),('aging',{}),('banks',{}),('prior_months',[{'period_id':3,'request_id':'v5close_same','reviewer_id':2}]),('unexpected',1)]:reject(lambda:m.check_snapshot(SAMPLE,{**valid['snapshot'],k:v}))
    reject(lambda:m.check_snapshot(ANNUAL,{**annual['snapshot'],'prior_months':[]}))
    for section,key,value in [('ledger','balance',[]),('ledger','fiscal_year_start','2024-01-02'),('aging','as_of','2024-01-30'),('aging','coverage_complete',False)]:
        z=deepcopy(valid['snapshot']);z[section][key]=value;reject(lambda:m.check_snapshot(SAMPLE,z))
    z=deepcopy(valid['snapshot']);z['ledger']['balance'][0]['closing_debit']='100.26';reject(lambda:m.check_snapshot(SAMPLE,z))
    z=deepcopy(annual['snapshot']);z['prior_months'].append(z['prior_months'][0]);reject(lambda:m.check_snapshot(ANNUAL,z))
    for k,v in [('company_id',2),('request_id','v5close_other'),('author_id',False),('evidence_ref','different'),('reason','different'),('state','closed'),('reviewer_id',8),('decision_reason','approved'),('decided_at','2025-01-01')]:reject(lambda:m.check_receipt(SAMPLE,{**valid,k:v}))
    for dec,state in [('approve','approved'),('reject','rejected')]:
        a={'action':'decide','company_id':1,'request_id':SAMPLE['request_id'],'decision':dec,'reason':'Direction decision'}
        reviewed={**valid,'state':state,'reviewer_id':8,'decision_reason':a['reason'],'decided_at':'2025-01-02T10:00:00+00:00'}
        assert m.parse(json.dumps(a))==a and m.check_receipt(a,reviewed)==reviewed
        reject(lambda:m.check_receipt(a,{**reviewed,'reviewer_id':7}));reject(lambda:m.check_receipt(a,{**reviewed,'decision_reason':'Different'}));reject(lambda:m.check_receipt(a,{**reviewed,'state':'submitted'}))
    sql=(ROOT/'integrations/neutral/v5_closure/01_INSTALL_RECETTE.sql').read_text()
    for marker in ('CREATE TABLE cloud4.closing_request','CREATE TABLE cloud4.closing_decision','cloud4.lock_company(p_company)','cloud4.ledger_report','cloud4.aging_report','cloud4.bank_reconciliation_report','All prior months require approved V5 closing','Unresolved accounting or allocation requests','actual IS DISTINCT FROM r.snapshot','r.author_id=who','REVOKE EXECUTE ON FUNCTION cloud4.close_period','v5_closing_period_guard','v5_closing_year_guard','UPDATE core.period SET closed=true','UPDATE core.fiscal_year SET closed=true','FOREIGN KEY(company_id,fiscal_year_id)','FOREIGN KEY(company_id,period_id)','FOREIGN KEY(company_id,request_id)','cutoff>=CURRENT_DATE','v5_closing_request_immutable','v5_closing_decision_immutable'):
        assert marker in sql,marker
    assert not any(x in sql for x in ('DROP TABLE','DELETE FROM accounting.','UPDATE accounting.','INSERT INTO accounting.','EXECUTE format'))
    print(f'PASS offline: {n} invalid closure inputs/readbacks/targets rejected; snapshot arithmetic, dual control, and static SQL contract checked.')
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
        org=one(c,"INSERT INTO core.organization(code,name) VALUES('V5_CLOSE_RECIPE','Synthetic close') RETURNING id")
        co=one(c,"INSERT INTO core.company(organization_id,code,legal_name) VALUES(%s,'V5_CLOSE_A','Synthetic A') RETURNING id",(org,))
        other=one(c,"INSERT INTO core.company(organization_id,code,legal_name) VALUES(%s,'V5_CLOSE_B','Synthetic B') RETURNING id",(org,))
        for name,roles,company,grant in [('author',('analyst','director'),co,True),('director',('director',),co,True),('reviewer',('reviewer',),co,True),('outside',('director',),other,True),('nogrant',('director',),co,False)]:
            login='v5close_'+name
            c.execute(sql.SQL('CREATE ROLE {} LOGIN PASSWORD {} NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS').format(sql.Identifier(login),sql.Literal(password)))
            c.execute(sql.SQL('GRANT diavifin_cloud4_operator TO {}').format(sql.Identifier(login)))
            if grant:c.execute(sql.SQL('GRANT diavifin_v5_close_operator TO {}').format(sql.Identifier(login)))
            uid=one(c,'INSERT INTO core.app_user(external_subject,email,display_name) VALUES(%s,%s,%s) RETURNING id',(login,login+'@example.invalid',login))
            c.execute('INSERT INTO cloud4.login_scope(login_name,user_id) VALUES(%s,%s)',(login,uid))
            for role in roles:
                c.execute('INSERT INTO core.organization_member(organization_id,user_id,role_code) VALUES(%s,%s,%s)',(org,uid,role));c.execute('INSERT INTO core.company_access(organization_id,company_id,user_id,role_code) VALUES(%s,%s,%s,%s)',(org,company,uid,role))
        fy=one(c,"INSERT INTO core.fiscal_year(company_id,label,start_date,end_date) VALUES(%s,'Short 2024','2024-01-01','2024-02-29') RETURNING id",(co,))
        jan=one(c,"INSERT INTO core.period(company_id,fiscal_year_id,label,period_type,start_date,end_date) VALUES(%s,%s,'Jan','month','2024-01-01','2024-01-31') RETURNING id",(co,fy))
        feb=one(c,"INSERT INTO core.period(company_id,fiscal_year_id,label,period_type,start_date,end_date) VALUES(%s,%s,'Feb','month','2024-02-01','2024-02-29') RETURNING id",(co,fy))
        jr=one(c,"INSERT INTO accounting.journal(company_id,code,name,journal_type,validation_status) VALUES(%s,'OD','General','general','validated') RETURNING id",(co,))
        a1=one(c,"INSERT INTO accounting.account(company_id,code,name,account_class,nature,validation_status) VALUES(%s,'5161','Cash','5','asset','validated') RETURNING id",(co,))
        a2=one(c,"INSERT INTO accounting.account(company_id,code,name,account_class,nature,validation_status) VALUES(%s,'7111','Sales','7','income','validated') RETURNING id",(co,))
    def query(name,q,args=()):
        with psycopg.connect(**{**admin,'user':'v5close_'+name,'password':password}) as c:return one(c,q,args)
    def deny(name,q,args=()):
        try:query(name,q,args)
        except psycopg.Error as e:assert e.sqlstate in ('42501','22023','23514','55000'),e.sqlstate;return
        raise AssertionError('Forbidden closing action accepted')
    prev='SELECT cloud4.closing_preview(%s,%s,%s)';req='SELECT cloud4.request_closing(%s,%s,%s,%s,%s,%s)';dec='SELECT cloud4.decide_closing(%s,%s,%s,%s)'
    def request(name,period):return query('author',req,(co,name,fy,period,'Synthetic review','DOC-FICTIF'))
    def decide(name,state):return query('director',dec,(co,name,state,'Direction decision'))
    def submit(name,period,date,approve):
        lines=Jsonb([{'account_id':a1,'label':'Cash','debit':100,'credit':0},{'account_id':a2,'label':'Sales','debit':0,'credit':100}])
        args=(co,name,jr,period,date,name,name,lines)
        q='SELECT cloud4.submit(%s,%s,%s,%s,%s,%s,%s,%s)'
        if period==jan and name=='forbidden':deny('author',q,args);return
        eid=query('author',q,args)
        if approve:assert query('reviewer','SELECT cloud4.decide(%s,%s,%s,%s,%s)',(co,name,1,'approve','Review'))==eid
        return eid
    for name in ('outside','nogrant'):deny(name,prev,(co,fy,jan))
    deny('author',prev,(co,fy,feb));deny('author',prev,(co,fy,None))
    deny('director','SELECT cloud4.close_period(%s,%s,%s)',(co,jan,'Legacy bypass'))
    submit('pending',jan,'2024-01-05',False);deny('author',prev,(co,fy,jan))
    query('reviewer','SELECT cloud4.decide(%s,%s,%s,%s,%s)',(co,'pending',1,'approve','Review'))
    r=request('v5close_jan',jan);assert r['state']=='submitted';assert request('v5close_jan',jan)==r
    deny('author',dec,(co,'v5close_jan','approve','Self approval'))
    deny('author',req,(co,'v5close_duplicate',fy,jan,'Other','DOC'))
    submit('late',jan,'2024-01-15',True);deny('director',dec,(co,'v5close_jan','approve','Stale'))
    assert decide('v5close_jan','reject')['state']=='rejected'
    r=request('v5close_jan2',jan);assert decide('v5close_jan2','approve')['state']=='approved'
    deny('director',dec,(co,'v5close_jan2','approve','Duplicate'));submit('forbidden',jan,'2024-01-25',False)
    submit('feb',feb,'2024-02-15',True);request('v5close_feb',feb);assert decide('v5close_feb','approve')['state']=='approved'
    annual=request('v5close_year',None);assert len(annual['snapshot']['prior_months'])==2;assert decide('v5close_year','approve')['state']=='approved'
    with psycopg.connect(**admin) as c:
        assert one(c,'SELECT closed FROM core.fiscal_year WHERE id=%s',(fy,)) is True
        assert one(c,'SELECT count(*) FROM cloud4.period_closure WHERE company_id=%s',(co,))==2
        assert one(c,"SELECT count(*) FROM cloud4.closing_decision WHERE company_id=%s AND decision='approve'",(co,))==3
    for q,args in [('UPDATE core.period SET closed=false WHERE id=%s',(jan,)),('UPDATE core.fiscal_year SET closed=false WHERE id=%s',(fy,)),('DELETE FROM cloud4.closing_request WHERE company_id=%s',(co,))]:
        try:
            with psycopg.connect(**admin) as c:c.execute(q,args)
        except psycopg.Error as e:assert e.sqlstate=='55000',e.sqlstate
        else:raise AssertionError('Immutable closure changed')
    print('PASS physical: monthly order, pending and stale requests, separation of duties, legacy route retired, annual closure and immutability.')

if __name__=='__main__':
    offline()
    if '--postgres' in sys.argv:postgres()
