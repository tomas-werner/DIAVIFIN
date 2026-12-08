"""RC21: documentary import batches and error rows in disposable SQL recipes.

Original payloads retain pilot identifiers. No replay, approval, document link,
actor or official posting is inferred. Unrepresentable records stay in the pilot.
"""
from collections import Counter
from decimal import Decimal, InvalidOperation
import json
from sqlalchemy import text
from . import legacy_normalization as legacy

BATCH = 'imports.batch'
ERROR = 'imports.row_error'
TABLES = (BATCH, ERROR)
FIELDS = {
    BATCH: set('period_id format target_code mapping row_count error_count state'.split()),
    ERROR: set('batch_id row_number column_name error_code message raw_values'.split()),
}
REFERENCES = {BATCH: {'period_id': 'core.period'}, ERROR: {'batch_id': BATCH}}
JSON_FIELDS = {BATCH: {'mapping'}, ERROR: {'raw_values'}}
OPTIONAL = {BATCH: {'period_id'}, ERROR: set()}
META = {'source_type', 'validation_status', 'row_version', 'created_at', 'updated_at', 'source_document_id'}


def _pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('JSON duplicate key')
        result[key] = value
    return result


def _constant(_):
    raise ValueError('JSON nonfinite number')


def _typed(value, depth=0):
    # Compare JSON kinds strictly (true is not 1). Validate representability in
    # PostgreSQL JSONB, including NUL and non-finite/out-of-range numbers.
    if depth > 80:
        raise ValueError('JSON nesting limit')
    if value is None: return ('null',)
    if type(value) is bool: return ('bool', value)
    if isinstance(value, Decimal):
        if not value.is_finite() or value.adjusted() > 10000 or value.as_tuple().exponent < -10000:
            raise ValueError('JSON numeric range')
        return ('number', value)
    if isinstance(value, str):
        if '\x00' in value: raise ValueError('JSON NUL')
        value.encode('utf-8', errors='strict')
        return ('string', value)
    if isinstance(value, list): return ('array', tuple(_typed(x, depth+1) for x in value))
    if isinstance(value, dict): return ('object', tuple(sorted((_typed(k, depth+1), _typed(v, depth+1)) for k,v in value.items())))
    raise ValueError('JSON unsupported value')


def parsed(raw):
    return _typed(json.loads(raw, parse_int=Decimal, parse_float=Decimal,
                             parse_constant=_constant, object_pairs_hook=_pairs))


def json_text(value, *, object_required=False):
    raw = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(',', ':'))
    if len(raw.encode('utf-8')) > 8 * 1024 * 1024:
        raise ValueError('JSON size')
    normalized = parsed(raw)
    if object_required and normalized[0] != 'object': raise ValueError('JSON object required')
    return raw


def equal_json(actual, expected):
    if expected is None: return actual is None
    if actual is None: return False
    try: return parsed(actual) == parsed(expected)
    except (ValueError, TypeError, RecursionError, InvalidOperation): return False


def integer(v, key, *, optional=False, minimum=0):
    x = v.get(key)
    if legacy.blank(x) and optional: return None
    if type(x) not in (int, float, str): raise ValueError('integer required')
    n = Decimal(str(x))
    if not n.is_finite() or n != n.to_integral_value() or not minimum <= n <= 2147483647:
        raise ValueError('integer range')
    return int(n)


