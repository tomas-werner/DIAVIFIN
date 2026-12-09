"""V5 Alpha: CAF and documented stable funding flows from approved archived result.
Analytical workpaper only. No official statements, inferred gross flows or writes.
"""
import argparse
import json
from pathlib import Path
import re
from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool
from . import cloud_journal as base
from . import normalized_ledger_report as ledger
from . import normalized_statements as st
from . import normalized_result as result
from .cloud_config import ROOT, load_project_env

ROLE='diavifin_v5_funding_reader'
require=st.require
money=st.money
# Explicit review of each potentially relevant account; never assume all dotations are eligible.
PREFIXES={'619':'operating','639':'financial','659':'noncurrent','719':'operating','739':'financial','759':'noncurrent','651':'disposal_nbv','751':'disposal_proceeds'}
FLOW_SPECS={
 'fixed_acquisition':(('21','22','23','24','25','26','27'),'debit','FIXED',-1),
 'capital_contribution':(('111','112'),'credit','EQUITY_BASE',1),
 'capital_reduction':(('111','112'),'debit','EQUITY_BASE',-1),
 'investment_grant':(('131',),'credit','EQUITY_BASE',1),
 'borrowing':(('14',),'credit','DEBT',1),
 'loan_repayment':(('14',),'debit','DEBT',-1),
}


def keys(x,k):return isinstance(x,dict) and set(x)==set(k)

def candidate(code):return PREFIXES.get(code[:3])

def check_scope(s):
    require(keys(s,('company_id','fiscal_year_id','classification_evidence','distribution_evidence','classifications')),'Unexpected annual scope')
    require(ledger.ident(s['company_id']) and ledger.ident(s['fiscal_year_id']) and st.evidence(s['classification_evidence']) and st.evidence(s['distribution_evidence']),'Missing annual scope or evidence')
    rows=s['classifications'];require(isinstance(rows,list) and len(rows)<=10000,'Invalid classifications')
    seen=set()
    for r in rows:
        require(keys(r,('account_id','treatment','evidence_ref')) and ledger.ident(r['account_id']) and r['account_id'] not in seen and r['treatment'] in ('eligible','excluded_circulating','other','disposal_nbv','disposal_proceeds') and st.evidence(r['evidence_ref']),'Invalid CAF classification')
        seen.add(r['account_id'])
    return s


def check_funding(q):
    require(keys(q,('comparability_evidence','completeness_evidence','flows')) and st.evidence(q['comparability_evidence']) and st.evidence(q['completeness_evidence']),'Funding evidence required')
    rows=q['flows'];require(isinstance(rows,list) and len(rows)<=10000,'Invalid flow list');seen=set()
    for x in rows:
        require(keys(x,('line_id','category','evidence_ref')) and ledger.ident(x['line_id']) and x['line_id'] not in seen and isinstance(x['category'],str) and x['category'] in FLOW_SPECS and st.evidence(x['evidence_ref']),'Invalid or duplicate flow evidence');seen.add(x['line_id'])
    return q


def parse(raw):
    require(isinstance(raw,str) and len(raw.encode('utf-8'))<=4000000,'Input too large')
    q=json.loads(raw,object_pairs_hook=base.unique_object,parse_constant=base.bad_constant)
    require(isinstance(q,dict) and set(q) in ({'current'},{'current','previous','funding'}),'Unexpected funding request')
    check_scope(q['current'])
    if 'previous' in q:
        check_scope(q['previous']);check_funding(q['funding']);require(q['current']['company_id']==q['previous']['company_id'] and q['current']['fiscal_year_id']!=q['previous']['fiscal_year_id'],'Invalid comparison scope')
    return q


def check_result_record(company,year,x,kind):
    require(keys(x,('request_id','entry_id','plan')) and result.ref(x['request_id']) and ledger.ident(x['entry_id']) and isinstance(x['plan'],dict),'Invalid approved result record')
    p=x['plan'].get('payload');require(isinstance(p,dict) and p.get('kind')==kind and p.get('fiscal_year_id')==year,'Result record scope mismatch')
    result.check_plan(company,p,x['plan']);return x['plan']


