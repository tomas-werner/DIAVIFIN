"""Synthetic statement source and workpapers; physical test requires disposable PG."""
from copy import deepcopy
from pathlib import Path
import json, os, secrets, sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from backend import normalized_statements as st
from backend import normalized_ledger_report as ledger


def sample(year=2025, scale=1):
    start=f'{year}-01-01';end=f'{year}-12-31';a=dict(company_id=1,fiscal_year_id=year,end_date=end,mapping_version=1,preclosing_evidence='Synthetic preclosing review')
    specs=[(1,'1111','EQUITY_BASE'),(2,'2351','FIXED'),(3,'3421','CLIENT'),(4,'4411','SUPPLIER'),(5,'5141','CASH_A'),(6,'6121','CONSUMPTION'),(7,'6171','PERSONNEL'),(8,'6193','OP_DEPR'),(9,'2835','FIXED'),(10,'7121','PROD_SALES'),(11,'6311','FIN_OUT'),(12,'6701','TAX'),(13,'5161','CASH_A'),(14,'6122','CONSUMPTION')]
    # all amounts are cents; includes a zero closing account with real movements.
    entries=[[(5,10000000),(1,-10000000)],[(2,3000000),(5,-3000000)],[(3,8000000),(10,-8000000)],[(5,5000000),(3,-5000000)],[(6,2500000),(4,-2500000)],[(7,1000000),(5,-1000000)],[(8,500000),(9,-500000)],[(11,200000),(5,-200000)],[(12,400000),(5,-400000)],[(13,100000),(5,-100000)],[(5,100000),(13,-100000)],[(14,100000),(5,-100000)],[(5,100000),(14,-100000)]]
    by={i:[] for i,_,_ in specs};lineid=0
    for e,lines in enumerate(entries,1):
        for n,(aid,amt) in enumerate(lines,1):
            lineid+=1;by[aid].append((e,n,amt*scale,lineid))
    br=[];lr=[];accounts=[];rules=[]
    for aid,code,key in sorted(specs,key=lambda x:x[1]):
        rows=by[aid];d=sum(max(t[2],0) for t in rows);c=sum(max(-t[2],0) for t in rows);running=0
        br.append(dict(account_id=aid,account_code=code,account_name=code,opening_debit='0.00',opening_credit='0.00',movement_debit=st.money(d),movement_credit=st.money(c),closing_debit=st.money(max(d-c,0)),closing_credit=st.money(max(c-d,0))))
        for e,n,amt,lid in rows:
            running+=amt;lr.append(dict(line_id=lid,entry_id=e,line_number=n,account_id=aid,account_code=code,account_name=code,accounting_date=f'{year}-06-01',entry_number='OD'+str(e),journal_code='OD',entry_label='Synthetic',line_label='Synthetic',debit=st.money(max(amt,0)),credit=st.money(max(-amt,0)),running_balance=st.money(running)))
        accounts.append(dict(account_id=aid,account_code=code,account_class=code[0],validation_status='validated',deleted=False))
        spec=st.BUCKETS[key];rules.append(dict(rule_id=aid+100,account_id=aid,statement_type=spec[1],line_code=key,sign_multiplier=spec[3],allocation_ratio='1.00000000',mapping_version=1,valid_from='2020-01-01',valid_until=None,validation_status='validated',deleted=False,row_version=1))
    source={**{k:a[k] for k in ('company_id','fiscal_year_id','mapping_version','preclosing_evidence')},'recipe_only':True,'fiscal_year_end':end,'ledger':dict(company_id=1,fiscal_year_id=year,recipe_only=True,currency='MAD',fiscal_year_start=start,start_date=start,end_date=end,balance=br,ledger=lr),'accounts':accounts,'mappings':rules}
    return a,source



