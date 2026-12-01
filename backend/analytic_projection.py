"""RC32.1C: analytic dimensions, explicit invoice assignments, disposable recipe only."""
from collections import Counter
from datetime import date
from decimal import Decimal
from sqlalchemy import text
from . import legacy_normalization as legacy, normalized_bridge as b, accounting_ledger as ledger

FIELDS={
 'core.establishment':{'code','name','address','city','active'},
 'core.cost_center':{'code','name','parent_id','active'},
 'core.project':{'code','name','establishment_id','cost_center_id','start_date','end_date','budget','status'},
}
REFS={
 'core.establishment':{},'core.cost_center':{'parent_id':'core.cost_center'},
 'core.project':{'establishment_id':'core.establishment','cost_center_id':'core.cost_center'},
 'operations.invoice':{'project_id':'core.project','cost_center_id':'core.cost_center'},
 'operations.invoice_line':{'project_id':'core.project','cost_center_id':'core.cost_center'},
}
META={'source_type','validation_status','row_version','created_at','updated_at'}

def prepare(state,base,company):
    records={r['id']:(f,r) for f,rs in state['rows'].items() for r in rs}
    dims=[];known={};codes=set();defaults=Counter();metadata=Counter()
    def active(f):return [r for r in state['rows'].get(f,[]) if not r.get('deleted')]
    def ref(rid,target):
        if not isinstance(rid,str) or known.get(rid)!=target:raise ValueError('Axe analytique absent, archive, cyclique ou de type incorrect : '+target)
        return rid
    def refs(f,v):return {k:ref(v[k],t) for k,t in REFS[f].items() if not legacy.blank(v.get(k))}
    def add(f,r):
        v=r['values']
        if r.get('company')!=company or r.get('year') not in (None,''):raise ValueError('Axe analytique hors societe ou exercice : '+f)
        if any(k not in FIELDS[f]|META and not legacy.blank(x) for k,x in v.items()):raise ValueError('Champ analytique non mappe non vide : '+f)
        for k in META:
            if not legacy.blank(v.get(k)):metadata[f+'.'+k]+=1
        d={k:legacy.exact(v,k,200) for k in ('code','name')};key=(f,d['code'].casefold())
        if key in codes:raise ValueError('Code analytique duplique : '+f)
        codes.add(key)
        if f!='core.project':
            if legacy.blank(v.get('active')):defaults[f+'.active']+=1;d['active']=True
            elif type(v['active']) is not bool:raise ValueError('Indicateur actif analytique invalide.')
            else:d['active']=v['active']
        if f=='core.establishment':d.update(address=legacy.exact(v,'address',4000,True),city=legacy.exact(v,'city',200,True))
        if f=='core.project':
            status=legacy.exact(v,'status',100,True)
            if status is None:defaults[f+'.status']+=1
            d.update(start_date=b.dt(v,'start_date',True),end_date=b.dt(v,'end_date',True),budget=b.amt(v,'budget',True,True),status=status or 'planned')
            if d['start_date'] and d['end_date'] and d['start_date']>d['end_date']:raise ValueError('Dates du projet inversees.')
        rr=refs(f,v);d.update(source_type='import',validation_status='draft')
        dims.append(dict(table=f,source_id=r['id'],source_status=r['status'],sha256=legacy.sha(r),values=d,references=rr));known[r['id']]=f
    for r in active('core.establishment'):add('core.establishment',r)
    pending={r['id']:r for r in active('core.cost_center')}
    while pending:
        ready=[rid for rid,r in pending.items() if not isinstance(r['values'].get('parent_id'),str) or r['values']['parent_id'] not in pending]
        if not ready:raise ValueError('Cycle dans la hierarchie des centres de couts.')
        for rid in ready:add('core.cost_center',pending.pop(rid))
    for r in active('core.project'):add('core.project',r)
    links=[];recovered=Counter()
    for r in base['rows']:
        f=r['table']
        if f not in ('operations.invoice','operations.invoice_line'):continue
        rr=refs(f,records[r['source_id']][1]['values'])
        links.append({'table':f,'source_id':r['source_id'],'references':{k:rr.get(k) for k in REFS[f]}})
        for k in rr:recovered[f+'.'+k]+=1
    ledger_omitted=Counter()
    for r in active('accounting.journal_line'):
        for k in ('project_id','cost_center_id','establishment_id'):
            if not legacy.blank(r['values'].get(k)):ledger_omitted['accounting.journal_line.'+k]+=1
    return {'dimensions':dims,'links':links,'report':{'dimension_rows':len(dims),'dimension_counts':dict(Counter(r['table'] for r in dims)),'explicit_invoice_links':sum(recovered.values()),'recovered_base_fields':dict(recovered),'defaults_applied':dict(defaults),'source_metadata_not_transferred':dict(metadata),'journal_dimension_fields_not_projected':dict(ledger_omitted),'official_posting':False,'full_migration':False}}

