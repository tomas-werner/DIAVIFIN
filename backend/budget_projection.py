"""RC32.1F: disposable budget projection with exact SQL readback.
No posting, status promotion, FX conversion or HTTP access to target tables.
"""
from collections import Counter, defaultdict
from decimal import Decimal
from fastapi import HTTPException
from sqlalchemy import text
from . import analytic_budget as budget, analytic_projection as analytic, accounting_ledger as l, legacy_normalization as legacy, normalized_bridge as b, planning_controls as pc

SCENARIO='planning.scenario'
LINE='planning.budget_line'
REFS={SCENARIO:{'base_period_id':'core.period'},LINE:{'scenario_id':SCENARIO,'period_id':'core.period','account_id':'accounting.account','project_id':'core.project','cost_center_id':'core.cost_center'}}
FIELDS={SCENARIO:set('code label scenario_type revision start_date end_date notes'.split()),LINE:set('plan_type amount currency_code fx_rate_to_base justification'.split())}
WORK={'draft','submitted','reviewed','approved'}
OPTIONAL={SCENARIO:{'base_period_id'},LINE:{'project_id','cost_center_id'}}
MAX_SLICES=100


def prepare(state,base,dimensions,cid,revision):
    records={r['id']:(f,r) for f,rs in state['rows'].items() for r in rs}
    known={r['source_id']:r['table'] for r in base['rows']+dimensions}
    rows=[];scenarios={};seen=set();slices=set();meta=Counter();excluded=Counter()
    def ref(rid,form):
        if not isinstance(rid,str) or known.get(rid)!=form:raise ValueError('Reference budgetaire absente ou non projetee : '+form)
        r=records[rid][1]
        if r.get('deleted') or r.get('company')!=cid:raise ValueError('Reference budgetaire hors societe ou archivee.')
        return r
    def horizon(r):
        v=r['values'];start,end=pc.when(v.get('start_date')),pc.when(v.get('end_date'))
        if start>end:raise ValueError('Horizon budgetaire inverse.')
        return start,end
    def add(form,r,v,rr):
        rows.append(dict(table=form,source_id=r['id'],source_status=r['status'],sha256=legacy.sha(r),values={**v,'source_type':'import','validation_status':'draft'},references=rr));known[r['id']]=form
    try:
        for form in (SCENARIO,LINE):
            for r in state['rows'].get(form,[]):
                if r.get('deleted'):continue
                if r.get('status') not in WORK:
                    excluded[form]+=1;continue
                if r.get('company')!=cid:raise ValueError('Budget hors societe.')
                v=r['values'];yr=ref(r.get('year'),'core.fiscal_year');ys,ye=horizon(yr)
                if any(k not in FIELDS[form]|set(REFS[form])|analytic.META and not legacy.blank(x) for k,x in v.items()):raise ValueError('Champ budgetaire non mappe non vide : '+form)
                for k in analytic.META:
                    if not legacy.blank(v.get(k)):meta[form+'.'+k]+=1
                rr={}
                for k,t in REFS[form].items():
                    if k in OPTIONAL[form] and legacy.blank(v.get(k)):continue
                    ref(v.get(k),t);rr[k]=v[k]
                if form==SCENARIO:
                    start,end=horizon(r)
                    if not ys<=start<=end<=ye:raise ValueError('Scenario hors exercice.')
                    code=legacy.exact(v,'code',200);label=legacy.exact(v,'label',4000);rev=b.posint(v,'revision');typ=v.get('scenario_type')
                    if typ not in {'base','optimistic','pessimistic','stress','custom'}:raise ValueError('Type de scenario invalide.')
                    key=(form,code,rev)
                    d=dict(code=code,label=label,revision=rev,scenario_type=typ,start_date=start,end_date=end,notes=legacy.exact(v,'notes',4000,True))
                    scenarios[r['id']]=r
                else:
                    p=ref(rr['period_id'],'core.period');ps,pe=horizon(p);s=scenarios[rr['scenario_id']];ss,se=horizon(s)
                    if p.get('year')!=yr['id'] or p['values'].get('fiscal_year_id')!=yr['id'] or not ys<=ps<=pe<=ye or not ss<=ps<=pe<=se:raise ValueError('Periode budgetaire hors horizon ou exercice.')
                    typ=v.get('plan_type')
                    if typ not in {'budget','forecast'}:raise ValueError('Type de plan invalide.')
                    # Same base-unit contract as the RC32.1E comparator; never convert automatically.
                    co=records[cid][1];pc.same_unit(v,co)
                    if co['values'].get('currency_code')!='MAD' or v.get('currency_code')!='MAD' or Decimal(str(v['fx_rate_to_base']))!=1:raise ValueError('Budget non comparable en MAD.')
                    budget.key(records,r,cid)
                    d=dict(plan_type=typ,amount=pc.amount(v.get('amount')),currency_code='MAD',fx_rate_to_base=Decimal(1),justification=legacy.exact(v,'justification',4000,True))
                    key=(form,*(rr.get(k) for k in REFS[form]),typ)
                    slices.add((rr['scenario_id'],rr['period_id'],typ))
                if key in seen:raise ValueError('Grain budgetaire duplique.')
                seen.add(key);add(form,r,d,rr)
        if len(slices)>MAX_SLICES:raise ValueError('Trop de combinaisons scenario/periode/type pour la recette budgetaire.')
        reports=[]
        for sid,pid,typ in sorted(slices):
            for scope in ('working','approved') if scenarios[sid]['status']=='approved' else ('working',):
                reports.append(budget.report(state,cid,budget.Request(revision=revision,scenario_id=sid,period_id=pid,plan_type=typ,budget_scope=scope)))
    except HTTPException as exc:raise ValueError('Budget non projetable : '+str(exc.detail)) from None
    return {'rows':rows,'comparisons':reports,'report':{'scenario_rows':sum(r['table']==SCENARIO for r in rows),'budget_rows':sum(r['table']==LINE for r in rows),'source_status_counts':dict(Counter(r['source_status'] for r in rows)),'excluded_status_rows':dict(excluded),'source_metadata_not_transferred':dict(meta),'comparison_slices':len(reports),'approvals_transferred':False,'production_authorized':False}}