def neon_synthetic_replay():
    """Reproduce the RC07.2 synthetic Neon readback without network or secrets."""
    from backend import normalized_finance_chain as chain
    source=json.loads(r'''{
    "ledger": {
        "ledger": [
            {
                "debit": "123.45",
                "credit": "0.00",
                "line_id": 5,
                "entry_id": 3,
                "account_id": 3,
                "line_label": "Debit",
                "entry_label": "Synthetic test",
                "line_number": 1,
                "account_code": "5141",
                "account_name": "Synthetic Bank",
                "entry_number": "OD-RC072-001",
                "journal_code": "OD",
                "accounting_date": "2026-01-15",
                "running_balance": "123.45"
            },
            {
                "debit": "0.00",
                "credit": "123.45",
                "line_id": 6,
                "entry_id": 3,
                "account_id": 4,
                "line_label": "Credit",
                "entry_label": "Synthetic test",
                "line_number": 2,
                "account_code": "7111",
                "account_name": "Synthetic Sales",
                "entry_number": "OD-RC072-001",
                "journal_code": "OD",
                "accounting_date": "2026-01-15",
                "running_balance": "-123.45"
            }
        ],
        "balance": [
            {
                "account_id": 3,
                "account_code": "5141",
                "account_name": "Synthetic Bank",
                "closing_debit": "123.45",
                "opening_debit": "0.00",
                "closing_credit": "0.00",
                "movement_debit": "123.45",
                "opening_credit": "0.00",
                "movement_credit": "0.00"
            },
            {
                "account_id": 4,
                "account_code": "7111",
                "account_name": "Synthetic Sales",
                "closing_debit": "0.00",
                "opening_debit": "0.00",
                "closing_credit": "123.45",
                "movement_debit": "0.00",
                "opening_credit": "0.00",
                "movement_credit": "123.45"
            }
        ],
        "currency": "MAD",
        "end_date": "2026-12-31",
        "company_id": 2,
        "start_date": "2026-01-01",
        "recipe_only": true,
        "fiscal_year_id": 2,
        "fiscal_year_start": "2026-01-01"
    },
    "accounts": [
        {
            "deleted": false,
            "account_id": 3,
            "account_code": "5141",
            "account_class": "5",
            "validation_status": "validated"
        },
        {
            "deleted": false,
            "account_id": 4,
            "account_code": "7111",
            "account_class": "7",
            "validation_status": "validated"
        }
    ],
    "mappings": [
        {
            "deleted": false,
            "rule_id": 1,
            "line_code": "CASH_A",
            "account_id": 3,
            "valid_from": "2026-01-01",
            "row_version": 1,
            "valid_until": null,
            "statement_type": "balance_sheet",
            "mapping_version": 1,
            "sign_multiplier": 1,
            "allocation_ratio": "1.00000000",
            "validation_status": "validated"
        },
        {
            "deleted": false,
            "rule_id": 2,
            "line_code": "MERCH_SALES",
            "account_id": 4,
            "valid_from": "2026-01-01",
            "row_version": 1,
            "valid_until": null,
            "statement_type": "income_statement",
            "mapping_version": 1,
            "sign_multiplier": -1,
            "allocation_ratio": "1.00000000",
            "validation_status": "validated"
        }
    ],
    "company_id": 2,
    "recipe_only": true,
    "fiscal_year_id": 2,
    "fiscal_year_end": "2026-12-31",
    "mapping_version": 1,
    "preclosing_evidence": "Synthetic preclosing evidence"
}''')
    args=dict(company_id=2,fiscal_year_id=2,end_date='2026-12-31',mapping_version=1,preclosing_evidence='Synthetic preclosing evidence')
    r=st.build(args,source)
    assert r['bilan']['total_assets']==r['bilan']['total_liabilities']==r['cpc']['net_result']=='123.45'
    assert r['bilan']['balance_gap']=='0.00' and r['esg']['gross_operating_surplus']=='123.45'
    assert r['source_sha256']=='99cb6e56147737078ed6c6f3b2d6661b02ff25bf076355c0b0e835a36dfb8a8c'
    assert r['status']=='draft' and r['production_authorized'] is False
    i=chain.indicators(r)
    assert i['FRNG']==i['TN']=='123.45' and i['BFR']=='0.00' and i['net_margin_pct']=='100.00'
    assert i['current_ratio'] is None and i['quick_ratio'] is None and i['financial_expenses_coverage'] is None
    assert chain.opening_bridge(r)==dict(OPEN_FIXED='0.00',OPEN_BFR='0.00',OPEN_CASH='123.45',OPEN_DEBT='0.00',OPEN_EQUITY='123.45')
    neon_fpa_replay(r)
    for mutate in (
        lambda t:t['mappings'].pop(),
        lambda t:t['ledger']['ledger'][0].update(running_balance='123.44'),
        lambda t:t.update(company_id=3),
        lambda t:t['mappings'][0].update(sign_multiplier=-1),
    ):
        altered=deepcopy(source)
        mutate(altered)
        try:
            st.build(args,altered)
        except ValueError:
            continue
        raise AssertionError('Altered synthetic Neon source accepted')
    print('PASS RC07.2 synthetic Neon readback: statements, ratios, FP&A opening and four rejection checks')