def archived(s,raw):
    check_scope(s);co,yr=s['company_id'],s['fiscal_year_id']
    require(keys(raw,('recipe_only','company_id','fiscal_year_id','closure_request_id','result','allocations')) and raw['recipe_only'] is True and ledger.ident(raw['company_id']) and ledger.ident(raw['fiscal_year_id']) and (raw['company_id'],raw['fiscal_year_id'])==(co,yr) and isinstance(raw['closure_request_id'],str) and re.fullmatch(r'v5close_[A-Za-z0-9_-]{1,72}',raw['closure_request_id']) is not None,'Invalid archived annual source')
    plan=check_result_record(co,yr,raw['result'],'close');p=plan['payload'];source=plan['source']
    report=st.build({'company_id':co,'fiscal_year_id':yr,'end_date':p['accounting_date'],'mapping_version':p['mapping_version'],'preclosing_evidence':p['evidence_ref']},source)
    require(report['full_year'],'Annual source required')
    lines=source['ledger']['ledger'];require(all(x['entry_id']!=raw['result']['entry_id'] for x in lines),'Post-closing line in archived source')
    allocs=raw['allocations'];require(isinstance(allocs,list) and len(allocs)<=1,'Unexpected approved allocations')
    dividends=0;trace=[];matched=set()
    for x in allocs:
        a=check_result_record(co,yr,x,'allocate');eid=x['entry_id'];require(eid!=raw['result']['entry_id'] and x['request_id']!=raw['result']['request_id'],'Duplicate result event')
        actual=[z for z in lines if z['entry_id']==eid];expected={(z['account_id'],z['account_code'],z['debit'],z['credit']) for z in a['lines']}
        require(len(actual)==len(expected) and {(z['account_id'],z['account_code'],z['debit'],z['credit']) for z in actual}==expected and all(z['accounting_date']==a['payload']['accounting_date'] for z in actual),'Allocation not reconciled to annual ledger')
        for z in actual:
            if z['account_code'].startswith('4465'):
                require(ledger.cents(z['credit'])>0 and ledger.cents(z['debit'])==0,'Invalid distribution direction')
                dividends+=ledger.cents(z['credit']);matched.add(z['line_id']);trace.append({'request_id':x['request_id'],'entry_id':eid,'line_id':z['line_id'],'account_id':z['account_id'],'amount':z['credit'],'evidence_ref':a['payload']['distribution_evidence']})
    # Direct/manual distributions and mixed accounts are outside this first lot.
    require(all(z['line_id'] in matched for z in lines if z['account_code'].startswith('4465') and ledger.cents(z['credit'])>0),'Unclassified distribution credit; manual history not supported')
    return report,source,dividends,trace


def calculate(s,raw):
    report,source,dividends,distribution_trace=archived(s,raw)
    candidates={x['account_id']:x for x in report['account_trace'] if candidate(x['account_code']) is not None}
    rules={x['account_id']:x for x in s['classifications']};require(set(rules)==set(candidates),'Exactly one reviewed CAF classification per candidate account required')
    totals=dict.fromkeys(('operating_dotations','financial_dotations','noncurrent_dotations','operating_reversals','financial_reversals','noncurrent_reversals','disposal_nbv','disposal_proceeds'),0);trace=[]
    for aid,r in rules.items():
        a=candidates[aid];code=a['account_code'];group=candidate(code);t=r['treatment'];n=ledger.cents(a['amount'],True)
        require(n>=0,'Negative candidate net; separate reversals or review first')
        if group in ('disposal_nbv','disposal_proceeds'):
            require(t==group,'Cession account must retain its treatment');key=group
        else:
            require(t in ('eligible','excluded_circulating','other'),'Invalid dotation/reversal treatment')
            key=group+('_dotations' if code[0]=='6' else '_reversals') if t=='eligible' else None
        if key:totals[key]+=n
        trace.append({'account_id':aid,'account_code':code,'mapping_rule_id':a['rule_id'],'mapping_rule_version':a['rule_version'],'treatment':t,'row':key,'amount':money(n),'evidence_ref':r['evidence_ref']})
    net=ledger.cents(report['cpc']['net_result'],True)
    caf=net+sum(n for k,n in totals.items() if k.endswith('_dotations'))-sum(n for k,n in totals.items() if k.endswith('_reversals'))+totals['disposal_nbv']-totals['disposal_proceeds']
    out={'recipe_only':True,'production_authorized':False,'status':'draft_documented','company_id':s['company_id'],'fiscal_year_id':s['fiscal_year_id'],'currency':'MAD','closure_request_id':raw['closure_request_id'],'result_request_id':raw['result']['request_id'],'source_sha256':report['source_sha256'],'review_sha256':st.digest(s),'classification_evidence':s['classification_evidence'],'distribution_evidence':s['distribution_evidence'],'net_result':money(net),**{k:money(n) for k,n in totals.items()},'caf':money(caf),'distributions':money(dividends),'autofinancement':money(caf-dividends),'classification_trace':trace,'distribution_trace':distribution_trace,'note':'Analytical workpaper; review evidence and mixed accounts. CAF is not cash flow.'}
    return out,report,source