def extend_journal(plan, approved):
    """Map approved journal axes only. Legacy and draft axes remain explicitly omitted."""
    known={r['source_id']:r['table'] for r in plan['dimensions']}
    counts=Counter(); assigned=0
    for line in approved['lines']:
        n=0
        for key,target in ledger.AXES.items():
            rid=line.get(key)
            if not rid:continue
            if known.get(rid)!=target:raise ValueError('Axe du journal absent du plan analytique.')
            counts['accounting.journal_line.'+key]+=1;n+=1
        assigned+=bool(n)
    omitted=plan['report']['journal_dimension_fields_not_projected']
    for key,n in counts.items():
        if omitted.get(key,0)<n:raise ValueError('Couverture analytique du journal incohérente.')
        omitted[key]-=n
        if not omitted[key]:del omitted[key]
    plan['report'].update(explicit_journal_links=sum(counts.values()),journal_lines_assigned=assigned,journal_lines_unassigned=approved['line_count']-assigned,recovered_journal_fields=dict(counts))

def values_for(row,ids,company):
    return {**row['values'],'company_id':company,**{k:ids[row['references'][k]] if k in row['references'] else None for k in REFS[row['table']]}}

def equal(a,e):
    if isinstance(e,date):return a==e or a==e.isoformat()
    if isinstance(e,Decimal):return a is not None and Decimal(str(a))==e
    return a==e

def bound(conn,v):
    return {k:str(x) if isinstance(x,Decimal) else x.isoformat() if isinstance(x,date) else x for k,x in v.items()} if conn.dialect.name=='sqlite' else v

def insert(conn,plan,ids,company,wid,revision):
    for row in plan['dimensions']:
        t=row['table'];v=values_for(row,ids,company)
        target=conn.execute(text(f"INSERT INTO {t} ({','.join(v)}) VALUES ({','.join(':'+k for k in v)}) RETURNING id"),bound(conn,v)).scalar_one();ids[row['source_id']]=target
        conn.execute(text('INSERT INTO pilot_bridge.source_map VALUES (:w,:r,:s,:t,:i,:status,:sha)'),dict(w=wid,r=revision,s=row['source_id'],t=t,i=target,status=row['source_status'],sha=row['sha256']))
    for link in plan['links']:
        if all(rid is None for rid in link['references'].values()):continue
        t=link['table'];v={k:ids[rid] if rid is not None else None for k,rid in link['references'].items()}
        if conn.execute(text(f"UPDATE {t} SET "+','.join(k+'=:'+k for k in v)+' WHERE company_id=:c AND id=:i'),{**v,'c':company,'i':ids[link['source_id']]}).rowcount!=1:raise ValueError('Affectation analytique cible absente.')

def verify(conn,plan,ids,company):
    # All expected rows, including empty assignments; only known SQL identifiers.
    for t in FIELDS:
        rows=[r for r in plan['dimensions'] if r['table']==t]
        actual=conn.execute(text(f'SELECT id FROM {t} WHERE company_id=:c'),{'c':company}).scalars().all()
        if set(actual)!={ids[r['source_id']] for r in rows} or len(actual)!=len(rows):raise ValueError('Identites des axes cibles divergentes : '+t)
        for row in rows:
            v=values_for(row,ids,company);got=conn.execute(text(f"SELECT {','.join(v)} FROM {t} WHERE id=:i AND company_id=:c"),dict(i=ids[row['source_id']],c=company)).mappings().one_or_none()
            if got is None or any(not equal(got[k],x) for k,x in v.items()):raise ValueError('Contenu analytique cible divergent : '+t)
    for link in plan['links']:
        t=link['table'];v={k:ids[rid] if rid is not None else None for k,rid in link['references'].items()}
        got=conn.execute(text(f"SELECT {','.join(v)} FROM {t} WHERE id=:i AND company_id=:c"),dict(i=ids[link['source_id']],c=company)).mappings().one_or_none()
        if got is None or any(got[k]!=x for k,x in v.items()):raise ValueError('Affectation analytique cible divergente : '+t)
    return {'dimension_rows_verified':len(plan['dimensions']),'invoice_rows_verified':len(plan['links']),'explicit_links_verified':plan['report']['explicit_invoice_links']}
