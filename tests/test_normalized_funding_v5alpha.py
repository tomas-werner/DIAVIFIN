"""Synthetic local CAF/financing contract and optional physical readback.
Physical readback follows test_normalized_result_v5alpha.py in cloud-journal profile.
"""
from copy import deepcopy
from pathlib import Path
import json, os, secrets, sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from backend import normalized_funding as m
from backend import normalized_statements as st
from backend import normalized_result as result
from test_normalized_statements_v5alpha import sample
from test_normalized_result_v5alpha import line, alloc_fixture, modified_close


def fixture(year=2025,extras=False,allocation=False,scale=1):
    a,s=sample(year,scale);b=s['ledger']['balance'];ls=s['ledger']['ledger']
    specs={x['account_id']:(x['account_code'],next(r['line_code'] for r in s['mappings'] if r['account_id']==x['account_id'])) for x in s['accounts']}
    opening={i:0 for i in specs};extra_entries=[];allocs=[]
    if extras:
        specs.update({21:('6392','FIN_OUT'),22:('6196','OP_DEPR'),23:('7194','OP_REVERSALS'),24:('6591','NC_OUT'),25:('7594','NC_IN'),26:('6513','NC_OUT'),27:('7513','NC_IN'),28:('7393','FIN_IN'),29:('3950','STOCK'),30:('1511','STABLE_OTHER'),31:('3111','STOCK')})
        # Eligible dotations 200, 300; circulating dotation 100; eligible reprises 50, 20, 10; disposal 500 vs 1000.
        extra_entries.extend([[(21,20000),(30,-20000)],[(24,30000),(30,-30000)],[(31,100000),(5,-100000)],[(22,10000),(29,-10000)],[(30,5000),(23,-5000)],[(30,2000),(25,-2000)],[(30,1000),(28,-1000)],[(26,50000),(2,-50000)],[(5,100000),(27,-100000)]])
    if allocation:
        assert year==2026
        p,ar=alloc_fixture();specs.update({15:('1191','EQUITY_BASE'),16:('1140','EQUITY_BASE'),17:('1161','EQUITY_BASE'),18:('4465','OCL')})
        opening.update({15:-3400000,5:3400000});extra_entries.insert(0,[(x['account_id'],m.ledger.cents(x['debit'])-m.ledger.cents(x['credit'])) for x in ar['lines']]);allocs=[dict(request_id='v5result_alloc',entry_id=100,plan=ar)]
    lineid=max(x['line_id'] for x in ls)
    for eid,items in enumerate(extra_entries,100):
        for n,(aid,amt) in enumerate(items,1):
            code,_=specs[aid];lineid+=1;ls.append(dict(line_id=lineid,entry_id=eid,line_number=n,account_id=aid,account_code=code,account_name=code,accounting_date='2026-01-20' if allocation and eid==100 else f'{year}-07-01',entry_number='OD'+str(eid),journal_code='RAF' if allocation and eid==100 else 'OD',entry_label='Synthetic',line_label='Synthetic',debit=m.money(max(amt,0)),credit=m.money(max(-amt,0)),running_balance='0.00'))
    ls.sort(key=lambda x:(x['account_code'],x['account_id'],x['accounting_date'],x['entry_id'],x['line_number']));b.clear();s['accounts'].clear();s['mappings'].clear()
    for aid,(code,key) in sorted(specs.items(),key=lambda x:x[1][0]):
        od=opening.get(aid,0);d=c=0;run=od
        for x in ls:
            if x['account_id']==aid:
                xd,xc=m.ledger.cents(x['debit']),m.ledger.cents(x['credit']);d+=xd;c+=xc;run+=xd-xc;x['running_balance']=m.money(run)
        if not (od or d or c):continue
        b.append(dict(account_id=aid,account_code=code,account_name=code,opening_debit=m.money(max(od,0)),opening_credit=m.money(max(-od,0)),movement_debit=m.money(d),movement_credit=m.money(c),closing_debit=m.money(max(run,0)),closing_credit=m.money(max(-run,0))))
        s['accounts'].append(dict(account_id=aid,account_code=code,account_class=code[0],validation_status='validated',deleted=False));spec=st.BUCKETS[key];s['mappings'].append(dict(rule_id=aid+100,account_id=aid,statement_type=spec[1],line_code=key,sign_multiplier=spec[3],allocation_ratio='1.00000000',mapping_version=1,valid_from='2020-01-01',valid_until=None,validation_status='validated',deleted=False,row_version=1))
    report=st.build(a,s);net=m.ledger.cents(report['cpc']['net_result'],True);rid=90
    p=dict(kind='close',fiscal_year_id=year,journal_id=12,accounting_date=a['end_date'],result_account_id=rid if net else None,opening_request_id=None,destinations=[],mapping_version=1,evidence_ref=a['preclosing_evidence'],distribution_evidence=None)
    plines=[line(x['account_id'],x['account_code'],m.ledger.cents(x['closing_credit'])-m.ledger.cents(x['closing_debit'])) for x in b if x['account_code'][0] in '67' and x['closing_debit']!=x['closing_credit']]
    if net:plines.append(line(rid,'1191' if net>0 else '1199',-net))
    plan=dict(recipe_only=True,company_id=1,payload=p,period_id=23,journal_version=1,result_amount=m.money(net),lines=plines,source=s)
    raw=dict(recipe_only=True,company_id=1,fiscal_year_id=year,closure_request_id='v5close_year',result=dict(request_id='v5result_close',entry_id=1000,plan=plan),allocations=allocs)
    classifications=[dict(account_id=x['account_id'],treatment=('excluded_circulating' if x['account_id']==22 else m.candidate(x['account_code']) if m.candidate(x['account_code']).startswith('disposal') else 'eligible'),evidence_ref='Synthetic reviewed account') for x in report['account_trace'] if m.candidate(x['account_code'])]
    q=dict(company_id=1,fiscal_year_id=year,classification_evidence='Synthetic classification review',distribution_evidence='Synthetic distribution completeness review',classifications=classifications)
    return q,raw


