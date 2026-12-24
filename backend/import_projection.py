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

# Historical Sage snapshots: separate immutable source lines, never postings.
# The file hash comes from the source register; the additional canonical hash
# binds the parsed payload. Raw file authentication is a separate private check.
def prepare_historical(state, base, journals, cid, revision):
    from datetime import date
    import re
    refs = {r['source_id']: r for r in base['rows']}
    accounts = {r['values']['code'] for r in base['rows'] if r['table']=='accounting.account'}
    journal_codes = {r['values']['code'] for r in journals}
    batches = state.get('imports', [])
    identities = Counter(b.get('id') for b in batches if isinstance(b,dict) and isinstance(b.get('id'),str))
    hashes = Counter(b.get('hash') for b in batches if isinstance(b,dict) and isinstance(b.get('hash'),str))
    active = Counter(b.get('year') for b in batches if isinstance(b,dict) and b.get('company')==cid and isinstance(b.get('year'),str) and not b.get('deleted'))
    result=[]; excluded=Counter(); lines_in_source=0
    def require(ok):
        if not ok: raise ValueError('Historical Sage source invalid')
    def string(x, nonempty=False):
        require(isinstance(x,str) and '\x00' not in x and (not nonempty or bool(x.strip())))
        x.encode('utf-8',errors='strict')
        return x
    def day(x):
        require(isinstance(x,str))
        d=date.fromisoformat(x)
        require(d.isoformat()==x)
        return d
    def amount(x, optional=False, signed=False):
        require((optional and x is None) or (type(x) is int and (-9007199254740991 if signed else 0)<=x<=9007199254740991))
        return x
    for b in batches:
        if isinstance(b,dict) and isinstance(b.get('lines'),list):lines_in_source+=len(b['lines'])
        try:
            require(isinstance(b,dict))
            sid=string(b['id'],True); fy=string(b['year'],True); filehash=string(b['hash'],True)
            require(b.get('company')==cid and identities[sid]==1 and hashes[filehash]==1 and re.fullmatch('[a-f0-9]{64}',filehash))
            require(refs.get(fy,{}).get('table')=='core.fiscal_year')
            require(b.get('deleted') in (None,False,'') or isinstance(b.get('deleted'),str) or b.get('deleted') is True)
            if not b.get('deleted') and active[fy]!=1:
                excluded['ambiguous_active_year']+=1;continue
            require(not b.get('errors') and not b.get('periodError') and isinstance(b['lines'],list) and 0<len(b['lines'])<=2147483647)
            string(b['name'],True)
            year=refs[fy]['values']; ymin=date.fromisoformat(str(year['start_date']));ymax=date.fromisoformat(str(year['end_date']))
            previous=0; last={}; seen=set(); journals_count=Counter(); balance={}; dates=[]
            counts=Counter(totD=0,totC=0,openingD=0,openingC=0,ran=0,missing=0,balErrors=0,duplicates=0)
            for x in b['lines']:
                require(isinstance(x,list) and len(x)==10)
                ac,dt,j,p,lab,match,d,c,rep,n=x
                for a in (ac,j,lab):string(a,True)
                for a in (p,match):string(a)
                dd=day(dt);require(ymin<=dd<=ymax and ac in accounts and j in journal_codes)
                amount(d);amount(c);amount(rep,True,True)
                require(not (d and c) and type(n) is int and previous<n<=2147483647)
                previous=n;dates.append(dd);journals_count[j]+=1
                last[ac]=last.get(ac,0)+d-c
                counts['balErrors']+=int(rep!=last[ac] and not (rep is None and last[ac]==0))
                key=tuple(x[:-1]);counts['duplicates']+=int(key in seen);seen.add(key)
                counts['totD']+=d;counts['totC']+=c;counts['missing']+=int(not p.strip())
                v=balance.setdefault(ac,[0,0,0])
                if j.upper()=='RAN':
                    counts['openingD']+=d;counts['openingC']+=c;counts['ran']+=1;v[0]+=d-c
                else:v[1]+=d;v[2]+=c
            require(counts['totD']==counts['totC'] and counts['totD']<10**20)
            # All control totals must agree exactly; anomalies are not repaired.
            for k,v in counts.items():require(type(b.get(k)) is int and b[k]==v)
            require(type(b.get('accounts')) is int and b['accounts']==len(last) and legacy.sha(b.get('counts'))==legacy.sha(dict(journals_count)))
            lo,hi=min(dates),max(dates);require(b.get('min')==lo.isoformat() and b.get('max')==hi.isoformat())
            periods=[]
            for r in base['rows']:
                if r['table']!='core.period' or r['references'].get('fiscal_year_id')!=fy:continue
                v=r['values'];start=date.fromisoformat(str(v['start_date']));end=date.fromisoformat(str(v['end_date']))
                if start<=lo<=hi<=end:periods.append(((end-start).days,r['source_id']))
            require(bool(periods))
            periods.sort();require(len(periods)==1 or periods[0][0]<periods[1][0])
            metadata={k:v for k,v in b.items() if k!='lines'}
            mapping=json_text({'schema':'historical_sage_v1','source_revision':revision,'parsed_payload_sha256':legacy.sha(b),'source_metadata':metadata},object_required=True)
            result.append(dict(source_id=sid,year=fy,period=periods[0][1],hash=filehash,name=b['name'],start=lo.isoformat(),end=hi.isoformat(),lines=b['lines'],mapping=mapping,selected=not b.get('deleted'),counts=dict(counts),balance=balance))
        except (ValueError,TypeError,KeyError,OverflowError,UnicodeError,InvalidOperation,RecursionError):
            excluded['invalid_or_unsupported_batch']+=1
    return {'batches':result,'report':{'source_batches':len(batches),'source_lines':lines_in_source,
            'projected_batches':len(result),'projected_lines':sum(len(r['lines']) for r in result),
            'preserved_batches':len(batches)-len(result),'preserved_lines':lines_in_source-sum(len(r['lines']) for r in result),
            'selected_batches':sum(r['selected'] for r in result),'excluded':dict(excluded),
            'source_file_hash_authenticated':False,'official_posting':False,
            'anomalies_preserved':True,'production_authorized':False}}


