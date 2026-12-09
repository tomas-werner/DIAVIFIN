"""Synthetic normalized result transfer and allocation, no statutory approval."""
import argparse
import json
from pathlib import Path
import re
from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool
from . import cloud_journal as base
from . import normalized_ledger_report as ledger
from . import normalized_statements as st
from .cloud_config import ROOT, load_project_env

ROLE='diavifin_v5_result_operator'
PAYLOAD={'kind','fiscal_year_id','journal_id','accounting_date','result_account_id','opening_request_id','destinations','mapping_version','evidence_ref','distribution_evidence'}
FIELDS={'preview':{'company_id','payload'},'request':{'company_id','request_id','payload'},'inspect':{'company_id','request_id'},'decide':{'company_id','request_id','decision','reason'}}
QUERIES={'preview':'SELECT cloud4.result_preview(:company_id,CAST(:payload AS jsonb))','request':'SELECT cloud4.request_result(:company_id,:request_id,CAST(:payload AS jsonb))','inspect':'SELECT cloud4.inspect_result(:company_id,:request_id)','decide':'SELECT cloud4.decide_result(:company_id,:request_id,:decision,:reason)'}
require=st.require
ident=ledger.ident
money=st.money

def ref(v):return isinstance(v,str) and re.fullmatch(r'v5result_[A-Za-z0-9_-]{1,70}',v) is not None

def check_payload(p):
    require(isinstance(p,dict) and set(p)==PAYLOAD,'Unexpected result payload')
    require(p['kind'] in ('close','allocate') and ident(p['fiscal_year_id']) and ident(p['journal_id']),'Invalid operation scope')
    ledger.iso(p['accounting_date'])
    require(st.evidence(p['evidence_ref']) and (p['distribution_evidence'] is None or st.evidence(p['distribution_evidence'])),'Missing evidence')
    require(p['result_account_id'] is None or ident(p['result_account_id']),'Invalid result account')
    require(isinstance(p['destinations'],list),'Invalid destinations')
    if p['kind']=='close':
        require(p['opening_request_id'] is None and p['distribution_evidence'] is None and p['destinations']==[] and st.version(p['mapping_version']),'Invalid closing parameters')
    else:
        require(p['mapping_version'] is None and ident(p['result_account_id']) and isinstance(p['opening_request_id'],str) and re.fullmatch(r'v5open_[A-Za-z0-9_-]{1,73}',p['opening_request_id']) is not None and 1<=len(p['destinations'])<=30,'Invalid allocation parameters')
        seen={p['result_account_id']}
        for item in p['destinations']:
            require(isinstance(item,dict) and set(item)=={'account_id','amount'} and ident(item['account_id']) and item['account_id'] not in seen,'Duplicate or invalid destination')
            require(0<ledger.cents(item['amount'])<10**18,'Invalid amount');seen.add(item['account_id'])
    return p


def parse(raw):
    require(isinstance(raw,str) and len(raw.encode('utf-8'))<=64000,'Invalid input size')
    a=json.loads(raw,object_pairs_hook=base.unique_object,parse_constant=base.bad_constant)
    require(isinstance(a,dict) and isinstance(a.get('action'),str) and a['action'] in FIELDS and set(a)==FIELDS[a['action']]|{'action'},'Unexpected fields')
    require(ident(a['company_id']) and ('request_id' not in a or ref(a['request_id'])),'Invalid scope')
    if 'payload' in a:check_payload(a['payload'])
    if a['action']=='decide':require(a['decision'] in ('approve','reject') and st.evidence(a['reason']),'Invalid decision')
    return a


