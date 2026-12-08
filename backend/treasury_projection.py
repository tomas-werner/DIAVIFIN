"""RC22 consolidation: documentary debt and cheque projection, disposable SQL only.

Reuse existing company-scoped foreign keys. Do not generate debt schedules, post
journal entries, calculate interest, certify balances or transfer approvals.
Unsupported rows remain in the pilot; ambiguous unique keys or excessive
allocations block the whole plan rather than selecting an arbitrary winner.
"""
from collections import Counter, defaultdict
from datetime import date
from decimal import Decimal, InvalidOperation
import re
from sqlalchemy import text
from . import normalized_bridge as b, legacy_normalization as legacy, analytic_projection as analytic

FIN = 'treasury.financing'
SCHEDULE = 'treasury.debt_schedule'
PAYMENT = 'treasury.debt_payment'
GUARANTEE = 'treasury.guarantee'
COVENANT = 'treasury.covenant'
CHEQUE = 'treasury.cheque'
TABLES = (FIN, SCHEDULE, PAYMENT, GUARANTEE, COVENANT, CHEQUE)
FIELDS = {
    FIN: set('reference lender financing_type currency_code authorized_amount drawn_amount start_date maturity_date interest_type annual_rate rate_index spread repayment_frequency amortization_method grace_months leasing_asset purchase_option'.split()),
    SCHEDULE: set('due_date principal_due interest_due fees_due remaining_principal schedule_version'.split()),
    PAYMENT: set('principal_paid interest_paid fees_paid'.split()),
    GUARANTEE: set('guarantee_type direction beneficiary amount currency_code start_date expiry_date details'.split()),
    COVENANT: set('indicator_code operator threshold measurement_date actual_value comment'.split()),
    CHEQUE: set('cheque_number issued_on received_on deposited_on cleared_on state rejection_reason'.split()),
}
REFERENCES = {FIN: {}, SCHEDULE: {'financing_id': FIN}, PAYMENT: {'schedule_id': SCHEDULE, 'payment_id': 'treasury.payment'},
              GUARANTEE: {'financing_id': FIN, 'party_id': 'operations.party'}, COVENANT: {'financing_id': FIN}, CHEQUE: {'payment_id': 'treasury.payment'}}
OPTIONAL = {form: set() for form in TABLES}
OPTIONAL[GUARANTEE] = {'financing_id', 'party_id'}
META = {'source_type', 'validation_status', 'row_version', 'created_at', 'updated_at', 'source_document_id'}


def ratio(v, key, optional=False):
    x = v.get(key)
    if optional and legacy.blank(x): return None
    if isinstance(x, bool) or not re.fullmatch(r'[+-]?\d+(?:\.\d{1,8})?', str(x)):
        raise ValueError('Ratio precision')
    n = Decimal(str(x))
    if abs(n) >= Decimal('1000000'): raise ValueError('Ratio range')
    return n


def integer(v, key, minimum=0, optional=False):
    x = v.get(key)
    if optional and legacy.blank(x): return None
    if isinstance(x, bool) or not re.fullmatch(r'\d+', str(x)) or not minimum <= int(x) <= 2147483647:
        raise ValueError('Integer range')
    return int(x)


def day(v, key, optional=False):
    x = legacy.exact(v, key, 10, optional)
    if x is None: return None
    if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', x): raise ValueError('Date format')
    return date.fromisoformat(x)


def choice(v, key, values, optional=False):
    x = legacy.exact(v, key, 100, optional)
    if x is not None and x not in values: raise ValueError('Enum')
    return x