def neon_fpa_replay(statement):
    """Replay the synthetic PostgreSQL fixture through the actual pure FP&A engine.
    Database transport and authorization remain outside this offline regression.
    """
    from decimal import Decimal
    from backend import normalized_finance_chain as chain, fpa_review as engine
    fixture=json.loads(r'''{
    "opening": {
        "OPEN_BFR": "0.0000",
        "OPEN_CASH": "123.4500",
        "OPEN_DEBT": "0.0000",
        "OPEN_EQUITY": "123.4500",
        "OPEN_FIXED": "0.0000"
    },
    "periods": [
        {
            "id": "4",
            "start": "2027-01-01",
            "end": "2027-01-31",
            "drivers": {
                "CAPEX": "200.0000",
                "CASH_COST": "700.0000",
                "DEBT_DRAW": "0.0000",
                "DEBT_REPAY": "0.0000",
                "DEPR": "50.0000",
                "DIVIDENDS": "0.0000",
                "END_BFR": "100.0000",
                "EQUITY_IN": "0.0000",
                "INTEREST": "0.0000",
                "SALES": "1000.0000",
                "TAX_RATE": "0.2000"
            },
            "fixed": "300.0000"
        },
        {
            "id": "5",
            "start": "2027-02-01",
            "end": "2027-02-28",
            "drivers": {
                "CAPEX": "0.0000",
                "CASH_COST": "700.0000",
                "DEBT_DRAW": "0.0000",
                "DEBT_REPAY": "0.0000",
                "DEPR": "50.0000",
                "DIVIDENDS": "0.0000",
                "END_BFR": "200.0000",
                "EQUITY_IN": "0.0000",
                "INTEREST": "0.0000",
                "SALES": "1000.0000",
                "TAX_RATE": "0.2000"
            },
            "fixed": "300.0000"
        },
        {
            "id": "6",
            "start": "2027-03-01",
            "end": "2027-03-31",
            "drivers": {
                "CAPEX": "0.0000",
                "CASH_COST": "700.0000",
                "DEBT_DRAW": "0.0000",
                "DEBT_REPAY": "0.0000",
                "DEPR": "50.0000",
                "DIVIDENDS": "0.0000",
                "END_BFR": "300.0000",
                "EQUITY_IN": "0.0000",
                "INTEREST": "0.0000",
                "SALES": "1000.0000",
                "TAX_RATE": "0.2000"
            },
            "fixed": "300.0000"
        }
    ]
}''')
    opening={k:Decimal(v) for k,v in chain.opening_bridge(statement).items()}
    assert opening=={k:Decimal(v) for k,v in fixture['opening'].items()}
    periods=[(ledger.iso(p['start']),ledger.iso(p['end']),{'id':p['id']},
              {k:Decimal(v) for k,v in p['drivers'].items()}) for p in fixture['periods']]
    # Expected figures independently checked in PostgreSQL on the isolated branch.
    cases=[
        ('base','0','0','3000.0000','600.0000','373.4500','0.0000',
         ['73.4500','223.4500','373.4500']),
        ('favorable','10','-5','3300.0000','924.0000','697.4500','0.0000',
         ['181.4500','439.4500','697.4500']),
        ('adverse','-20','10','2400.0000','-60.0000','-286.5500','286.5500',
         ['-146.5500','-216.5500','-286.5500']),
    ]
    for name,sales,cost,rev,net,cash,need,monthly_cash in cases:
        report=engine.run(opening,periods,(name,Decimal(sales),Decimal(cost)))
        s=report['summary']
        assert (s['sales'],s['net'],s['cash_end'],s['peak_need'])==(rev,net,cash,need)
        assert [p['cash'] for p in report['periods']]==monthly_cash
        assert all(p['gap']=='0.0000' and p['debt']=='0.0000' for p in report['periods'])
        assert all(x['cash']==y['cash_open'] for x,y in zip(report['periods'],report['periods'][1:]))
    print('PASS RC07.2 Neon fixture: three forecast trajectories and nine balanced month-end positions')


