"""V5 Alpha: read-only analytical CGNC workpapers from the normalized ledger.
No statutory statements, no accounting entries, no approval or publication.
"""
import argparse
from datetime import timedelta
from hashlib import sha256
import json
from pathlib import Path
import re
from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool
from . import cloud_journal as base
from . import normalized_ledger_report as ledger
from .statement_builder import BUCKETS, ASSET, LIAB
from .cloud_config import ROOT, load_project_env

ROLE='diavifin_v5_statement_reader'
FIELDS={'company_id','fiscal_year_id','end_date','mapping_version','preclosing_evidence'}
ACCOUNT_FIELDS={'account_id','account_code','account_class','validation_status','deleted'}
RULE_FIELDS={'rule_id','account_id','statement_type','line_code','sign_multiplier','allocation_ratio','mapping_version','valid_from','valid_until','validation_status','deleted','row_version'}
SOURCE_FIELDS={'recipe_only','company_id','fiscal_year_id','fiscal_year_end','mapping_version','preclosing_evidence','ledger','accounts','mappings'}
NOTE='Brouillon analytique non reglementaire, modele general CGNC, avant solde des comptes de resultat. Correspondances explicites a valider. Aucun etat publie.'
ETIC_REQUIREMENTS={
 'METHODES':'Methodes comptables, derogations, changements de methodes',
 'IMMOBILISATIONS':'Registre des immobilisations, acquisitions, cessions, amortissements',
 'PROVISIONS':'Dotations, reprises et justifications des provisions',
 'ECHEANCES':'Echeanciers contractuels des creances et des dettes',
 'ENGAGEMENTS':'Suretes et engagements hors bilan, pieces juridiques',
 'RESULTAT':'Decision d affectation du resultat et justificatifs',
 'AUTRES':'Autres informations significatives et annexes applicables au secteur'}


def require(ok,message):
    if not ok: raise ValueError(message)


def version(v):return type(v) is int and 1<=v<=2147483647

def evidence(v):return isinstance(v,str) and 1<=len(v.strip()) and len(v)<=500 and not any(ord(c)<32 or ord(c)==127 for c in v)

def check_args(a):
    require(isinstance(a,dict) and set(a)==FIELDS,'Unexpected request fields')
    require(all(ledger.ident(a[k]) for k in ('company_id','fiscal_year_id')) and version(a['mapping_version']) and evidence(a['preclosing_evidence']),'Invalid scope or attestation')
    ledger.iso(a['end_date']);return a


def parse(raw):
    require(isinstance(raw,str) and len(raw.encode('utf-8'))<=8192,'Invalid input size')
    a=json.loads(raw,object_pairs_hook=base.unique_object,parse_constant=base.bad_constant)
    require(isinstance(a,dict) and set(a) in ({'current'},{'current','previous','comparability_evidence'}),'Invalid report request')
    check_args(a['current'])
    if 'previous' in a:
        check_args(a['previous']);require(evidence(a['comparability_evidence']) and a['current']['company_id']==a['previous']['company_id'] and a['current']['fiscal_year_id']!=a['previous']['fiscal_year_id'],'Invalid comparison scope')
    return a


def money(n):
    require(type(n) is int and abs(n)<10**24,'Amount exceeds alpha precision')
    return ('-' if n<0 else '')+f'{abs(n)//100}.{abs(n)%100:02d}'


