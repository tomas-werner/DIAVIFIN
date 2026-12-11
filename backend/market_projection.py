"""Invoice-to-contract linkage in the existing disposable unified recipe.

Preserve source identifiers and explicit links, not approvals or unverified
documents. An unsupported or inconsistent record remains in the source;
coverage and preserved-field counts make the omission visible.
"""
from collections import Counter
from sqlalchemy import text
from . import legacy_normalization as legacy

TABLE='operations.contract'
INVOICE='operations.invoice'
def prepare(state,base,analysis_plan,company):
    # Contracts, orders and project progress already have an authoritative
    # projection. Reuse its exact rows; never duplicate an SQL target.
    records={r['id']:(f,r) for f,rs in state['rows'].items() for r in rs}
    rows=[r for r in analysis_plan['rows'] if r['table']==TABLE]
    mapped={r['source_id']:r for r in rows}
    if len(mapped)!=len(rows):raise ValueError('Duplicate contract projection')
    preserved={k:v for k,v in analysis_plan['report']['excluded'].items()
               if k.startswith(TABLE+'.')}
    metadata={k:v for k,v in analysis_plan['report']['source_metadata_not_transferred'].items()
              if k.startswith(TABLE+'.')}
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
        if (r.get('company')!=company or records[rid][1].get('company')!=company
            or v.get('party_id')!=refs['party_id'] or v.get('direction')!=cv['contract_type']
            or v.get('currency_code')!=cv['currency_code']
            or (v.get('project_id') or None)!=refs.get('project_id')
            or dt<cv['start_date'] or (cv['end_date'] is not None and dt>cv['end_date'])):
            unlinked['incompatible_contract_invoice']+=1;continue
        links.append(dict(source_id=r['id'],contract_source_id=rid))
    return dict(rows=rows,links=links,report=dict(
        contract_rows=len(rows),preserved_contracts=preserved,
        invoice_links=len(links),preserved_invoice_links=dict(unlinked),
        recovered_base_fields={INVOICE+'.contract_id':len(links)} if links else {},
        source_metadata_not_transferred=metadata,
        source_status_counts=dict(Counter(r['source_status'] for r in rows)),
        approvals_transferred=False,document_links_transferred=False,
        production_authorized=False))


def attach_invoice_links(conn,plan,ids,company):
    # The existing analysis projection has already inserted the contracts.
    for link in plan['links']:
        updated=conn.execute(text('''UPDATE operations.invoice SET contract_id=:market
          WHERE id=:invoice AND company_id=:company AND contract_id IS NULL'''),
          dict(market=ids[link['contract_source_id']],invoice=ids[link['source_id']],company=company))
        if updated.rowcount!=1:raise ValueError('Contract invoice link could not be preserved')