def values(row,ids,company):
    return {**row['values'],'company_id':company,**{k:ids[row['references'][k]] if k in row['references'] else None for k in REFS[row['table']]}}


def insert(conn,plan,ids,company,wid,revision):
    for row in plan['rows']:
        t=row['table'];v=values(row,ids,company)
        target=conn.execute(text(f"INSERT INTO {t} ({','.join(v)}) VALUES ({','.join(':'+k for k in v)}) RETURNING id"),analytic.bound(conn,v)).scalar_one();ids[row['source_id']]=target
        conn.execute(text('INSERT INTO pilot_bridge.source_map VALUES (:w,:r,:s,:t,:i,:status,:sha)'),dict(w=wid,r=revision,s=row['source_id'],t=t,i=target,status=row['source_status'],sha=row['sha256']))


def read_comparison(conn,wid,revision,company,scenario,period,year,plan_type,scope):
    """Internal readback on the disposable transaction; never exposed as HTTP.
    Use exact Decimal sums, not binary-float SQL aggregates on the SQLite adapter.
    """
    args=dict(w=wid,r=revision,c=company,s=scenario,p=period,y=year,typ=plan_type)
    bs=conn.execute(text('''SELECT b.account_id,b.project_id,b.cost_center_id,b.amount,m.source_id,m.source_status,a.code
      FROM planning.budget_line b JOIN pilot_bridge.source_map m ON m.workspace_id=:w AND m.source_revision=:r AND m.target_table='planning.budget_line' AND m.target_id=b.id
      JOIN accounting.account a ON a.company_id=b.company_id AND a.id=b.account_id
      WHERE b.company_id=:c AND b.scenario_id=:s AND b.period_id=:p AND b.plan_type=:typ AND b.deleted_at IS NULL'''),args).mappings().all()
    lines=conn.execute(text('''SELECT l.account_id,l.project_id,l.cost_center_id,l.debit,l.credit,l.source_line_id,l.account_code
      FROM ledger_projection.line l JOIN ledger_projection.entry e ON e.workspace_id=l.workspace_id AND e.company_id=l.company_id AND e.revision=l.revision AND e.source_entry_id=l.source_entry_id
      JOIN core.period ep ON ep.company_id=e.company_id AND ep.id=e.period_id
      JOIN core.period p ON p.company_id=e.company_id AND p.id=:p
      WHERE l.workspace_id=:w AND l.company_id=:c AND l.revision=:r AND ep.fiscal_year_id=:y AND p.fiscal_year_id=:y AND e.accounting_date BETWEEN p.start_date AND p.end_date'''),args).mappings().all()
    def k(r):return tuple(r[x] for x in ('account_id','project_id','cost_center_id'))
    budgets={};actual=defaultdict(lambda:[Decimal(0),Decimal(0),[]])
    for r in bs:
        if r['code'][:1] not in ('6','7') or r['source_status'] not in WORK or scope=='approved' and r['source_status']!='approved':continue
        key=k(r)
        if key in budgets:raise ValueError('Grain SQL budgetaire duplique.')
        budgets[key]=(Decimal(str(r['amount'])),r['source_id'],r['source_status'])
    for r in lines:
        if r['account_code'][:1] not in ('6','7'):continue
        a=actual[k(r)];a[0]+=Decimal(str(r['debit']));a[1]+=Decimal(str(r['credit']));a[2].append(r['source_line_id'])
    return {key:(budgets.get(key),None if key not in actual else (actual[key][0],actual[key][1],tuple(sorted(actual[key][2])))) for key in set(budgets)|set(actual)}


