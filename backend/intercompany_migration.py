"""RC22: private, explicit multisociety mapping and disposable SQL rehearsal.
No legal consolidation perimeter, approval, eliminations, posting or ACL grants.
The ordinary application and preservation reports remain read-only.
"""
from collections import Counter, defaultdict
from decimal import Decimal
import os
import re
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import make_url
from . import normalized_bridge as b, legacy_normalization as legacy
from . import analysis_projection as a, migration_readback as rb
from .reference_migration import fixture_values

FORM = 'sector.intercompany_transaction'
SPEC = dict(period_id='t!', counterparty_company_id='t!', transaction_type='t!', reference='t!',
            transaction_date='d!', amount='a!', currency_code='c!', fx_rate_to_base='x')
FIELDS = frozenset(SPEC) | {'elimination_reference','source_document_id','source_type','validation_status','row_version','created_at','updated_at'}
COLS = ('company_id','period_id','counterparty_company_id','transaction_type','reference','transaction_date','amount','currency_code','fx_rate_to_base','elimination_reference','source_type','source_document_id','validation_status','created_by','updated_by','deleted_at','row_version')
VALID_STATUS = {'draft','submitted','reviewed','approved','rejected'}


def ident(x):
    if not isinstance(x,str) or not x or x.strip()!=x or '\x00' in x or len(x)>512:
        raise ValueError('Invalid explicit company reference')
    return x


def digest(workspaces):
    if not isinstance(workspaces,dict):raise ValueError('Invalid frozen workspace inventory')
    for wid,item in workspaces.items():
        ident(wid)
        if type(item['revision']) is not int or not 0<=item['revision']<=2147483647:raise ValueError('Invalid revision')
    return b.state_digest(workspaces)


def _company_plans(workspaces):
    """Use existing company/period validation, never join local IDs globally."""
    plans={}; blocked=set()
    for wid,item in sorted(workspaces.items()):
        try:
            p=legacy.prepare(item['state'],wid,item['revision'])
            base=p['base']['rows']; companies=[r for r in base if r['table']=='core.company']
            if len(companies)!=1 or companies[0]['values']['active'] is not True:raise ValueError('Inactive company')
            plans[wid]={'company':companies[0], 'periods':{r['source_id']:r for r in base if r['table']=='core.period'},
                        'years':{r['source_id']:r for r in base if r['table']=='core.fiscal_year'}}
        except (ValueError,TypeError,KeyError,ArithmeticError,OverflowError):blocked.add(wid)
    # Within one synthetic target organization, duplicate codes/ICE cannot be resolved by guessing.
    for k in ('code','ice'):
        groups=defaultdict(list)
        for wid,p in plans.items():
            value=p['company']['values'].get(k)
            if value:groups[value.casefold()].append(wid)
        for group in groups.values():
            if len(group)>1:blocked.update(group)
    return {wid:p for wid,p in plans.items() if wid not in blocked},blocked