def values_for(form, v, refs, known):
    def txt(k, optional=False): return legacy.exact(v, k, 2000, optional)
    def amt(k, optional=False): return b.amt(v, k, optional=optional, positive=True)
    if form == FIN:
        values = {k: txt(k) for k in ('reference', 'lender')}
        values.update(financing_type=choice(v, 'financing_type', {'loan','credit_line','leasing','shareholder_loan','other'}),
                      currency_code=choice(v, 'currency_code', b.CURRENCIES), authorized_amount=amt('authorized_amount'),
                      drawn_amount=amt('drawn_amount', True), start_date=day(v,'start_date'), maturity_date=day(v,'maturity_date',True),
                      interest_type=choice(v,'interest_type',{'fixed','variable'},True), annual_rate=ratio(v,'annual_rate',True),
                      spread=ratio(v,'spread',True), grace_months=integer(v,'grace_months',optional=True), purchase_option=amt('purchase_option',True))
        values.update({k:txt(k,True) for k in ('rate_index','repayment_frequency','amortization_method','leasing_asset')})
        if values['drawn_amount'] is not None and values['drawn_amount'] > values['authorized_amount']: raise ValueError('Drawn over authorized')
        if values['maturity_date'] is not None and values['maturity_date'] < values['start_date']: raise ValueError('Maturity before start')
    elif form == SCHEDULE:
        values = {k:amt(k) for k in ('principal_due','interest_due','fees_due')}
        values.update(due_date=day(v,'due_date'), remaining_principal=amt('remaining_principal',True),schedule_version=integer(v,'schedule_version',1))
        parent = known[refs['financing_id']]['values']
        if values['due_date'] < parent['start_date'] or (parent['maturity_date'] is not None and values['due_date'] > parent['maturity_date']): raise ValueError('Schedule date')
    elif form == PAYMENT:
        values = {k:amt(k) for k in ('principal_paid','interest_paid','fees_paid')}
        schedule=known[refs['schedule_id']]; parent=known[schedule['references']['financing_id']]['values']; pay=known[refs['payment_id']]['values']
        if sum(values.values()) <= 0 or pay['direction'] != 'outgoing' or pay['currency_code'] != parent['currency_code']:
            raise ValueError('Debt payment amount, direction or currency')
    elif form == GUARANTEE:
        values = dict(guarantee_type=txt('guarantee_type'), direction=choice(v,'direction',{'given','received'}), beneficiary=txt('beneficiary',True),
                      amount=amt('amount'), currency_code=choice(v,'currency_code',b.CURRENCIES), start_date=day(v,'start_date',True), expiry_date=day(v,'expiry_date',True), details=txt('details',True))
        if values['start_date'] and values['expiry_date'] and values['expiry_date'] < values['start_date']: raise ValueError('Guarantee dates')
    elif form == COVENANT:
        values=dict(indicator_code=txt('indicator_code'),operator=choice(v,'operator',{'>=','<=','>','<','='}),threshold=ratio(v,'threshold'),
                    measurement_date=day(v,'measurement_date'),actual_value=ratio(v,'actual_value',True),comment=txt('comment',True))
    elif form == CHEQUE:
        values=dict(cheque_number=txt('cheque_number'),state=choice(v,'state',{'issued','received','deposited','cleared','rejected','cancelled'}),rejection_reason=txt('rejection_reason',True))
        values.update({k:day(v,k,True) for k in ('issued_on','received_on','deposited_on','cleared_on')})
        dates=[values[k] for k in ('issued_on','received_on','deposited_on','cleared_on') if values[k] is not None]
        pay=known[refs['payment_id']]['values']
        if pay['method'] != 'cheque' or pay['cheque_number'] != values['cheque_number'] or dates != sorted(dates): raise ValueError('Cheque identity or dates')
    else: raise ValueError('Unknown table')
    if set(values) != FIELDS[form]: raise ValueError('Field contract')
    return values