def offline():
    n=0
    def reject(f):
        nonlocal n
        try:f()
        except (ValueError,TypeError,KeyError,ArithmeticError):n+=1;return
        raise AssertionError('Invalid funding contract accepted')
    q,raw=fixture();x=m.calculate(q,raw);c=x[0]
    assert c['net_result']=='34000.00' and c['operating_dotations']=='5000.00' and c['caf']=='39000.00' and c['autofinancement']=='39000.00'
    assert c['distributions']=='0.00' and c['production_authorized'] is False
    q2,r2=fixture(extras=True);ext=m.calculate(q2,r2)[0]
    assert ext['net_result']=='33980.00',ext
    assert ext['financial_dotations']=='200.00' and ext['noncurrent_dotations']=='300.00' and ext['operating_reversals']=='50.00' and ext['financial_reversals']=='10.00' and ext['noncurrent_reversals']=='20.00'
    assert ext['disposal_nbv']=='500.00' and ext['disposal_proceeds']=='1000.00' and ext['caf']=='38900.00',ext
    q3,r3=fixture(2026,allocation=True);d=m.calculate(q3,r3)[0];assert d['distributions']=='10000.00' and d['autofinancement']=='29000.00'
    assert len(d['distribution_trace'])==1
    p,plan=modified_close(4400000);loss={**raw,'result':{**raw['result'],'plan':plan}};assert m.calculate(q,loss)[0]['caf']=='-5000.00'
    for k,v in [('company_id',True),('company_id',0),('fiscal_year_id',False),('classification_evidence',''),('classification_evidence','a\n'),('distribution_evidence',' '),('classifications',{}),('classifications',[]),('classifications',q['classifications']*2),('unknown',1)]:reject(lambda:m.calculate({**q,k:v},raw))
    for k,v in [('account_id',False),('account_id',1),('account_id',999),('treatment','unknown'),('treatment','disposal_nbv'),('evidence_ref',''),('extra',1)]:reject(lambda:m.calculate({**q,'classifications':[{**q['classifications'][0],k:v}]},raw))
    for k,v in [('recipe_only',False),('company_id',2),('company_id',True),('fiscal_year_id',2026),('closure_request_id','bad'),('result',{}),('allocations',{}),('allocations',[{}]*2),('unexpected',1)]:reject(lambda:m.calculate(q,{**raw,k:v}))
    for k,v in [('request_id','bad'),('entry_id',False),('entry_id',1),('plan',{})]:reject(lambda:m.calculate(q,{**raw,'result':{**raw['result'],k:v}}))
    z=deepcopy(raw);z['result']['plan']['result_amount']='34000.01';reject(lambda:m.calculate(q,z))
    z=deepcopy(r3);z['allocations']=[];reject(lambda:m.calculate(q3,z))
    z=deepcopy(r3);z['allocations'][0]['entry_id']=999;reject(lambda:m.calculate(q3,z))
    z=deepcopy(r3);z['allocations'][0]['plan']['payload']['distribution_evidence']=None;reject(lambda:m.calculate(q3,z))
    z=deepcopy(q2);next(a for a in z['classifications'] if a['account_id']==26)['treatment']='other';reject(lambda:m.calculate(z,r2))
    z=deepcopy(q);z['classifications'][0]['treatment']='excluded_circulating';assert m.calculate(z,raw)[0]['caf']=='34000.00'
    # Compare two annual reports. Gross flows are documented from original line IDs only.
    older,oldraw=fixture(2024);prev=m.calculate(older,oldraw)
    ls=x[2]['ledger']['ledger'];cap=next(a for a in ls if a['account_code']=='1111');asset=next(a for a in ls if a['account_code']=='2351')
    flow=dict(comparability_evidence='Synthetic same framework',completeness_evidence='Synthetic review',flows=[dict(line_id=cap['line_id'],category='capital_contribution',evidence_ref='Capital evidence'),dict(line_id=asset['line_id'],category='fixed_acquisition',evidence_ref='Invoice evidence')])
    f=m.funding(flow,x,prev);assert f['net_stable_funding']=='109000.00' and f['unexplained_difference']=='109000.00' and f['status']=='draft_unexplained_difference'
    # Exact reconciliation with a zero comparative balance (pure calculation test, not a physical approved year).
    pa,ps=sample(2024);ps['ledger']['balance']=[];ps['ledger']['ledger']=[];ps['accounts']=[];ps['mappings']=[];pr=st.build(pa,ps)
    f=m.funding(flow,x,({**prev[0],'source_sha256':pr['source_sha256']},pr,ps));assert f['unexplained_difference']=='0.00' and f['status']=='draft_reconciled_documented_subset'
    for k,v in [('comparability_evidence',''),('completeness_evidence',' '),('flows',{}),('flows',flow['flows']*2),('unknown',1)]:reject(lambda:m.funding({**flow,k:v},x,prev))
    for k,v in [('line_id',False),('line_id',99999),('category','other'),('category','capital_reduction'),('category','loan_repayment'),('evidence_ref',''),('amount','1.00')]:reject(lambda:m.funding({**flow,'flows':[{**flow['flows'][0],k:v}]},x,prev))
    reject(lambda:m.funding(flow,x,x));reject(lambda:m.parse('{"current":{},"current":{}}'));reject(lambda:m.parse(json.dumps({'current':q,'previous':q,'funding':flow})))
    reject(lambda:m.execute(json.dumps({'current':q}),{}))
    assert m.parse(json.dumps({'current':q}))=={'current':q}
    sql=(ROOT/'integrations/neutral/v5_funding/01_INSTALL_RECETTE.sql').read_text()
    for token in ('SECURITY DEFINER SET search_path=pg_catalog','cloud4.actor','cloud4.lock_company','AND closed','d.decision=\'approve\'','REVOKE ALL ON FUNCTION','diavifin_test_normalized_cloud4','GRANT EXECUTE'):
        assert token in sql
    assert 'CREATE TABLE' not in sql
    print(f'PASS offline: {n} invalid CAF/funding contracts rejected; exact amounts, distributions, gross flow provenance and residuals; SQL static only.')
    return n