def funding(q,current,previous):
    check_funding(q);caf,report,source=current;old,prev,_=previous
    comparison=st.compare(report,prev,q['comparability_evidence'])
    lines={x['line_id']:x for x in source['ledger']['ledger']};buckets={x['account_id']:x['bucket'] for x in report['account_trace']}
    # No amounts supplied by operator. A documented source line is used only once.
    rows=[];resources=uses=0
    def add(category,n,evidence=None,line=None):
        nonlocal resources,uses
        resources+=max(n,0);uses+=max(-n,0)
        rows.append({'category':category,'resource':money(max(n,0)),'employment':money(max(-n,0)),'evidence_ref':evidence,'line_id':line})
    add('autofinancement',ledger.cents(caf['autofinancement'],True),caf['review_sha256'])
    add('disposal_proceeds',ledger.cents(caf['disposal_proceeds']),caf['review_sha256'])
    for f in q['flows']:
        require(f['line_id'] in lines,'Flow line outside approved year');z=lines[f['line_id']];prefix,side,bucket,sign=FLOW_SPECS[f['category']]
        require(z['account_code'].startswith(prefix) and buckets[z['account_id']]==bucket and ledger.cents(z[side])>0,'Incompatible flow line')
        add(f['category'],sign*ledger.cents(z[side]),f['evidence_ref'],z['line_id'])
    delta={r['code']:ledger.cents(r['variation'],True) for r in comparison['rows']};net=resources-uses;gap=net-delta['FRF']
    return {'status':'draft_reconciled_documented_subset' if gap==0 else 'draft_unexplained_difference','currency':'MAD','current_source_sha256':caf['source_sha256'],'previous_source_sha256':old['source_sha256'],'review_sha256':st.digest(q),'completeness_evidence':q['completeness_evidence'],'flows':rows,'total_resources':money(resources),'total_employments':money(uses),'net_stable_funding':money(net),'variation_FRF':money(delta['FRF']),'variation_BFG':money(delta['BFG']),'variation_TN':money(delta['TN']),'unexplained_difference':money(gap),'net_variations':comparison,'note':'Documented subset; zero difference does not establish completeness. No gross flows inferred from net balances, no double deduction of distributions, no regulatory publication.'}


def execute(raw,env=None):
    q=parse(raw);target=base.target_url(env)
    engine=create_engine(target,poolclass=NullPool,hide_parameters=True,connect_args={'connect_timeout':5},isolation_level='REPEATABLE READ')
    try:
        with engine.begin() as conn:
            conn.execute(text("SET LOCAL statement_timeout='60s'"));conn.execute(text("SET LOCAL lock_timeout='10s'"))
            info=conn.execute(text("SELECT current_database(),current_setting('server_version_num')::int,session_user,current_user,pg_has_role(session_user,'diavifin_v5_funding_reader','MEMBER'),rolsuper,rolcreaterole,rolcreatedb,rolbypassrls,rolreplication FROM pg_roles WHERE rolname=session_user")).one()
            require(info[0]==target.database and info[1]>=150000 and info[2]==target.username==info[3] and info[4] and not any(info[5:]),'Restricted individual reader required')
            require(not conn.execute(text("SELECT to_regclass('public.pilot_records') IS NOT NULL")).scalar_one(),'Pilot forbidden')
            def run(s):return calculate(s,conn.execute(text('SELECT cloud4.funding_source(:company_id,:fiscal_year_id)'),{'company_id':s['company_id'],'fiscal_year_id':s['fiscal_year_id']}).scalar_one())
            cur=run(q['current']);out={'current':cur[0]}
            if 'previous' in q:
                prev=run(q['previous']);out.update(previous=prev[0],funding=funding(q['funding'],cur,prev))
            return out
    finally:engine.dispose()


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--recipe-only',action='store_true',required=True);p.add_argument('--input',type=Path,required=True);a=p.parse_args()
    try:
        require(a.input.is_file() and a.input.stat().st_size<=4000000,'Invalid input file');load_project_env(ROOT/'.env');print(json.dumps(execute(a.input.read_text(encoding='utf-8')),ensure_ascii=False));return 0
    except Exception:
        print(json.dumps({'status':'blocked_or_failed','production_authorized':False}));return 2


if __name__=='__main__':raise SystemExit(main())