def _money(n):
    return None if n is None else Decimal(n)/10000

def _bound(conn,v):
    return {k:str(x) if isinstance(x,Decimal) and conn.dialect.name=='sqlite' else x for k,x in v.items()}

def _manifest(r, ids, company, bid):
    return dict(company_id=company,batch_id=bid,fiscal_year_id=ids[r['year']],period_id=ids[r['period']],
        source_sha256=r['hash'],source_name=r['name'],coverage_start=r['start'],coverage_end=r['end'],
        expected_lines=len(r['lines']),expected_debit=_money(r['counts']['totD']),expected_credit=_money(r['counts']['totC']))

def _line(x, company, bid):
    a,d,j,p,l,m,dr,cr,rep,n=x
    return dict(company_id=company,batch_id=bid,source_line=n,account_code=a,journal_code=j,accounting_date=d,
                piece_reference=p,label=l,matching_code=m,debit=_money(dr),credit=_money(cr),reported_balance=_money(rep))

def insert_historical(conn, plan, ids, company):
    for r in plan['batches']:
        cast='CAST(:mapping AS jsonb)' if conn.dialect.name=='postgresql' else ':mapping'
        bid=conn.execute(text(f"""INSERT INTO imports.batch(company_id,period_id,format,target_code,mapping,row_count,error_count,state,source_type,validation_status)
            VALUES(:company,:period,'other','accounting.sage_line',{cast},:n,0,'completed','import','draft') RETURNING id"""),
            dict(company=company,period=ids[r['period']],mapping=r['mapping'],n=len(r['lines']))).scalar_one()
        v=_manifest(r,ids,company,bid)
        conn.execute(text('INSERT INTO accounting.sage_batch('+','.join(v)+') VALUES ('+','.join(':'+k for k in v)+')'),_bound(conn,v))
        rows=[_bound(conn,_line(x,company,bid)) for x in r['lines']]
        sql=text('INSERT INTO accounting.sage_line('+','.join(rows[0])+') VALUES ('+','.join(':'+k for k in rows[0])+')')
        for i in range(0,len(rows),500):conn.execute(sql,rows[i:i+500])
        conn.execute(text('UPDATE accounting.sage_batch SET sealed_at=CURRENT_TIMESTAMP WHERE company_id=:c AND batch_id=:b'),dict(c=company,b=bid))
        if r['selected']:
            conn.execute(text('INSERT INTO accounting.sage_selection(company_id,fiscal_year_id,batch_id) VALUES(:c,:y,:b)'),dict(c=company,y=ids[r['year']],b=bid))


