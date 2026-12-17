"""Focused V0.5 data-entry guards, run inside the existing workspace transaction.
Not a substitute for full normalized financial schema validation.
"""
import json
from collections import Counter
from decimal import Decimal, InvalidOperation
from fastapi import HTTPException

KEYS={
 'core.fiscal_year':('label',),'core.period':('fiscal_year_id','period_type','start_date','end_date'),
 'accounting.statement_snapshot':('period_id','revision'),'accounting.balance_snapshot':('period_id','revision'),
 'core.establishment':('code',),'core.cost_center':('code',),'core.project':('code',),
 'accounting.account':('code',),'accounting.journal':('code',),
 'accounting.balance_line':('snapshot_id','account_id'),
 'accounting.statement_line':('snapshot_id','statement_type','line_code','side','unit'),
 'operations.party':('code',),'operations.invoice':('party_id','direction','invoice_number','invoice_kind'),
 'workflow.mission':('code',),
 'treasury.bank_account':('code',),'treasury.bank_transaction':('statement_id','line_number'),
}

# Row metadata and business fields have different trust boundaries. In
# particular, workflow.review_event.values.actor_id is a source reference.
_AUTHOR_KEYS = frozenset({
    'actor', 'actorid', 'author', 'authorid', 'editor', 'editorid',
    'lasteditor', 'lasteditorid', 'userid', 'createdby', 'updatedby',
    'submittedby', 'reviewedby', 'approvedby',
})


def _author_metadata(row):
    return {key: value for key, value in row.items()
            if key.casefold().replace('_', '').replace('-', '') in _AUTHOR_KEYS}


def validate_record_authors(previous, records):
    """Allow round-tripping historical metadata, never a new client attribution."""
    for rid, (_, row) in records.items():
        old = previous.get(rid)
        before = _author_metadata(old[1]) if old else {}
        after = _author_metadata(row)
        if not before and not after:
            continue
        # Exact JSON types matter for historical values (True and 1 compare equal).
        if json.dumps(before, sort_keys=True) != json.dumps(after, sort_keys=True):
            raise HTTPException(422, 'Auteur de la ligne réservé au serveur.')


def business_key(code,row):
    fields=KEYS.get(code);v=row['values']
    if not fields or row.get('deleted') or v.get(fields[0]) in (None,''):return None
    vals=[]
    for field in fields:
        value=v.get(field)
        if field=='unit':value=value or 'MAD'
        elif field=='invoice_kind':value=value or 'invoice'
        if value is None:value=''
        if not isinstance(value,(str,int,float,bool)):raise HTTPException(422,'Clé métier invalide.')
        vals.append(str(value))
    return (code,row.get('company') or '',row.get('year') or '',*vals)

def active_ref(records,rid,code,row,year=True):
    pair=records.get(rid) if isinstance(rid,str) else None
    if not pair or pair[0]!=code or pair[1].get('deleted') or pair[1].get('company')!=row.get('company') or (year and pair[1].get('year')!=row.get('year')):
        raise HTTPException(422,'Référence financière absente ou hors contexte.')
    return pair[1]

def validate_entry_controls(previous,records):
    # Keep legacy data readable. Reject newly created duplicates, including those
    # introduced by two concurrent disjoint-row requests. Existing duplicate keys
    # are not silently repaired; unrelated edits remain possible.
    old_counts=Counter(k for code,r in previous.values() if (k:=business_key(code,r)) is not None)
    new_counts=Counter(k for code,r in records.values() if (k:=business_key(code,r)) is not None)
    for key,n in new_counts.items():
        if n>1 and n>old_counts[key]:raise HTTPException(422,f'Clé métier en double : {key[0]}. Lot refusé.')
    for rid,(code,r) in records.items():
        if code not in ('accounting.balance_line','accounting.statement_line'):continue
        old=previous.get(rid);old=old[1] if old else None
        if old and old.get('values')==r.get('values') and old.get('deleted')==r.get('deleted'):continue
        v=r['values'];parent_code='accounting.statement_snapshot' if code.endswith('statement_line') else 'accounting.balance_snapshot'
        if old:
            old_parent=previous.get(old['values'].get('snapshot_id')) if isinstance(old['values'].get('snapshot_id'),str) else None
            if old_parent and old_parent[1]['status']!='draft':raise HTTPException(422,'Version financière d’origine verrouillée.')
        if r.get('deleted'):continue
        parent=active_ref(records,v.get('snapshot_id'),parent_code,r)
        period=active_ref(records,parent['values'].get('period_id'),'core.period',r)
        year=records.get(r.get('year'))
        if not year or year[0]!='core.fiscal_year' or year[1].get('company')!=r.get('company'):raise HTTPException(422,'Exercice financier absent.')
        # A new/updated value may not be inserted under an already locked version.
        # Check both old and new parent states to prevent bypass in the same lot.
        prev_parent=previous.get(parent['id'])
        if parent['status']!='draft' or (prev_parent and prev_parent[1]['status']!='draft') or period['values'].get('closed') in (True,'true','1') or year[1]['values'].get('closed') in (True,'true','1'):
            raise HTTPException(422,'Version ou période financière verrouillée.')
        if period['values'].get('fiscal_year_id')!=r.get('year'):raise HTTPException(422,'Période et exercice incompatibles.')
        if code.endswith('statement_line'):
            if not isinstance(v.get('line_code'),str) or not v['line_code'].strip() or not isinstance(v.get('line_label'),str) or not v['line_label'].strip() or v.get('statement_type') not in ('balance_sheet','income_statement','esg','funding_table','cash_flow','etic','off_balance'):
                raise HTTPException(422,'Rubrique ou type d’état invalide.')
            try:
                amount=Decimal(str(v.get('amount')))
                if not amount.is_finite() or amount.as_tuple().exponent < -4 or abs(amount)>Decimal('900719925474.0991'):raise ValueError()
            except (InvalidOperation,ValueError,TypeError):raise HTTPException(422,'Montant financier absent, invalide ou hors précision du pilote.')
        else:
            active_ref(records,v.get('account_id'),'accounting.account',r,year=False)

    from .bank_controls import validate_bank_controls
    validate_bank_controls(previous,records)
    from .planning_controls import validate_planning_controls
    validate_planning_controls(previous,records)

    from .business_cycle import validate_business_cycle, allocation_open, ALLOC, CREDIT
    for rid,(code,r) in records.items():
        if code in (ALLOC,CREDIT) and previous.get(rid)!=(code,r):
            old=previous.get(rid)
            if not r.get("deleted") or (old and not old[1].get("deleted")):
                allocation_open(records,old[1] if r.get("deleted") and old else r)
    validate_business_cycle(previous,records)

    from .real_estate import validate_real_estate
    validate_real_estate(previous,records)
