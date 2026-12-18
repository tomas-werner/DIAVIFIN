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


def _expected(conn,plan,org,companies,periods,*,sealed_workspace=None,projected=False):
    out=[]
    if len(set(companies.values()))!=len(companies):raise ValueError('Aliased target company')
    used=sorted({r[k] for r in plan['rows'] for k in ('workspace_id','counterparty_workspace_id')})
    codes={w:f'INTERCO_FIXTURE_{i}' for i,w in enumerate(used,1)}
    if projected:
        codes={w:plan['companies'][w]['company']['values']['code'] for w in used}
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


def _anchors(conn, plan, workspaces, participants):
    """Match both endpoints through independent, revision-bound manifests."""
    companies, periods, organizations = {}, {}, set()
    for wid in sorted(participants):
        info = plan['companies'][wid]
        item = workspaces[wid]
        manifest = conn.execute(text('SELECT company_id,source_revision,source_state_sha256 '
            'FROM pilot_bridge.projection_manifest WHERE workspace_id=:w'), {'w':wid}).one_or_none()
        if (manifest is None or manifest.source_revision != item['revision']
                or manifest.source_state_sha256 != b.state_digest(item['state'])):
            raise ValueError('Missing or stale intercompany projection')
        companies[wid] = manifest.company_id
        by_source = {r.source_id:r for r in conn.execute(text(
            'SELECT * FROM pilot_bridge.source_map WHERE workspace_id=:w'), {'w':wid})}
        ids = {}
        for row in (info['company'], *info['years'].values(), *info['periods'].values()):
            sid, table = row['source_id'], row['table']
            link = by_source.get(sid)
            if (not link or link.source_revision != item['revision'] or link.target_table != table
                    or link.row_sha256 != row['sha256'] or link.source_status != row['source_status']):
                raise ValueError('Invalid company or period provenance')
            target = conn.execute(text('SELECT * FROM '+table+' WHERE id=:i'),
                                  {'i':link.target_id}).mappings().one_or_none()
            values = {**row['values'], **{k:ids[v] for k,v in row['references'].items()}}
            if target is None or any(not rb.equal(target[k], v) for k,v in values.items()):
                raise ValueError('Company or period differs from source')
            ids[sid] = link.target_id
            if table == 'core.company':
                if link.target_id != manifest.company_id:
                    raise ValueError('Foreign company identity')
                organizations.add(target['organization_id'])
            elif table == 'core.period':
                periods[wid,sid] = link.target_id
    if len(organizations) != 1 or len(set(companies.values())) != len(companies):
        raise ValueError('Companies must be distinct and share one target organization')
    return organizations.pop(), companies, periods


def _complete_plan(workspaces, workspace, binding):
    plan = prepare(workspaces, binding)
    counts = plan['report']['counts']
    used = {r[k] for r in plan['rows'] for k in ('workspace_id','counterparty_workspace_id')}
    if (workspace not in used or len(plan['rows']) + counts.get('archived_preserve', 0) != counts['source_rows']
            or plan['report']['explicit_bindings'] != len({(r['workspace_id'],r['counterparty_workspace_id'])
                                                           for r in plan['rows']})):
        raise ValueError('Incomplete transaction set or unused company binding')
    return plan, used


_IDENTITY = """workspace_id text NOT NULL, company_id bigint NOT NULL, source_revision bigint NOT NULL,
    counterparty_workspace text NOT NULL, counterparty_id bigint NOT NULL, counterparty_revision bigint NOT NULL,
    source_token text PRIMARY KEY CHECK(length(source_token)=64),
    row_sha256 text NOT NULL CHECK(length(row_sha256)=64),
    binding_sha256 text NOT NULL CHECK(length(binding_sha256)=64),
    target_id bigint NOT NULL UNIQUE, CHECK(company_id<>counterparty_id),
    FOREIGN KEY(workspace_id,company_id) REFERENCES pilot_bridge.projection_manifest(workspace_id,company_id),
    FOREIGN KEY(counterparty_workspace,counterparty_id) REFERENCES pilot_bridge.projection_manifest(workspace_id,company_id),
    FOREIGN KEY(company_id,target_id) REFERENCES sector.intercompany_transaction(company_id,id)"""


def _project(conn, snap, workspace, write, *, binding):
    from . import archive_projection
    items = snap['workspaces']
    plan, used = _complete_plan(items, workspace, binding)
    org, companies, periods = _anchors(conn, plan, items, used)
    values = _expected(conn, plan, org, companies, periods, projected=True)
    if write:
        if conn.execute(text('SELECT count(*) FROM '+FORM)).scalar_one():
            raise ValueError('Intercompany target not empty')
        for value in values:
            _insert(conn, FORM, value)
        if _anchors(conn, plan, items, used) != (org, companies, periods):
            raise ValueError('Intercompany anchors changed during insertion')
    # Rebuild identities from the scoped business key. Local source IDs,
    # period labels and reference numbers can repeat in other workspaces.
    keys = ('company_id','counterparty_company_id','transaction_type','reference')
    actual = conn.execute(text('SELECT id,'+','.join(keys)+' FROM '+FORM)).all()
    ids = {tuple(row[1:]):row[0] for row in actual}
    if len(ids) != len(actual) or len(ids) != len(values):
        raise ValueError('Duplicate or unexpected intercompany row')
    expected, links = {}, []
    for row, value in zip(plan['rows'], values, strict=True):
        target = ids.pop(tuple(value[k] for k in keys), None)
        if target is None:
            raise ValueError('Intercompany transaction absent or reassigned')
        expected[target] = value
        wid, other = row['workspace_id'], row['counterparty_workspace_id']
        links.append(dict(workspace_id=wid, company_id=companies[wid], source_revision=items[wid]['revision'],
            counterparty_workspace=other, counterparty_id=companies[other], counterparty_revision=items[other]['revision'],
            source_token=b.state_digest(row['key']), row_sha256=row['row_sha256'],
            binding_sha256=plan['binding_sha256'], target_id=target))
    if write:
        archive_projection.seal_rows(conn, 'intercompany', _IDENTITY, links)
    proof = verify(conn, org, expected)
    digest = archive_projection.verify_seal(conn, 'intercompany', links)
    return dict(**proof, companies_verified=len(used), mapping_sha256=digest, scope_legally_verified=False,
                reciprocal_matching_certified=False, eliminations_generated=False,
                approvals_transferred=False, production_authorized=False)


def verify_from_archive(engine, archive, scratch, source, workspace, expected_revision, binding):
    from functools import partial
    from . import archive_projection
    return archive_projection.verify(engine, 'intercompany', partial(_project, binding=binding),
                                     archive, scratch, source, workspace, expected_revision)


def publish_from_archive(engine, archive, scratch, source, workspace, expected_revision, binding, *,
                         confirm_disposable=False):
    from functools import partial
    from . import archive_projection
    return archive_projection.publish(engine, 'intercompany', partial(_project, binding=binding),
                                      archive, scratch, source, workspace, expected_revision,
                                      confirm_disposable=confirm_disposable)