def prepare(state, base, cid):
    records = {r['id']: (form,r) for form,rows in state['rows'].items() for r in rows}
    known = {r['source_id']: r['table'] for r in base['rows']}
    rows = []; excluded = Counter(); metadata = Counter(); payloads = Counter()
    for form in TABLES:
        for r in state['rows'].get(form, []):
            if r.get('deleted'): continue
            v = r['values']; reason = None
            if r.get('company') != cid or known.get(r.get('year')) != 'core.fiscal_year': reason = 'scope'
            elif not legacy.blank(v.get('source_document_id')): reason = 'document_reference'
            elif any(k not in FIELDS[form] | META and not legacy.blank(x) for k,x in v.items()): reason = 'unmapped_field'
            if reason:
                excluded[form + '.' + reason] += 1; continue
            refs = {}
            try:
                if form == BATCH:
                    pid = v.get('period_id')
                    if not legacy.blank(pid):
                        if not isinstance(pid,str) or known.get(pid) != 'core.period' or records[pid][1].get('year') != r['year']:
                            raise ValueError('period scope')
                        refs['period_id'] = pid
                    fmt = v.get('format'); status = v.get('state')
                    if fmt not in ('xlsx','csv','pdf','api','other') or status not in ('pending','processing','completed','failed'):
                        raise ValueError('batch enum')
                    if legacy.blank(v.get('mapping')): raise ValueError('mapping absent')
                    values = dict(format=fmt, state=status, target_code=legacy.exact(v,'target_code',500),
                                  mapping=json_text(v['mapping'],object_required=True),
                                  row_count=integer(v,'row_count',optional=True), error_count=integer(v,'error_count',optional=True))
                else:
                    bid = v.get('batch_id')
                    if not isinstance(bid,str) or known.get(bid) != BATCH or records[bid][1].get('year') != r['year']:
                        excluded[form+'.parent_not_projected'] += 1; continue
                    refs['batch_id'] = bid
                    values = dict(row_number=integer(v,'row_number',minimum=1),
                                  column_name=legacy.exact(v,'column_name',500,True),
                                  error_code=legacy.exact(v,'error_code',500), message=legacy.exact(v,'message',20000),
                                  raw_values=None if legacy.blank(v.get('raw_values')) else json_text(v['raw_values']))
            except (ValueError, TypeError, KeyError, InvalidOperation, RecursionError):
                excluded[form+'.invalid_or_unsupported_value'] += 1; continue
            if r['id'] in known: raise ValueError('Duplicate import source identity')
            for k in META:
                if not legacy.blank(v.get(k)): metadata[form+'.'+k] += 1
            values.update(source_type='import', validation_status='draft')
            rows.append(dict(table=form, source_id=r['id'], source_status=r['status'],
                             sha256=legacy.sha(r), values=values, references=refs))
            known[r['id']] = form
            payloads[form] += sum(values[k] is not None for k in JSON_FIELDS[form])
    return {'rows': rows, 'report': {'counts': dict(Counter(r['table'] for r in rows)),
            'excluded': dict(excluded), 'json_payloads': dict(payloads),
            'source_metadata_not_transferred': dict(metadata), 'payload_identifiers': 'pilot_source_ids',
            'source_year_retained_in_pilot': True, 'document_links_transferred': False,
            'receipt_replay_enabled': False, 'approvals_transferred': False, 'full_migration': False}}


def insert(conn, plan, ids, company, wid, revision):
    for r in plan['rows']:
        table = r['table']
        if table not in TABLES: raise ValueError('Invalid import table')
        values = {**r['values'], 'company_id': company, **{k: ids[sid] for k,sid in r['references'].items()}}
        # JSON values remain bound parameters, not interpolated SQL. JSONB cast
        # avoids Python/driver conversion via binary float.
        params = [f'CAST(:{k} AS jsonb)' if k in JSON_FIELDS[table] and conn.dialect.name == 'postgresql' else ':'+k for k in values]
        target = conn.execute(text(f'INSERT INTO {table} ({",".join(values)}) VALUES ({",".join(params)}) RETURNING id'), values).scalar_one()
        ids[r['source_id']] = target
        conn.execute(text('INSERT INTO pilot_bridge.source_map VALUES (:w,:r,:s,:t,:i,:status,:sha)'),
                     dict(w=wid,r=revision,s=r['source_id'],t=table,i=target,status=r['source_status'],sha=r['sha256']))