def postgres():
    import psycopg
    from psycopg import sql
    assert os.environ.get('DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST')=='1' and os.environ.get('PGHOST')=='127.0.0.1' and os.environ.get('PGDATABASE')=='diavifin_test_normalized_cloud4'
    admin=dict(host='127.0.0.1',port=int(os.environ['PGPORT']),dbname=os.environ['PGDATABASE'],user=os.environ['PGUSER'],password=os.environ['PGPASSWORD']);password=secrets.token_hex(24)
    def one(c,q,args=()):return c.execute(q,args).fetchone()[0]
    with psycopg.connect(**admin) as c:
        co,org=c.execute("SELECT id,organization_id FROM core.company WHERE code='V5_RES_A'").fetchone();other=one(c,"SELECT id FROM core.company WHERE code='V5_RES_B'")
        fy,nxt=[x[0] for x in c.execute('SELECT id FROM core.fiscal_year WHERE company_id=%s ORDER BY start_date',(co,)).fetchall()]
        for login,scope in [('v5fund_reader',co),('v5fund_outside',other)]:
            c.execute(sql.SQL('CREATE ROLE {} LOGIN PASSWORD {} NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS').format(sql.Identifier(login),sql.Literal(password)))
            c.execute(sql.SQL('GRANT diavifin_v5_funding_reader TO {}').format(sql.Identifier(login)))
            uid=one(c,'INSERT INTO core.app_user(external_subject,email,display_name) VALUES(%s,%s,%s) RETURNING id',(login,login+'@example.invalid',login));c.execute('INSERT INTO cloud4.login_scope(login_name,user_id) VALUES(%s,%s)',(login,uid));c.execute("INSERT INTO core.organization_member(organization_id,user_id,role_code) VALUES(%s,%s,'auditor')",(org,uid));c.execute("INSERT INTO core.company_access(organization_id,company_id,user_id,role_code) VALUES(%s,%s,%s,'auditor')",(org,scope,uid))
    def query(login,year):
        with psycopg.connect(**{**admin,'user':login,'password':password}) as c:return one(c,'SELECT cloud4.funding_source(%s,%s)',(co,year))
    raw=query('v5fund_reader',fy);q=dict(company_id=co,fiscal_year_id=fy,classification_evidence='Synthetic review',distribution_evidence='Synthetic review',classifications=[]);out=m.calculate(q,raw)[0];assert out['caf']=='40.00' and out['autofinancement']=='40.00'
    for login,year in [('v5fund_outside',fy),('v5fund_reader',nxt)]:
        try:query(login,year)
        except psycopg.Error:continue
        raise AssertionError('Unexpected access or open year success')
    print('PASS physical: approved archived annual readback, CAF, company scope and open year rejection')


if __name__=='__main__':
    offline()
    if '--postgres' in sys.argv:postgres()
