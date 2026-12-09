"""RC06.4: independent readback of a rebuilt RC06.2 plan on a synthetic target.
No CLI for arbitrary SQL or real data. Does not insert, activate or publish.
The historical projection is still responsible for transaction and full-table checks.
"""
from datetime import date, datetime
from decimal import Decimal, localcontext
import json
from collections import defaultdict
from sqlalchemy import text
from tools import v5_rc062_transfer as transfer

LEDGER_KEYS = {'ledger_projection.entry':'source_entry_id', 'ledger_projection.line':'source_line_id'}


def fail_if(condition, message):
    if condition:
        raise ValueError('RC06.4: '+message)


def matches(value, tag, *, sqlite=False):
    """Compare tagged source scalar with returned SQL value, no numeric tolerance."""
    kind=tag[0]
    try:
        if kind=='null': return len(tag)==1 and value is None
        if len(tag)!=2: return False
        x=tag[1]
        if kind=='boolean': return type(x) is bool and (value is x or (sqlite and type(value) is int and value==int(x)))
        if kind=='integer': return type(value) is int and str(value)==x
        if kind=='decimal':
            if isinstance(value,bool) or value is None or isinstance(value,float): return False
            a,b=Decimal(str(value)),Decimal(x)
            return a.is_finite() and b.is_finite() and a==b
        if kind=='date': return (type(value) is date and value.isoformat()==x) or (sqlite and type(value) is str and value==x)
        if kind=='datetime':
            a=datetime.fromisoformat(value) if sqlite and isinstance(value,str) else value
            b=datetime.fromisoformat(x)
            return isinstance(a,datetime) and a.tzinfo is not None and b.tzinfo is not None and a==b
        if kind=='text':
            # Existing ledger plans use an ISO string for a SQL DATE.
            return (type(value) is str and value==x) or (type(value) is date and value.isoformat()==x)
        if kind=='binary64': return type(value) is float and value.hex()==x
        if kind in ('object','array'):
            if sqlite and isinstance(value,str): value=json.loads(value,parse_float=Decimal)
            if kind=='object': return isinstance(value,dict) and set(value)==set(x) and all(matches(value[k],v,sqlite=sqlite) for k,v in x.items())
            return isinstance(value,list) and len(value)==len(x) and all(matches(v,t,sqlite=sqlite) for v,t in zip(value,x))
    except (ValueError,TypeError,ArithmeticError,IndexError,KeyError): return False
    return False