def check_plan(company,p,r):
    check_payload(p)
    require(isinstance(r,dict) and set(r)=={'recipe_only','company_id','payload','period_id','journal_version','result_amount','lines','source'} and r['recipe_only'] is True and ident(r['company_id']) and r['company_id']==company and r['payload']==p and ident(r['period_id']) and st.version(r['journal_version']),'Invalid plan scope')
    result=ledger.cents(r['result_amount'],True)
    require(abs(result)<10**18 and isinstance(r['lines'],list) and 2<=len(r['lines'])<=500,'Invalid result or line count')
    by={};total_d=total_c=0
    for x in r['lines']:
        require(isinstance(x,dict) and set(x)=={'account_id','account_code','account_version','debit','credit'} and ident(x['account_id']) and x['account_id'] not in by and st.version(x['account_version']) and isinstance(x['account_code'],str) and re.fullmatch(r'[1-7][0-9]{3,15}',x['account_code']) is not None,'Invalid line identity')
        d,c=ledger.cents(x['debit']),ledger.cents(x['credit'])
        require((d>0)!=(c>0) and max(d,c)<10**18,'Invalid line amounts')
        by[x['account_id']]=(x['account_code'],d-c);total_d+=d;total_c+=c
    require(total_d==total_c,'Unbalanced entry')
    aid=p['result_account_id'];source=r['source']
    if p['kind']=='close':
        report=st.build({'company_id':company,'fiscal_year_id':p['fiscal_year_id'],'end_date':p['accounting_date'],'mapping_version':p['mapping_version'],'preclosing_evidence':p['evidence_ref']},source)
        require(report['full_year'] and ledger.cents(report['cpc']['net_result'],True)==result,'Result does not reconcile with preclosing CPC')
        expected={x['account_id']:(x['account_code'],ledger.cents(x['closing_credit'])-ledger.cents(x['closing_debit'])) for x in source['ledger']['balance'] if x['account_code'][0] in '67' and x['closing_debit']!=x['closing_credit']}
        require(bool(expected) and sum(x[1] for x in expected.values())==result,'Invalid result closing source')
        require(not any(x['account_code'].startswith(('1191','1199')) and x['closing_debit']!=x['closing_credit'] for x in source['ledger']['balance']),'Prior result not allocated')
        if result:
            require(aid in by and aid not in expected and by[aid][0].startswith('1191' if result>0 else '1199'),'Wrong result account');expected[aid]=(by[aid][0],-result)
        else:require(aid is None,'Zero result cannot create a transfer account')
        require(by==expected,'Incorrect closing lines')
    else:
        require(isinstance(source,dict) and set(source)=={'source_year_id','opening_request_id','opening_entry_id','closing_result_request_id','result_account_id','result_amount'},'Invalid allocation source')
        require(ident(source['source_year_id']) and source['source_year_id']!=p['fiscal_year_id'] and ident(source['opening_entry_id']) and ref(source['closing_result_request_id']) and source['opening_request_id']==p['opening_request_id'] and ident(source['result_account_id']) and source['result_account_id']==aid and ledger.cents(source['result_amount'],True)==result and result!=0,'Invalid opening evidence')
        require(aid in by and by[aid][0].startswith('1191' if result>0 else '1199') and by[aid][1]==result,'Invalid carried result')
        expected={aid:by[aid]}
        for x in p['destinations']:
            i=x['account_id'];require(i in by,'Missing destination');code,n=by[i]
            require(code.startswith(('1140','1151','1152','1161','4465') if result>0 else ('1169',)) and n==(-1 if result>0 else 1)*ledger.cents(x['amount']),'Invalid allocation line')
            require(not code.startswith('4465') or p['distribution_evidence'] is not None,'Missing distribution evidence');expected[i]=by[i]
        require(by==expected and sum(ledger.cents(x['amount']) for x in p['destinations'])==abs(result),'Allocation must match prior result')
    return r


def check_receipt(a,r):
    require(isinstance(r,dict) and set(r)=={'recipe_only','company_id','request_id','author_id','submitted_at','plan','state','reviewer_id','decision_reason','decided_at','entry_id'} and r['recipe_only'] is True and ident(r['company_id']) and r['company_id']==a['company_id'] and ref(r['request_id']) and r['request_id']==a['request_id'] and ident(r['author_id']) and isinstance(r['submitted_at'],str),'Invalid receipt')
    check_plan(a['company_id'],a.get('payload',r['plan']['payload']),r['plan'])
    if r['state']=='submitted':require(all(r[k] is None for k in ('reviewer_id','decision_reason','decided_at','entry_id')),'Unexpected decision')
    else:
        require(r['state'] in ('approved','rejected') and ident(r['reviewer_id']) and r['reviewer_id']!=r['author_id'] and st.evidence(r['decision_reason']) and isinstance(r['decided_at'],str),'Invalid decision evidence')
        require(ident(r['entry_id']) if r['state']=='approved' else r['entry_id'] is None,'Unexpected entry')
    if a['action']=='decide':require(r['state']==('approved' if a['decision']=='approve' else 'rejected') and r['decision_reason']==a['reason'],'Decision mismatch')
    return r


def execute(raw,env=None):
    a=parse(raw);target=base.target_url(env)
    engine=create_engine(target,poolclass=NullPool,hide_parameters=True,connect_args={'connect_timeout':5})
    try:
        with engine.begin() as conn:
            conn.execute(text("SET LOCAL statement_timeout='60s'"));conn.execute(text("SET LOCAL lock_timeout='10s'"))
            info=conn.execute(text("SELECT current_database(),current_setting('server_version_num')::int,session_user,current_user,pg_has_role(session_user,'diavifin_v5_result_operator','MEMBER'),rolsuper,rolcreaterole,rolcreatedb,rolbypassrls,rolreplication FROM pg_roles WHERE rolname=session_user")).one()
            require(info[0]==target.database and info[1]>=150000 and info[2]==target.username==info[3] and info[4] and not any(info[5:]),'Restricted individual operator required')
            require(not conn.execute(text("SELECT to_regclass('public.pilot_records') IS NOT NULL")).scalar_one(),'Pilot forbidden')
            params=dict(a)
            if 'payload' in params:params['payload']=json.dumps(params['payload'],ensure_ascii=False,allow_nan=False)
            r=conn.execute(text(QUERIES[a['action']]),params).scalar_one()
            return check_plan(a['company_id'],a['payload'],r) if a['action']=='preview' else check_receipt(a,r)
    finally:engine.dispose()


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--recipe-only',action='store_true',required=True);p.add_argument('--input',type=Path,required=True);a=p.parse_args()
    try:
        require(a.input.is_file() and a.input.stat().st_size<=64000,'Invalid file')
        load_project_env(ROOT/'.env');print(json.dumps(execute(a.input.read_text(encoding='utf-8')),ensure_ascii=False));return 0
    except Exception:
        print(json.dumps({'status':'blocked_or_failed','production_authorized':False}));return 2


if __name__=='__main__':raise SystemExit(main())