def digest(x):return sha256(json.dumps(x,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()


def active_rows(report):
    return {r['account_id']:r for r in report['balance'] if any(ledger.cents(r[k]) for k in ledger.AMOUNTS[:4])}


def build(a,source):
    check_args(a)
    require(isinstance(source,dict) and set(source)==SOURCE_FIELDS and source['recipe_only'] is True,'Unexpected source contract')
    require(all(source[k]==a[k] for k in ('company_id','fiscal_year_id','mapping_version','preclosing_evidence')) and ledger.ident(source['company_id']) and ledger.ident(source['fiscal_year_id']) and version(source['mapping_version']),'Source mismatch')
    l=source['ledger'];require(isinstance(l,dict),'Invalid ledger')
    start=ledger.iso(l.get('fiscal_year_start'));end=ledger.iso(a['end_date']);yearend=ledger.iso(source['fiscal_year_end'])
    require(start<=end<=yearend,'Invalid fiscal interval')
    ledger.check_result({'company_id':a['company_id'],'fiscal_year_id':a['fiscal_year_id'],'start_date':start.isoformat(),'end_date':a['end_date']},l)
    used=active_rows(l);accounts={};rules={};rule_ids=set()
    require(all(isinstance(source[k],list) and len(source[k])<=10000 for k in ('accounts','mappings')),'Invalid dimensions')
    for r in source['accounts']:
        require(isinstance(r,dict) and set(r)==ACCOUNT_FIELDS and ledger.ident(r['account_id']) and r['account_id'] in used and r['account_id'] not in accounts,'Invalid account identity')
        require(r['account_code']==used[r['account_id']]['account_code'] and isinstance(r['account_code'],str) and re.fullmatch(r'[1-7][0-9]{0,19}',r['account_code']) is not None and r['account_class']==r['account_code'][0] and r['validation_status']=='validated' and r['deleted'] is False,'Invalid account or unsupported class')
        accounts[r['account_id']]=r
    require(set(accounts)==set(used),'Incomplete account source')
    for r in source['mappings']:
        require(isinstance(r,dict) and set(r)==RULE_FIELDS and ledger.ident(r['rule_id']) and ledger.ident(r['account_id']) and r['account_id'] in used and r['rule_id'] not in rule_ids and r['account_id'] not in rules,'Duplicate or invalid mapping identity')
        key=r['line_code'];require(isinstance(key,str) and key in BUCKETS,'Unknown statement bucket');spec=BUCKETS[key]
        require(r['statement_type']==spec[1] and type(r['sign_multiplier']) is int and r['sign_multiplier']==spec[3] and isinstance(r['allocation_ratio'],str) and re.fullmatch(r'1(?:\.0{1,8})?',r['allocation_ratio']) is not None,'Incorrect allocation or sign')
        require(version(r['mapping_version']) and r['mapping_version']==a['mapping_version'] and version(r['row_version']) and r['validation_status']=='validated' and r['deleted'] is False,'Unvalidated mapping version')
        require(ledger.iso(r['valid_from'])<=start and (r['valid_until'] is None or ledger.iso(r['valid_until'])>=end),'Mapping does not cover period')
        cls=accounts[r['account_id']]['account_class'];is_balance=cls in '12345';require(is_balance==(spec[1]=='balance_sheet'),'Balance/result class mismatch')
        require(is_balance or spec[3]==(1 if cls=='6' else -1),'Charge/product class mismatch')
        rules[r['account_id']]=r;rule_ids.add(r['rule_id'])
    require(set(rules)==set(used),'Unmapped account')
    v=dict.fromkeys(BUCKETS,0);trace=[]
    for aid,b in used.items():
        r=rules[aid];key=r['line_code'];spec=BUCKETS[key];od,oc,md,mc,cd,cc=[ledger.cents(b[k]) for k in ledger.AMOUNTS]
        require(spec[1]=='balance_sheet' or not (od or oc),'Result account opening balance')
        amount=(cd-cc if spec[1]=='balance_sheet' else md-mc)*spec[3];v[key]+=amount
        trace.append({'account_id':aid,'account_code':b['account_code'],'account_name':b['account_name'],'account_class':accounts[aid]['account_class'],'rule_id':r['rule_id'],'rule_version':r['row_version'],'bucket':key,'amount':money(amount),**{k:b[k] for k in ledger.AMOUNTS}})
    for key,spec in BUCKETS.items():require(spec[4] or v[key]>=0,'Negative net bucket: '+key)
    sales=v['MERCH_SALES']+v['PROD_SALES'];margin=v['MERCH_SALES']-v['MERCH_COST'];production=v['PROD_SALES']+v['PROD_STOCK']+v['PROD_CAP'];va=margin+production-v['CONSUMPTION'];ebe=va+v['OP_SUBSIDIES']-v['OP_TAX']-v['PERSONNEL'];op=ebe+v['OP_OTHER_IN']-v['OP_OTHER_OUT']+v['OP_REVERSALS']-v['OP_DEPR'];fin=v['FIN_IN']-v['FIN_OUT'];nc=v['NC_IN']-v['NC_OUT'];net=op+fin+nc-v['TAX'];equity=v['EQUITY_BASE']+net
    assets=sum(v[k] for k in ASSET);liabs=sum(v[k] for k in LIAB)+equity
    require(assets==liabs and assets>=0,'Unbalanced analytical statement')
    fp=equity+v['DEBT']+v['STABLE_OTHER'];ai=v['FIXED'];ac=sum(v[k] for k in ('STOCK','CLIENT','OCA','NOCA'));pc=sum(v[k] for k in ('SUPPLIER','OCL','NOCL'));ta=v['CASH_A'];tp=v['CASH_L'];frf=fp-ai;bfg=ac-pc;tn=ta-tp
    require(frf-bfg==tn,'Financial mass identity mismatch')
    products=sum(v[k] for k in ('MERCH_SALES','PROD_SALES','PROD_STOCK','PROD_CAP','OP_SUBSIDIES','OP_OTHER_IN','OP_REVERSALS'))
    charges=sum(v[k] for k in ('MERCH_COST','CONSUMPTION','OP_TAX','PERSONNEL','OP_OTHER_OUT','OP_DEPR'))
    require(products-charges==op,'Operating result mismatch')
    cpc={'operating_income':products,'operating_expenses':charges,'operating_result':op,'financial_income':v['FIN_IN'],'financial_expenses':v['FIN_OUT'],'financial_result':fin,'current_result':op+fin,'noncurrent_income':v['NC_IN'],'noncurrent_expenses':v['NC_OUT'],'noncurrent_result':nc,'pretax_result':op+fin+nc,'income_tax':v['TAX'],'net_result':net,'sales':sales}
    bs={'fixed_assets_net':ai,'current_assets_ex_cash':ac,'cash_assets':ta,'total_assets':assets,'equity_including_result':equity,'permanent_funding':fp,'current_liabilities_ex_cash':pc,'cash_liabilities':tp,'total_liabilities':liabs,'balance_gap':assets-liabs}
    esg={'trade_margin':margin,'production':production,'consumption':v['CONSUMPTION'],'value_added':va,'gross_operating_surplus':ebe,'operating_result':op,'financial_result':fin,'current_result':op+fin,'noncurrent_result':nc,'net_result':net}
    mass={'FP':fp,'AI':ai,'FRF':frf,'AC':ac,'PC':pc,'BFG':bfg,'TA':ta,'TP':tp,'TN':tn}
    f=lambda d:{k:money(n) for k,n in d.items()}
    # Account-level ETIC source data only. No fictional gross flows, maturity schedule or notes.
    etic=[]
    for t in trace:
        code=t['account_code'];families=(('immobilisations',('22','23','24','25','26','27')),('amortissements',('28',)),('provisions',('15','29','39','45','49','59')),('creances',('34',)),('dettes',('14','44')))
        for name,prefix in families:
            if code.startswith(prefix):etic.append({'section_indicative':name,'account_id':t['account_id'],'account_code':code,**{k:t[k] for k in ledger.AMOUNTS}})
    return {'recipe_only':True,'status':'draft','production_authorized':False,'company_id':a['company_id'],'fiscal_year_id':a['fiscal_year_id'],'start_date':start.isoformat(),'end_date':end.isoformat(),'fiscal_year_end':yearend.isoformat(),'full_year':end==yearend,'currency':'MAD','mapping_version':a['mapping_version'],'preclosing_evidence':a['preclosing_evidence'],'source_sha256':digest(source),'note':NOTE,'buckets':f(v),'account_trace':trace,'bilan':f(bs),'cpc':f(cpc),'esg':f(esg),'financial_masses':f(mass),'etic_workpaper':{'status':'documentary_inputs_required','indicative_account_rows':etic,'required_evidence':ETIC_REQUIREMENTS},'caf':None,'autofinancement':None,'funding_gross_flows':None}


def compare(current,previous,reference):
    require(evidence(reference) and current['company_id']==previous['company_id'] and current['fiscal_year_id']!=previous['fiscal_year_id'] and current['full_year'] and previous['full_year'] and ledger.iso(previous['end_date'])+timedelta(days=1)==ledger.iso(current['start_date']),'Consecutive comparable annual scopes required')
    old={x['account_code']:x['bucket'] for x in previous['account_trace']};new={x['account_code']:x['bucket'] for x in current['account_trace']}
    require(all(new[k]==old[k] for k in old.keys()&new.keys()),'Changed classification; restate comparison first')
    signs={'FP':1,'AI':-1,'FRF':1,'AC':-1,'PC':1,'BFG':-1,'TA':-1,'TP':1,'TN':-1};rows=[];delta={}
    for k,s in signs.items():
        n=ledger.cents(current['financial_masses'][k],True);p=ledger.cents(previous['financial_masses'][k],True);d=n-p;delta[k]=d
        rows.append({'code':k,'kind':'subtotal' if k in ('FRF','BFG','TN') else 'mass','current':money(n),'previous':money(p),'variation':money(d),'employment':money(max(-d*s,0)),'resource':money(max(d*s,0))})
    require(delta['FRF']-delta['BFG']==delta['TN'],'Funding variation mismatch')
    subtotal=[r for r in rows if r['kind']=='subtotal'];uses=sum(ledger.cents(r['employment']) for r in subtotal);resources=sum(ledger.cents(r['resource']) for r in subtotal);require(uses==resources,'Unbalanced net variations')
    return {'status':'draft_net_variations_only','comparability_evidence':reference,'current_source_sha256':current['source_sha256'],'previous_source_sha256':previous['source_sha256'],'rows':rows,'total_net_variation_uses':money(uses),'total_net_variation_resources':money(resources),'gross_flows':None,'required_gross_evidence':['CAF documentee','Distributions','Acquisitions et cessions','Augmentations et reductions de capital','Emprunts et remboursements','Autres flux stables justifies'],'note':'Variations nettes uniquement; ne pas additionner masses et sous-totaux. Aucun flux brut inferé.'}


def execute(raw,env=None):
    q=parse(raw);target=base.target_url(env)
    engine=create_engine(target,poolclass=NullPool,hide_parameters=True,connect_args={'connect_timeout':5},isolation_level='REPEATABLE READ')
    try:
        with engine.begin() as conn:
            conn.execute(text("SET LOCAL statement_timeout='60s'"));conn.execute(text("SET LOCAL lock_timeout='10s'"))
            info=conn.execute(text("SELECT current_database(),current_setting('server_version_num')::int,session_user,current_user,pg_has_role(session_user,'diavifin_v5_statement_reader','MEMBER'),rolsuper,rolcreaterole,rolcreatedb,rolbypassrls,rolreplication FROM pg_roles WHERE rolname=session_user")).one()
            require(info[0]==target.database and info[1]>=150000 and info[2]==target.username==info[3] and info[4] and not any(info[5:]),'Restricted individual reader required')
            require(not conn.execute(text("SELECT to_regclass('public.pilot_records') IS NOT NULL")).scalar_one(),'Pilot forbidden')
            def run(a):return build(a,conn.execute(text('SELECT cloud4.statement_source(:company_id,:fiscal_year_id,CAST(:end_date AS date),:mapping_version,:preclosing_evidence)'),a).scalar_one())
            current=run(q['current']);result={'current':current}
            if 'previous' in q:
                previous=run(q['previous']);result.update(previous=previous,funding_table=compare(current,previous,q['comparability_evidence']))
            return result
    finally:engine.dispose()


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--recipe-only',action='store_true',required=True);p.add_argument('--input',type=Path,required=True);a=p.parse_args()
    try:
        require(a.input.is_file() and a.input.stat().st_size<=8192,'Invalid file');load_project_env(ROOT/'.env');print(json.dumps(execute(a.input.read_text(encoding='utf-8')),ensure_ascii=False));return 0
    except Exception:
        print(json.dumps({'status':'blocked_or_failed','production_authorized':False}));return 2


if __name__=='__main__':raise SystemExit(main())