def readback(conn, state, wid, revision, schema):
    """Rebuild from source rather than trust a caller-supplied migration plan.
    Intended for synthetic fixtures only; no data values returned in the evidence.
    Business IDs use source_map; ledger identities use their native source keys.
    """
    sqlite=conn.dialect.name=='sqlite'
    fail_if(not sqlite and conn.dialect.name!='postgresql','unsupported engine')
    if not sqlite:
        db=conn.execute(text('SELECT current_database()')).scalar_one()
        fail_if(db!='diavifin_test_rc301_rc064_transaction','unexpected physical target')
    plan=transfer.prepare_workspace(state,wid,revision,schema)
    fail_if(bool(plan['dependencies']['blocked_by_cycle_or_dependency']),'blocked dependency frontier')
    rows=plan['records']; expected={r['source_id']:r for r in rows}
    fail_if(len(expected)!=len(rows),'duplicate source identity')
    cols=defaultdict(set)
    for table,col,*_ in schema['target_columns']: cols[table].add(col)
    regular={sid:r for sid,r in expected.items() if r['target_table'] not in LEDGER_KEYS}
    ledger_rows={sid:r for sid,r in expected.items() if r['target_table'] in LEDGER_KEYS}
    binding=conn.execute(text('SELECT company_id,source_company_id FROM ledger_projection.binding WHERE workspace_id=:w'),{'w':wid}).mappings().one()
    company=binding['company_id'];company_source=binding['source_company_id']
    fail_if(company_source not in regular or regular[company_source]['target_table']!='core.company','company binding')
    mapped=conn.execute(text('SELECT source_id,target_id,target_table,source_revision,source_status,row_sha256 FROM pilot_bridge.source_map WHERE workspace_id=:w'),{'w':wid}).mappings().all()
    by_source={m['source_id']:m for m in mapped}
    fail_if(len(by_source)!=len(mapped) or set(by_source)!=set(regular),'missing, additional or duplicate business map')
    ids={}
    for sid,m in by_source.items():
        r=regular[sid]
        fail_if((m['target_table'],m['source_revision'],m['source_status'],m['row_sha256'])!=(r['target_table'],revision,r['source_status'],r['source_sha256']) or type(m['target_id']) is not int or m['target_id']<=0,'business map metadata')
        ids[sid]=m['target_id']
    fail_if(ids[company_source]!=company or len({(regular[s]['target_table'],i) for s,i in ids.items()})!=len(ids),'non-injective target IDs or wrong company')
    checked_fields=checked_refs=0
    for sid,r in expected.items():
        tab=r['target_table']; values=r['target_values']; refs=r['references']
        fail_if(tab not in cols or not (set(values)|set(refs))<=cols[tab], 'unexpected target column')
        wanted=dict(values)
        for col,ref in refs.items():
            parent=expected.get(ref['source_id'])
            fail_if(parent is None or parent['target_table']!=ref['target_table'] or parent['token']!=ref['token'],'unresolved or wrong reference')
            if ref['key_kind']=='future_sql_id':
                fail_if(ref['source_id'] not in ids,'unresolved physical ID')
                wanted[col]=['integer',str(ids[ref['source_id']])]
            elif ref['key_kind']=='source_entry_key':
                fail_if(parent['target_table']!='ledger_projection.entry','wrong ledger key')
                wanted[col]=['text',ref['source_id']]
            else: raise ValueError('RC06.4: unsupported reference kind')
        fields=sorted(wanted)
        fail_if(not fields,'empty projected payload')
        if tab in LEDGER_KEYS:
            key=LEDGER_KEYS[tab]
            sql=f'SELECT {",".join(fields)} FROM {tab} WHERE workspace_id=:w AND company_id=:c AND revision=:r AND {key}=:id'
            params={'w':wid,'c':company,'r':revision,'id':sid}
        else:
            sql=f'SELECT {",".join(fields)} FROM {tab} WHERE id=:id'
            params={'id':ids[sid]}
            if 'company_id' in cols[tab]:
                sql+=' AND company_id=:c';params['c']=company
        actual=conn.execute(text(sql),params).mappings().all()
        fail_if(len(actual)!=1,'row missing or ambiguous in '+tab)
        for col,tag in wanted.items():
            fail_if(not matches(actual[0][col],tag,sqlite=sqlite),'value or reference mismatch '+tab+'.'+col)
        checked_fields+=len(values);checked_refs+=len(refs)
    for tab,key in LEDGER_KEYS.items():
        actual=conn.execute(text(f'SELECT {key},company_id,revision FROM {tab} WHERE workspace_id=:w'),{'w':wid}).all()
        want={(sid,company,revision) for sid,r in ledger_rows.items() if r['target_table']==tab}
        fail_if(len(actual)!=len(want) or set(map(tuple,actual))!=want,'ledger scope or row inventory')
    # Recalculate exact totals from read SQL rows, not a manifest or float aggregate.
    amounts=conn.execute(text('SELECT debit,credit FROM ledger_projection.line WHERE workspace_id=:w'),{'w':wid}).all()
    with localcontext() as ctx:
        ctx.prec=60
        totals=[sum((Decimal(str(r[i])) for r in amounts),Decimal(0)) for i in (0,1)]
    fail_if(totals[0]!=totals[1] or totals!=[Decimal(plan['ledger'][k]) for k in ('debit','credit')],'ledger totals mismatch')
    fail_if(conn.execute(text('SELECT count(*) FROM accounting.journal_entry WHERE company_id=:c'),{'c':company}).scalar_one()!=0,'official journal unexpectedly populated')
    return {'scope':'synthetic_projection_only','engine':conn.dialect.name,'business_rows':len(regular),'ledger_rows':len(ledger_rows),'source_rows_preserved_outside_projection':len(plan['preserved_rows']), 'values_checked':checked_fields,'references_checked':checked_refs,'debit':str(totals[0]),'credit':str(totals[1]),'production_authorized':False,'full_migration':False}