def verify(conn,plan,ids,company,wid,revision):
    for t in FIELDS:
        rows=[r for r in plan['rows'] if r['table']==t]
        found=conn.execute(text(f'SELECT id FROM {t} WHERE company_id=:c'),dict(c=company)).scalars().all()
        if len(found)!=len(rows) or set(found)!={ids[r['source_id']] for r in rows}:raise ValueError('Identites budgetaires cibles divergentes : '+t)
        for r in rows:
            v=values(r,ids,company);got=conn.execute(text(f"SELECT {','.join(v)},deleted_at FROM {t} WHERE id=:i AND company_id=:c"),dict(i=ids[r['source_id']],c=company)).mappings().one_or_none()
            if got is None or got['deleted_at'] is not None or any(not analytic.equal(got[k],x) for k,x in v.items()):raise ValueError('Contenu budgetaire cible divergent : '+t)
    count=0
    for report in plan['comparisons']:
        q=report['request'];got=read_comparison(conn,wid,revision,company,ids[q['scenario_id']],ids[q['period_id']],ids[report['year_id']],q['plan_type'],q['budget_scope']);expected={}
        for r in report['rows']:
            key=tuple(ids[r[k]] if r[k] else None for k in ('account_id','project_id','cost_center_id'))
            bv=None if r['budget'] is None else (Decimal(r['budget']),r['budget_id'],r['budget_status']);av=None if r['actual'] is None else (Decimal(r['actual_debit']),Decimal(r['actual_credit']),tuple(r['actual_line_ids']))
            expected[key]=(bv,av)
        if got!=expected:raise ValueError('Rapprochement budget/journal SQL divergent.')
        count+=len(expected)
    return dict(scenario_rows_verified=plan['report']['scenario_rows'],budget_rows_verified=plan['report']['budget_rows'],comparisons_verified=len(plan['comparisons']),comparison_rows_verified=count)