def prepare(state, base, cid):
    records={r['id']:(form,r) for form,rows in state['rows'].items() for r in rows}
    known={r['source_id']:r for r in base['rows']}
    rows=[]; excluded=Counter(); metadata=Counter(); unique=set()
    by_schedule=defaultdict(Counter); by_payment=Counter()
    allocated={r['values'].get('payment_id') for r in state['rows'].get('operations.payment_allocation',[]) if not r.get('deleted') and isinstance(r['values'].get('payment_id'),str)}
    for form in TABLES:
        for r in state['rows'].get(form,[]):
            if r.get('deleted'): continue
            v=r['values']; reason=None
            if r.get('company')!=cid or known.get(r.get('year'),{}).get('table')!='core.fiscal_year': reason='scope'
            elif not legacy.blank(v.get('source_document_id')): reason='document_reference'
            elif any(k not in FIELDS[form] | set(REFERENCES[form]) | META and not legacy.blank(x) for k,x in v.items()): reason='unmapped_field'
            if reason:
                excluded[form+'.'+reason]+=1; continue
            refs={}
            for k, target in REFERENCES[form].items():
                rid=v.get(k)
                if legacy.blank(rid) and k in OPTIONAL[form]: continue
                if not isinstance(rid,str) or known.get(rid,{}).get('table')!=target or records[rid][1].get('company')!=cid:
                    reason='reference_not_projected'; break
                refs[k]=rid
            if reason:
                excluded[form+'.'+reason]+=1; continue
            if form in (PAYMENT,CHEQUE) and records[refs['payment_id']][1].get('year')!=r.get('year'):
                excluded[form+'.payment_year']+=1; continue
            if form==PAYMENT and refs['payment_id'] in allocated:
                excluded[form+'.commercial_allocation_exists']+=1; continue
            try: values=values_for(form,v,refs,known)
            except (ValueError,TypeError,KeyError,InvalidOperation,OverflowError):
                excluded[form+'.invalid_or_unsupported_value']+=1; continue
            key= ((form,values['reference']) if form==FIN else (form,refs['financing_id'],values['schedule_version'],values['due_date']) if form==SCHEDULE else (form,refs['payment_id']) if form==CHEQUE else (form,refs['schedule_id'],refs['payment_id']) if form==PAYMENT else None)
            if key is not None:
                if key in unique: raise ValueError('Financement: identite cible ambigue')
                unique.add(key)
            if form==PAYMENT:
                by_schedule[refs['schedule_id']].update(values)
                by_payment[refs['payment_id']]+=sum(values.values())
            if r['id'] in known: raise ValueError('Financement: identifiant source duplique')
            for k in META:
                if not legacy.blank(v.get(k)): metadata[form+'.'+k]+=1
            values.update(source_type='import',validation_status='draft')
            item=dict(table=form,source_id=r['id'],source_status=r['status'],sha256=legacy.sha(r),values=values,references=refs)
            rows.append(item);known[r['id']]=item
    for sid, sums in by_schedule.items():
        if any(sums[k+'_paid']>known[sid]['values'][k+'_due'] for k in ('principal','interest','fees')): raise ValueError('Financement: echeance suraffectee')
    for pid, total in by_payment.items():
        if total>known[pid]['values']['amount']: raise ValueError('Financement: reglement suraffecte')
    return {'rows':rows,'report':{'counts':dict(Counter(r['table'] for r in rows)),'excluded':dict(excluded),
            'source_metadata_not_transferred':dict(metadata),'source_year_retained_in_pilot':True,
            'approvals_transferred':False,'official_posting':False,'debt_balance_certified':False,'full_migration':False}}


def insert(conn, plan, ids, company, wid, revision):
    for r in plan['rows']:
        table=r['table']
        if table not in TABLES or set(r['values'])!=FIELDS[table]|{'source_type','validation_status'} or not set(r['references'])<=set(REFERENCES[table]):
            raise ValueError('Financement: contrat SQL invalide')
        v={**r['values'],'company_id':company,**{k:ids[sid] for k,sid in r['references'].items()}}
        target=conn.execute(text(f'INSERT INTO {table} ({",".join(v)}) VALUES ({",".join(":"+k for k in v)}) RETURNING id'),analytic.bound(conn,v)).scalar_one()
        ids[r['source_id']]=target
        conn.execute(text('INSERT INTO pilot_bridge.source_map VALUES (:w,:r,:s,:t,:i,:status,:sha)'),dict(w=wid,r=revision,s=r['source_id'],t=table,i=target,status=r['source_status'],sha=r['sha256']))