def prepare(workspaces, binding=None):
    """Binding belongs to the exact full source, and is an operator declaration only.
    Each local counterparty token is scoped by its source workspace. No matching
    by company name, local ID, group label or ICE. Reports export counts only.
    """
    sha=digest(workspaces); plans,blocked=_company_plans(workspaces); links={}
    if binding is not None:
        if not isinstance(binding,dict) or set(binding)!={'source_sha256','scope_reference','links'} or binding['source_sha256']!=sha or not isinstance(binding['links'],list):
            raise ValueError('Missing or stale multisociety binding')
        ident(binding['scope_reference']); targets=set()
        for link in binding['links']:
            if not isinstance(link,dict) or set(link)!={'workspace_id','company_source_id','counterparty_token','counterparty_workspace_id','counterparty_source_id'}:
                raise ValueError('Invalid counterparty binding contract')
            w,c,t,other,oc=(ident(link[k]) for k in ('workspace_id','company_source_id','counterparty_token','counterparty_workspace_id','counterparty_source_id'))
            if w==other or t==c or w not in plans or other not in plans or plans[w]['company']['source_id']!=c or plans[other]['company']['source_id']!=oc:
                raise ValueError('Self, absent or ambiguous company binding')
            if (w,t) in links or (w,other) in targets:raise ValueError('Ambiguous counterparty binding')
            links[w,t]=other; targets.add((w,other))
    counts=Counter(); candidates=[]; duplicate_groups=defaultdict(list); reasons={}; raw_rows={}
    for wid,item in sorted(workspaces.items()):
        for r in item['state']['rows'].get(FORM,[]):
            rid=ident(r['id']);key=(wid,rid)
            if key in raw_rows:raise ValueError('Duplicate transaction source identity')
            raw_rows[key]=r;counts['source_rows']+=1
            if r.get('deleted'):reasons[key]='archived_preserve';continue
            v=r['values']
            # Include malformed rows in collision detection when their key can be read.
            if all(isinstance(v.get(k),str) and v[k] for k in ('counterparty_company_id','transaction_type','reference')):
                token=v['counterparty_company_id']; target=('mapped',links[wid,token]) if (wid,token) in links else ('unresolved',token)
                duplicate_groups[wid,target,v['transaction_type'],v['reference']].append(key)
            if wid in blocked:reasons[key]='company_preserve';continue
            try:
                p=plans[wid]; company=p['company']; period=p['periods'].get(ident(v['period_id']))
                if r.get('company')!=company['source_id'] or not period or period['references']['fiscal_year_id']!=r.get('year'):
                    raise ValueError('Period or company scope mismatch')
                if r.get('status') not in VALID_STATUS or any(k not in FIELDS and not legacy.blank(x) for k,x in v.items()):
                    raise ValueError('Unsupported status or field')
                data={k:a.convert(v,k,kind) for k,kind in SPEC.items()}
                token=ident(data.pop('counterparty_company_id'));pid=data.pop('period_id')
                if token==company['source_id'] or not period['values']['start_date']<=data['transaction_date']<=period['values']['end_date']:
                    raise ValueError('Self link or date outside period')
                if data['currency_code']==company['values']['currency_code']:
                    if data['fx_rate_to_base'] is None:data['fx_rate_to_base']=Decimal(1)
                    elif data['fx_rate_to_base']!=1:raise ValueError('Functional currency rate')
                elif data['fx_rate_to_base'] is None:raise ValueError('Missing foreign rate')
            except (ValueError,TypeError,KeyError,ArithmeticError,OverflowError):
                reasons[key]='invalid_preserve';continue
            if not legacy.blank(v.get('source_document_id')) or not legacy.blank(v.get('elimination_reference')):
                reasons[key]='document_or_elimination_preserve';continue
            if (wid,token) not in links:reasons[key]='binding_required_preserve';continue
            reasons[key]='candidate_rows'
            candidates.append({'key':key,'workspace_id':wid,'counterparty_workspace_id':links[wid,token],'period_id':pid,
                               'row_sha256':legacy.sha(r),'source_status':r['status'],'values':data})
    for keys in duplicate_groups.values():
        if len(keys)>1:
            for k in keys:reasons[k]='duplicate_reference_preserve'
    candidates=[r for r in candidates if reasons[r['key']]=='candidate_rows']
    counts.update(reasons.values())
    if counts['source_rows']!=sum(v for k,v in counts.items() if k!='source_rows') or counts['candidate_rows']!=len(candidates):raise ValueError('Unreconciled intercompany inventory')
    report={'scope':'private_intercompany_inventory','workspace_count':len(workspaces),'blocked_company_count':len(blocked),
            'counts':dict(counts),'explicit_bindings':len(links),'rows_migrated':0,'all_rows_preserved':True,
            'scope_legally_verified':False,'reciprocal_matching_certified':False,'eliminations_generated':False,
            'approvals_transferred':False,'production_authorized':False,'source_of_truth':'pilot_register'}
    return {'companies':plans,'rows':candidates,'report':report,'source_sha256':sha,
            'binding_sha256':b.state_digest(binding) if binding is not None else None}


def inventory(workspaces):
    return prepare(workspaces)['report']


def _insert(conn,table,v):
    cols=tuple(v); sql=f'INSERT INTO {table} ({",".join(cols)}) VALUES ({",".join(":"+k for k in cols)}) RETURNING id'
    return conn.execute(text(sql),fixture_values(v,conn.dialect.name)).scalar_one()


def _synthetic_targets(conn,plan,*,additional_workspaces=()):
    """Create new fixture entities only, never attach to an existing company's data."""
    org=_insert(conn,'core.organization',{'code':'RC22_INTERCO_RECIPE','name':'Synthetic intercompany recipe'})
    mapping={}; periods={}
    used={r[k] for r in plan['rows'] for k in ('workspace_id','counterparty_workspace_id')}
    extra=set(additional_workspaces)-used
    if not extra <= set(plan['companies']):raise ValueError('Unresolved additional company')
    for i,w in enumerate(sorted(used)+sorted(extra),1):
        p=plan['companies'][w];co=p['company']['values']; c=_insert(conn,'core.company',{'organization_id':org,'code':f'INTERCO_FIXTURE_{i}','legal_name':f'Synthetic company {i}','currency_code':co['currency_code'],'country_code':co['country_code'],'accounting_standard':co['accounting_standard'],'active':True})
        mapping[w]=c;years={}
        for sid,y in p['years'].items():years[sid]=_insert(conn,'core.fiscal_year',{'company_id':c,**y['values']})
        for sid,period in p['periods'].items():periods[w,sid]=_insert(conn,'core.period',{'company_id':c,'fiscal_year_id':years[period['references']['fiscal_year_id']],**period['values']})
    return org,mapping,periods