def offline():
    neon_synthetic_replay()
    n=0
    def reject(f):
        nonlocal n
        try:f()
        except (ValueError,TypeError,KeyError,ArithmeticError):n+=1;return
        raise AssertionError('Invalid statements contract accepted')
    a,s=sample();r=st.build(a,s)
    assert r['cpc']['net_result']=='34000.00' and r['cpc']['operating_result']=='40000.00'
    assert r['bilan']['total_assets']==r['bilan']['total_liabilities']=='159000.00'
    assert r['esg']['value_added']=='55000.00' and r['esg']['gross_operating_surplus']=='45000.00'
    assert r['financial_masses']['TN']=='104000.00' and r['financial_masses']['FRF']=='109000.00' and r['financial_masses']['BFG']=='5000.00'
    assert len(r['account_trace'])==14 and next(x for x in r['account_trace'] if x['account_id']==14)['amount']=='0.00'
    assert r['caf'] is None and r['autofinancement'] is None and r['funding_gross_flows'] is None and r['status']=='draft' and r['production_authorized'] is False
    assert r['etic_workpaper']['required_evidence'] and r['etic_workpaper']['indicative_account_rows']
    assert st.build(a,deepcopy(s))==r and len(r['source_sha256'])==64
    for k,v in [('company_id',True),('company_id',2),('fiscal_year_id',0),('end_date','2025-02-30'),('end_date','2026-01-01'),('mapping_version',True),('mapping_version',0),('mapping_version',2),('preclosing_evidence',''),('preclosing_evidence','a\n'),('preclosing_evidence','x'*501),('unknown',1)]:reject(lambda:st.build({**a,k:v},s))
    for k,v in [('recipe_only',False),('company_id',2),('fiscal_year_id',2024),('fiscal_year_end','2025-11-30'),('mapping_version',True),('preclosing_evidence','Other'),('mappings',[]),('accounts',[]),('unknown',1)]:reject(lambda:st.build(a,{**s,k:v}))
    for group,i,k,v in [('accounts',0,'account_id',True),('accounts',0,'account_id',2),('accounts',0,'account_code','1119'),('accounts',0,'account_class','8'),('accounts',0,'deleted',True),('accounts',0,'validation_status','draft'),('mappings',0,'rule_id',True),('mappings',0,'rule_id',0),('mappings',0,'account_id',999),('mappings',0,'line_code','FAKE'),('mappings',0,'line_code','OP_DEPR'),('mappings',0,'statement_type','esg'),('mappings',0,'sign_multiplier',True),('mappings',0,'sign_multiplier',1),('mappings',0,'allocation_ratio','0.5'),('mappings',0,'allocation_ratio',1),('mappings',0,'mapping_version',True),('mappings',0,'mapping_version',2),('mappings',0,'valid_from','2025-01-02'),('mappings',0,'valid_until','2025-12-30'),('mappings',0,'validation_status','submitted'),('mappings',0,'deleted',True),('mappings',0,'row_version',0)]:
        t=deepcopy(s);t[group][i][k]=v;reject(lambda:st.build(a,t))
    for group in ('accounts','mappings'):
        t=deepcopy(s);t[group].append(deepcopy(t[group][0]));reject(lambda:st.build(a,t))
        t=deepcopy(s);t[group].pop();reject(lambda:st.build(a,t))
    t=deepcopy(s);x=next(x for x in t['mappings'] if x['account_id']==10);x.update(line_code='PERSONNEL',statement_type='income_statement',sign_multiplier=1);reject(lambda:st.build(a,t))
    t=deepcopy(s);x=next(x for x in t['mappings'] if x['account_id']==9);x.update(line_code='STOCK');reject(lambda:st.build(a,t)) # negative net bucket
    t=deepcopy(s);t['ledger']['balance'][0]['closing_credit']='99999.99';reject(lambda:st.build(a,t))
    t=deepcopy(s);t['ledger']['ledger'][0]['running_balance']='0.01';reject(lambda:st.build(a,t))
    # Comparison with genuinely different figures, preserving account classification.
    pa,ps=sample(2024);prev=st.build(pa,ps);a2,s2=sample(2025,2);curr=st.build(a2,s2);f=st.compare(curr,prev,'Comparable synthetic years');assert f['gross_flows'] is None and f['total_net_variation_uses']==f['total_net_variation_resources']=='109000.00'
    assert len(f['rows'])==9
    for k,v in [('company_id',2),('fiscal_year_id',2025),('full_year',False),('end_date','2024-12-30')]:reject(lambda:st.compare(curr,{**prev,k:v},'Comparison'))
    t=deepcopy(prev);t['account_trace'][0]['bucket']='DEBT';reject(lambda:st.compare(curr,t,'Comparison'))
    t=deepcopy(prev);t['financial_masses']['TN']='0.00';reject(lambda:st.compare(curr,t,'Comparison'))
    reject(lambda:st.compare(curr,prev,''))
    assert st.parse(json.dumps({'current':a}))=={'current':a}
    assert st.parse(json.dumps({'current':a,'previous':pa,'comparability_evidence':'Comparable'}))['previous']==pa
    for q in ({},{'current':a,'previous':pa},{'current':a,'previous':a,'comparability_evidence':'x'},{'current':a,'previous':{**pa,'company_id':2},'comparability_evidence':'x'},{'current':a,'foo':1}):reject(lambda:st.parse(json.dumps(q)))
    reject(lambda:st.parse('{"current":1,"current":2}'));reject(lambda:st.parse('{"current":NaN}'))
    sql=(ROOT/'integrations/neutral/v5_statements/01_INSTALL_RECETTE.sql').read_text()
    for marker in ('SECURITY DEFINER SET search_path=pg_catalog','cloud4.actor','cloud4.lock_company','cloud4.ledger_report_opening','accounting.mapping_rule','Exactly one rule per used account required','Result closing journal present','REVOKE ALL ON FUNCTION','diavifin_v5_statement_reader','public.pilot_records','mapping_version=p_version'):
        assert marker in sql,marker
    assert 'CREATE TABLE' not in sql and 'INSERT INTO' not in sql and sql.rstrip().endswith('COMMIT;')
    print(f'PASS offline: {n} invalid statement contracts rejected; exact Bilan/CPC/ESG/FRF/BFG/TN, comparative net variations and documentary limitations checked.')
    return n


