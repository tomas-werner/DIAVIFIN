"""Documentary contract projection in the existing disposable unified recipe.

Preserve source identifiers and explicit links, not approvals or unverified
documents. An unsupported or inconsistent record remains in the source;
coverage and preserved-field counts make the omission visible.
"""
from collections import Counter
from sqlalchemy import text
from . import normalized_bridge as b, legacy_normalization as legacy
from . import analytic_projection as analytic, business_cycle as bc

TABLE='operations.contract'
INVOICE='operations.invoice'
FIELDS={'party_id','reference','contract_type','start_date','end_date','amount',
        'currency_code','terms','guarantee_note','project_id'}
META={'source_type','source_document_id','validation_status','row_version',
      'created_at','updated_at'}
STAGES={'draft','submitted','reviewed','approved'}


def prepare(state,base,dimensions,company):
    records={r['id']:(f,r) for f,rs in state['rows'].items() for r in rs}
    projected={r['source_id']:r['table'] for r in base['rows']+dimensions}
    candidates=[r for r in state['rows'].get(TABLE,[]) if not r.get('deleted')]
    counts=Counter(r['values']['reference'].strip().casefold()
                   for r in candidates if isinstance(r['values'].get('reference'),str))
    rows=[]; preserved=Counter(); metadata=Counter(); mapped={}
    def ref(rid,form,optional=False):
        if optional and legacy.blank(rid):return None
        if not isinstance(rid,str) or projected.get(rid)!=form:
            raise ValueError('reference_not_projected')
        record=records[rid][1]
        if record.get('company')!=company or record.get('deleted'):
            raise ValueError('reference_outside_company')
        return rid
    for r in candidates:
        v=r['values']
        try:
            if r.get('company')!=company or r.get('status') not in STAGES:
                raise ValueError('contract_scope')
            if not legacy.blank(r.get('year')):ref(r['year'],'core.fiscal_year')
            if any(k not in FIELDS|META and not legacy.blank(x) for k,x in v.items()):
                raise ValueError('unsupported_contract_field')
            reference=legacy.exact(v,'reference',250)
            if counts[reference.casefold()]!=1:raise ValueError('duplicate_reference')
            kind=b.enum(v,'contract_type',{'sale','purchase','other'})
            party=ref(v.get('party_id'),'operations.party')
            pv=records[party][1]['values']
            if (kind=='purchase' and not bc.truth(pv.get('is_supplier'))) or (kind=='sale' and not bc.truth(pv.get('is_customer'))):
                raise ValueError('party_role_mismatch')
            project=ref(v.get('project_id'),'core.project',True)
            start=b.dt(v,'start_date');end=b.dt(v,'end_date',True)
            if end is not None and end<start:raise ValueError('contract_dates')
            value=dict(reference=reference,contract_type=kind,start_date=start,end_date=end,
                       amount=b.amt(v,'amount',True,True),currency_code=b.enum(v,'currency_code',b.CURRENCIES),
                       terms=legacy.exact(v,'terms',10000,True),
                       guarantee_note=legacy.exact(v,'guarantee_note',10000,True),
                       source_type='import',validation_status='draft')
            references={'party_id':party}
            if project:references['project_id']=project
            row=dict(table=TABLE,source_id=r['id'],source_status=r['status'],
                     sha256=legacy.sha(r),values=value,references=references)
        except (ValueError,TypeError,KeyError,OverflowError):
            # Keep source, report category rather than exposing private values.
            preserved['incomplete_or_inconsistent_contract']+=1
            continue
        rows.append(row);mapped[r['id']]=row
        for k in META:
            if not legacy.blank(v.get(k)):metadata[TABLE+'.'+k]+=1
        if not legacy.blank(r.get('year')):metadata[TABLE+'.source_fiscal_year']+=1
    links=[];unlinked=Counter()
    for source in base['rows']:
        if source['table']!=INVOICE:continue
        r=records[source['source_id']][1];v=r['values'];rid=v.get('contract_id')
        if legacy.blank(rid):continue
        ct=mapped.get(rid) if isinstance(rid,str) else None
        if not ct:
            unlinked['contract_not_projected']+=1;continue
        cv=ct['values'];refs=ct['references']
        dt=source['values']['invoice_date']
        # Do not infer the analytical assignment or commercial relationship.
        if (v.get('party_id')!=refs['party_id'] or v.get('direction')!=cv['contract_type']
            or v.get('currency_code')!=cv['currency_code']
            or (v.get('project_id') or None)!=refs.get('project_id')
            or dt<cv['start_date'] or (cv['end_date'] is not None and dt>cv['end_date'])):
            unlinked['incompatible_contract_invoice']+=1;continue
        links.append(dict(source_id=r['id'],contract_source_id=rid))
    return dict(rows=rows,links=links,report=dict(
        contract_rows=len(rows),preserved_contracts=dict(preserved),
        invoice_links=len(links),preserved_invoice_links=dict(unlinked),
        recovered_base_fields={INVOICE+'.contract_id':len(links)} if links else {},
        source_metadata_not_transferred=dict(metadata),
        source_status_counts=dict(Counter(r['source_status'] for r in rows)),
        approvals_transferred=False,document_links_transferred=False,
        production_authorized=False))


def insert(conn,plan,ids,company,wid,revision):
    for row in plan['rows']:
        if row['table']!=TABLE:raise ValueError('Unexpected contract projection table')
        v={**row['values'],'company_id':company,'party_id':ids[row['references']['party_id']],
           'project_id':ids[row['references']['project_id']] if 'project_id' in row['references'] else None}
        target=conn.execute(text('''INSERT INTO operations.contract
          (company_id,party_id,reference,contract_type,start_date,end_date,amount,currency_code,
           terms,guarantee_note,project_id,source_type,validation_status)
          VALUES(:company_id,:party_id,:reference,:contract_type,:start_date,:end_date,:amount,
           :currency_code,:terms,:guarantee_note,:project_id,:source_type,:validation_status)
          RETURNING id'''),analytic.bound(conn,v)).scalar_one()
        ids[row['source_id']]=target
        conn.execute(text('INSERT INTO pilot_bridge.source_map VALUES (:w,:r,:s,:t,:i,:status,:sha)'),
                     dict(w=wid,r=revision,s=row['source_id'],t=TABLE,i=target,status=row['source_status'],sha=row['sha256']))
    for link in plan['links']:
        updated=conn.execute(text('''UPDATE operations.invoice SET contract_id=:market
          WHERE id=:invoice AND company_id=:company AND contract_id IS NULL'''),
          dict(market=ids[link['contract_source_id']],invoice=ids[link['source_id']],company=company))
        if updated.rowcount!=1:raise ValueError('Contract invoice link could not be preserved')