def _expected(conn,plan,org,companies,periods,*,sealed_workspace=None):
    out=[]
    if len(set(companies.values()))!=len(companies):raise ValueError('Aliased target company')
    used=sorted({r[k] for r in plan['rows'] for k in ('workspace_id','counterparty_workspace_id')})
    codes={w:f'INTERCO_FIXTURE_{i}' for i,w in enumerate(used,1)}
    if sealed_workspace in codes:codes[sealed_workspace]=plan['companies'][sealed_workspace]['company']['values']['code']
    if set(companies)!=set(used):raise ValueError('Target company coverage mismatch')
    for r in plan['rows']:
        w,other=r['workspace_id'],r['counterparty_workspace_id'];c,cp=companies[w],companies[other];pid=periods[w,r['period_id']]
        if c==cp:raise ValueError('Self target company')
        for wid,cid in ((w,c),(other,cp)):
            row=conn.execute(text('SELECT organization_id,code,currency_code,active FROM core.company WHERE id=:id'),{'id':cid}).mappings().one()
            if row['organization_id']!=org or row['code']!=codes[wid] or row['currency_code']!=plan['companies'][wid]['company']['values']['currency_code'] or not row['active']:
                raise ValueError('Target organization/currency mismatch')
        actual=conn.execute(text('SELECT p.company_id,p.label,p.period_type,p.start_date,p.end_date,p.closed,p.fiscal_year_id,y.company_id AS year_company,y.label AS year_label,y.start_date AS year_start,y.end_date AS year_end,y.closed AS year_closed FROM core.period p JOIN core.fiscal_year y ON y.id=p.fiscal_year_id WHERE p.id=:id'),{'id':pid}).mappings().one()
        expected=plan['companies'][w]['periods'][r['period_id']]; y=plan['companies'][w]['years'][expected['references']['fiscal_year_id']]['values']
        if actual['company_id']!=c or actual['year_company']!=c or actual['closed'] or actual['year_closed'] or not all(rb.equal(actual[k],expected['values'][k]) for k in ('label','period_type','start_date','end_date')) or actual['year_label']!=y['label'] or not rb.equal(actual['year_start'],y['start_date']) or not rb.equal(actual['year_end'],y['end_date']):raise ValueError('Target period mismatch')
        out.append({'company_id':c,'period_id':pid,'counterparty_company_id':cp,**r['values'],'elimination_reference':None,'source_type':'import','source_document_id':None,'validation_status':'draft','created_by':None,'updated_by':None,'deleted_at':None,'row_version':1})
    return out


def verify(conn,org,expected):
    actual=conn.execute(text(f'SELECT t.id,{",".join("t."+k for k in COLS)} FROM {FORM} t JOIN core.company c ON c.id=t.company_id WHERE c.organization_id=:org'),{'org':org}).mappings().all()
    if len(actual)!=len(expected) or {r['id'] for r in actual}!=set(expected):raise ValueError('Intercompany readback cardinality')
    for row in actual:
        if any(not rb.equal(row[k],v) for k,v in expected[row['id']].items()):raise ValueError('Intercompany readback divergence')
    return {'rows_checked':len(actual),'fields_checked':len(actual)*len(COLS)}


def _rehearse(conn,plan):
    org,companies,periods=_synthetic_targets(conn,plan)
    expected={_insert(conn,FORM,v):v for v in _expected(conn,plan,org,companies,periods)}
    return verify(conn,org,expected)


def postgres_synthetic(workspaces,binding,url):
    """Explicit local disposable PG only; the transaction always rolls back."""
    u=make_url(url)
    if os.getenv('DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST')!='1' or u.drivername!='postgresql+psycopg' or not re.fullmatch(r'diavifin_test_[a-z0-9_]{1,40}',u.database or '') or u.host!='127.0.0.1' or u.query:
        raise ValueError('Local disposable PostgreSQL recipe required')
    plan=prepare(workspaces,binding); engine=create_engine(u,hide_parameters=True)
    try:
        with engine.connect() as conn:
            tx=conn.begin()
            try:
                if conn.execute(text('SELECT current_database()')).scalar_one()!=u.database or any(n.startswith('pilot_') for n in inspect(conn).get_table_names(schema='public')):raise ValueError('Invalid synthetic target')
                proof=_rehearse(conn,plan)
            finally:tx.rollback()
        return {**proof,'rolled_back':True,'postgresql_executed':True,'production_authorized':False}
    finally:engine.dispose()