def postgres():
    import psycopg
    from psycopg import sql
    assert os.environ.get('DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST')=='1' and os.environ.get('PGHOST')=='127.0.0.1' and os.environ.get('PGDATABASE')=='diavifin_test_normalized_cloud4'
    admin=dict(host='127.0.0.1',port=int(os.environ['PGPORT']),dbname=os.environ['PGDATABASE'],user=os.environ['PGUSER'],password=os.environ['PGPASSWORD']);password=secrets.token_hex(24)
    def one(c,q,args=()):return c.execute(q,args).fetchone()[0]
    with psycopg.connect(**admin) as c:
        org=one(c,"INSERT INTO core.organization(code,name) VALUES('V5_ST_RECIPE','Synthetic statements') RETURNING id")
        co=one(c,"INSERT INTO core.company(organization_id,code,legal_name) VALUES(%s,'V5_ST_A','Synthetic A') RETURNING id",(org,));other=one(c,"INSERT INTO core.company(organization_id,code,legal_name) VALUES(%s,'V5_ST_B','Synthetic B') RETURNING id",(org,))
        for name,company,role in [('reader',co,'auditor'),('outside',other,'analyst')]:
            login='v5st_'+name;c.execute(sql.SQL('CREATE ROLE {} LOGIN PASSWORD {} NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS').format(sql.Identifier(login),sql.Literal(password)))
            c.execute(sql.SQL('GRANT diavifin_v5_statement_reader TO {}').format(sql.Identifier(login)))
            uid=one(c,'INSERT INTO core.app_user(external_subject,email,display_name) VALUES(%s,%s,%s) RETURNING id',(login,login+'@example.invalid',login));c.execute('INSERT INTO cloud4.login_scope(login_name,user_id) VALUES(%s,%s)',(login,uid));c.execute('INSERT INTO core.organization_member(organization_id,user_id,role_code) VALUES(%s,%s,%s)',(org,uid,role));c.execute('INSERT INTO core.company_access(organization_id,company_id,user_id,role_code) VALUES(%s,%s,%s,%s)',(org,company,uid,role))
        fy=one(c,"INSERT INTO core.fiscal_year(company_id,label,start_date,end_date) VALUES(%s,'2026','2026-01-01','2026-12-31') RETURNING id",(co,));p=one(c,"INSERT INTO core.period(company_id,fiscal_year_id,label,period_type,start_date,end_date) VALUES(%s,%s,'January','month','2026-01-01','2026-01-31') RETURNING id",(co,fy));j=one(c,"INSERT INTO accounting.journal(company_id,code,name,journal_type,validation_status) VALUES(%s,'OD','General','general','validated') RETURNING id",(co,))
        ids={};mids={}
        for code,nature,key in [('1111','equity','EQUITY_BASE'),('5141','asset','CASH_A'),('7121','income','PROD_SALES'),('6171','expense','PERSONNEL')]:
            aid=one(c,"INSERT INTO accounting.account(company_id,code,name,account_class,nature,validation_status) VALUES(%s,%s,%s,%s,%s,'validated') RETURNING id",(co,code,code,code[0],nature));ids[code]=aid;spec=st.BUCKETS[key];mids[code]=one(c,"INSERT INTO accounting.mapping_rule(company_id,account_id,statement_type,line_code,sign_multiplier,mapping_version,valid_from,validation_status) VALUES(%s,%s,%s,%s,%s,1,'2026-01-01','validated') RETURNING id",(co,aid,spec[1],key,spec[3]))
        for i,(d,cr,amt) in enumerate([('5141','1111',100000),('5141','7121',60000),('6171','5141',20000)],1):
            e=one(c,"INSERT INTO accounting.journal_entry(company_id,journal_id,period_id,entry_number,accounting_date,label,validation_status) VALUES(%s,%s,%s,%s,'2026-01-05','Synthetic','submitted') RETURNING id",(co,j,p,'OD'+str(i)))
            for k,code,deb,cre in [(1,d,amt,0),(2,cr,0,amt)]:c.execute("INSERT INTO accounting.journal_line(company_id,entry_id,line_number,account_id,label,debit,credit,validation_status) VALUES(%s,%s,%s,%s,'Synthetic',%s,%s,'validated')",(co,e,k,ids[code],deb,cre))
            c.execute("UPDATE accounting.journal_entry SET posting_state='posted',validation_status='validated' WHERE id=%s",(e,))
    args=dict(company_id=co,fiscal_year_id=fy,end_date='2026-01-31',mapping_version=1,preclosing_evidence='Synthetic preclosing')
    def query(name,version=1):
        with psycopg.connect(**{**admin,'user':'v5st_'+name,'password':password}) as c:return one(c,'SELECT cloud4.statement_source(%s,%s,%s,%s,%s)',(co,fy,args['end_date'],version,args['preclosing_evidence']))
    def deny(name,version=1):
        try:query(name,version)
        except psycopg.Error:return
        raise AssertionError('Unexpected SQL success')
    r=st.build(args,query('reader'));assert r['bilan']['total_assets']=='140000.00' and r['cpc']['net_result']=='40000.00';deny('outside');deny('reader',2)
    with psycopg.connect(**admin) as c:c.execute("UPDATE accounting.mapping_rule SET valid_until='2026-01-15' WHERE id=%s",(mids['6171'],))
    deny('reader')
    print('PASS physical statements source, calculation, cross-company denial and invalid mapping denial')


if __name__=='__main__':
    offline()
    if '--postgres' in sys.argv:postgres()