def verify_historical(conn, plan, ids, company):
    def require(ok):
        if not ok:raise ValueError('Historical Sage SQL readback differs')
    def same(got,wanted):
        return all((Decimal(str(got[k]))==v if isinstance(v,Decimal) and got[k] is not None else
                    str(got[k])==v if k in ('coverage_start','coverage_end','accounting_date') else got[k]==v) for k,v in wanted.items())
    # No extra historical batches/lines in the scope, even for an empty plan.
    rows=conn.execute(text('''SELECT s.*,CAST(i.mapping AS TEXT) AS mapping,i.period_id AS import_period,i.row_count,i.error_count,i.state,i.format,i.target_code,i.source_type,i.validation_status,i.deleted_at,i.source_document_id,i.created_by,i.updated_by
        FROM accounting.sage_batch s JOIN imports.batch i ON (i.company_id,i.id)=(s.company_id,s.batch_id)
        WHERE s.company_id=:c'''),dict(c=company)).mappings().all()
    got={r['source_sha256']:r for r in rows}
    require(len(got)==len(rows)==len(plan['batches']))
    require(set(got)=={r['hash'] for r in plan['batches']})
    selected=set(); balances=0; line_count=0; batch_ids=set()
    for r in plan['batches']:
        a=got[r['hash']];bid=a['batch_id'];batch_ids.add(bid)
        require(same(a,_manifest(r,ids,company,bid)) and a['sealed_at'] is not None and equal_json(a['mapping'],r['mapping']))
        require((a['import_period'],a['row_count'],a['error_count'],a['state'],a['format'],a['target_code'],a['source_type'],a['validation_status'],a['deleted_at'],a['source_document_id'],a['created_by'],a['updated_by'])==(ids[r['period']],len(r['lines']),0,'completed','other','accounting.sage_line','import','draft',None,None,None,None))
        read=conn.execute(text('SELECT * FROM accounting.sage_line WHERE company_id=:c AND batch_id=:b ORDER BY source_line'),dict(c=company,b=bid)).mappings().all()
        require(len(read)==len(r['lines']))
        balance={}
        for actual,x in zip(read,r['lines']):
            require(same(actual,_line(x,company,bid)))
            ac=actual['account_code'];v=balance.setdefault(ac,[Decimal(0),Decimal(0),Decimal(0)])
            d=Decimal(str(actual['debit']));c=Decimal(str(actual['credit']))
            if actual['journal_code'].upper()=='RAN':v[0]+=d-c
            else:v[1]+=d;v[2]+=c
        require(balance=={ac:[_money(v) for v in amounts] for ac,amounts in r['balance'].items()})
        if conn.dialect.name=='postgresql':
            sql=conn.execute(text('SELECT account_code,opening_net,movement_debit,movement_credit,closing_debit,closing_credit FROM accounting.v_sage_balance WHERE company_id=:c AND batch_id=:b'),dict(c=company,b=bid)).all()
            require({a:(o,d,c,cd,cc) for a,o,d,c,cd,cc in sql}=={a:(o,d,c,max(o+d-c,0),max(c-o-d,0)) for a,(o,d,c) in balance.items()} and len(sql)==len(balance))
        balances+=len(balance);line_count+=len(read)
        if r['selected']:selected.add((ids[r['year']],bid))
    require(conn.execute(text('SELECT count(*) FROM accounting.sage_line WHERE company_id=:c'),dict(c=company)).scalar_one()==line_count)
    require(conn.execute(text('SELECT count(*) FROM accounting.sage_batch WHERE company_id=:c'),dict(c=company)).scalar_one()==len(batch_ids))
    require(set(map(tuple,conn.execute(text('SELECT fiscal_year_id,batch_id FROM accounting.sage_selection WHERE company_id=:c'),dict(c=company))))==selected)
    if conn.dialect.name=='postgresql':
        # Check both directions with multiplicity. A row count alone cannot
        # detect an archived version substituted for the selected version.
        mismatch=conn.execute(text("""WITH wanted AS (
            SELECT v.* FROM accounting.v_sage_balance v
            JOIN accounting.sage_selection s USING(company_id,fiscal_year_id,batch_id)
            WHERE v.company_id=:c
        ), actual AS (
            SELECT * FROM accounting.v_sage_active_balance WHERE company_id=:c
        )
        SELECT EXISTS (
            (SELECT * FROM wanted EXCEPT ALL SELECT * FROM actual)
            UNION ALL
            (SELECT * FROM actual EXCEPT ALL SELECT * FROM wanted)
        )"""),dict(c=company)).scalar_one()
        require(not mismatch)
        events=conn.execute(text('SELECT fiscal_year_id,new_batch_id,old_batch_id,event_type FROM accounting.sage_selection_event WHERE company_id=:c'),dict(c=company)).all()
        require(set(map(tuple,events))=={(fy,bid,None,'insert') for fy,bid in selected} and len(events)==len(selected))
    return {'batches_verified':len(rows),'lines_verified':line_count,'account_balances_verified':balances,'selected_batches_verified':len(selected),
            'postgresql_views_verified':conn.dialect.name=='postgresql','official_posting':False,'production_authorized':False}
