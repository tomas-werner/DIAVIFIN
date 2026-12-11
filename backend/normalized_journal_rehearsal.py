"""RC22: rollback-only replay of controlled journal rows into normalized drafts.

The pilot and sealed bridge remain authoritative. No historical approval is
recreated, no target posting or production write path is exposed. The recipe
is restricted to the existing disposable migration database and memory fixtures.
"""
import os
import json
from hashlib import sha256
from collections import Counter, defaultdict
from decimal import Decimal
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from . import accounting_ledger as ledger, normalized_bridge as b
from . import legacy_normalization as legacy, migration_readback as rb
from . import unified_projection as unified, unified_read as reader
from . import accounting_cutover_preflight as preflight

ENTRY='accounting.journal_entry'
LINE='accounting.journal_line'
RECON=preflight.RECON
ENTRY_COLS=('company_id','journal_id','period_id','entry_number','accounting_date','piece_date','piece_reference','label','posting_state','source_type','source_document_id','validation_status','created_by','updated_by','row_version','deleted_at')
LINE_COLS=('company_id','entry_id','line_number','account_id','auxiliary_code','label','debit','credit','foreign_currency_code','foreign_amount','fx_rate','value_date','due_date',*ledger.AXES,'payment_reference','cheque_number','matching_code','source_type','source_document_id','validation_status','created_by','updated_by','row_version','deleted_at')
RECON_COLS=('company_id','bank_transaction_id','journal_line_id','matched_on','matched_amount_base','method','comment','source_type','source_document_id','validation_status','created_by','updated_by','row_version','deleted_at')
ENTRY_FIELDS={'journal_id','period_id','entry_number','accounting_date','piece_date','piece_reference','label','posting_state','source_type'}
LINE_FIELDS={'entry_id','line_number','account_id','auxiliary_code','label','debit','credit','value_date','due_date','payment_reference','cheque_number','matching_code','source_type',*ledger.AXES}
META={'source_type':'import','validation_status':'draft','source_document_id':None,'created_by':None,'updated_by':None,'row_version':1,'deleted_at':None}


def _known(values, fields):
    if any(k not in fields and not legacy.blank(v) for k,v in values.items()):
        raise ValueError('Nonrepresentable journal field')
    if values.get('source_type') not in ('manual','import','api','calculated',None,''):
        raise ValueError('Unknown source kind')


def _optional_text(v,key):
    x=v.get(key)
    if x is None or x=='':return x
    if not isinstance(x,str) or len(x)>4096 or any(ord(ch)<32 for ch in x):
        raise ValueError('Invalid optional journal text')
    return x


def prepare(state,workspace,revision):
    if not isinstance(workspace,str) or not workspace or type(revision) is not int or revision<0:
        raise ValueError('Invalid journal source context')
    # No silently overwritten identities, including identities outside the ledger.
    all_ids=[r['id'] for rows in state['rows'].values() for r in rows]
    if any(not isinstance(i,str) or not i for i in all_ids) or len(set(all_ids))!=len(all_ids):
        raise ValueError('Duplicate or invalid source identity')
    combined=unified.prepare(state,workspace,revision)
    plan=combined['ledger']; source={r['id']:r for f in (ENTRY,LINE) for r in state['rows'].get(f,[])}
    refs={r['source_id']:r for r in rb.mapped_rows(combined)}
    def ref(sid,table):
        if not isinstance(sid,str) or sid not in refs or refs[sid]['table']!=table:
            raise ValueError('Missing normalized journal reference')
        return sid
    by_entry=defaultdict(list)
    for line in plan['lines']:by_entry[line['source_entry_id']].append(line)
    # Neither half of an approved reversal pair is rehearsed independently:
    # the target schema has no durable original/reversal relation.
    reversal_pairs={sid for e in plan['entries'] if e['reversal_of'] for sid in (e['source_entry_id'],e['reversal_of'])}
    natural=Counter((source[e['source_entry_id']]['values']['journal_id'],source[e['source_entry_id']]['values']['period_id'],e['entry_number']) for e in plan['entries'])
    candidates=[]; reasons=Counter(); excluded_lines=0
    for e in plan['entries']:
        eid=e['source_entry_id'];v=source[eid]['values'];ls=by_entry[eid];reason=None
        if eid in reversal_pairs:reason='reversal_pair_preserve'
        elif natural[(v['journal_id'],v['period_id'],e['entry_number'])]!=1:reason='duplicate_natural_key_preserve'
        if reason is None:
            try:
                _known(v,ENTRY_FIELDS)
                entry={**META,'posting_state':'draft','journal_id':ref(v['journal_id'],'accounting.journal'),'period_id':ref(v['period_id'],'core.period'),'entry_number':e['entry_number'],'accounting_date':b.dt(v,'accounting_date'),'piece_date':b.dt(v,'piece_date',optional=True),'piece_reference':e['piece_reference'],'label':e['label']}
                lines=[]
                for l in ls:
                    lid=l['source_line_id'];w=source[lid]['values'];_known(w,LINE_FIELDS)
                    vals={**META,'line_number':l['line_number'],'account_id':ref(w['account_id'],'accounting.account'),'label':l['label'],'debit':l['debit'],'credit':l['credit'],'foreign_currency_code':None,'foreign_amount':None,'fx_rate':None}
                    for k in ('auxiliary_code','payment_reference','cheque_number','matching_code'):vals[k]=_optional_text(w,k)
                    for k in ('value_date','due_date'):vals[k]=b.dt(w,k,optional=True)
                    for k,t in ledger.AXES.items():vals[k]=None if legacy.blank(w.get(k)) else ref(w[k],t)
                    lines.append((lid,vals))
                if len(lines)<2 or sum((x['debit']-x['credit'] for _,x in lines),Decimal(0))!=0 or len({x['account_id'] for _,x in lines})<2:
                    raise ValueError('Unbalanced normalized journal candidate')
            except (ValueError,TypeError,KeyError,ArithmeticError):reason='unrepresented_or_unmapped_field_preserve'
        if reason:
            reasons[reason]+=1;excluded_lines+=len(ls);continue
        candidates.append((eid,entry,lines));reasons['candidate_draft']+=1
    n_lines=sum(len(ls) for _,_,ls in candidates)
    if n_lines+excluded_lines!=plan['line_count'] or sum(reasons.values())!=plan['entry_count']:
        raise ValueError('Incomplete normalized journal inventory')
    totals={k:sum((v[k] for _,_,ls in candidates for _,v in ls),Decimal(0)) for k in ('debit','credit')}
    bank_rows,bank_report=_bank_plan(state,workspace,revision,combined,candidates)
    return {'workspace_id':workspace,'revision':revision,'source_sha256':b.state_digest(state),'candidates':candidates,'bank_rows':bank_rows,
            'report':{'bridge_entries':plan['entry_count'],'bridge_lines':plan['line_count'],'candidate_entries':len(candidates),'candidate_lines':n_lines,'preserved_bridge_entries':plan['entry_count']-len(candidates),'preserved_bridge_lines':excluded_lines,'counts':dict(sorted(reasons.items())), 'total_debit':str(totals['debit']),'total_credit':str(totals['credit']), 'source_metadata_preserved_in_pilot':True,'approvals_transferred':False,'production_authorized':False,'bank_reconciliation':bank_report}}


def _source_revision_inventory(state,workspace,revision):
    """Fingerprint source journal rows, including rows excluded from SQL replay.

    Source identifiers are not SQL identifiers. Only the exact source record is
    hashed; identical row digests do not certify its referenced master data.
    """
    if not isinstance(workspace,str) or not 1<=len(workspace)<=128 or chr(0) in workspace:
        raise ValueError('Invalid history workspace')
    if type(revision) is not int or not 0<=revision<=2147483647:
        raise ValueError('Invalid history revision')
    companies=[r for r in state['rows'].get('core.company',[]) if not r.get('deleted')]
    if len(companies)!=1:
        raise ValueError('History requires exactly one source company')
    company=companies[0]['id']
    plan=prepare(state,workspace,revision)
    eligible={ENTRY:{eid for eid,_,_ in plan['candidates']},
              LINE:{lid for _,_,lines in plan['candidates'] for lid,_ in lines}}
    forms={r['id']:form for form,rows in state['rows'].items() for r in rows}
    records={}
    for form in (ENTRY,LINE):
        for row in state['rows'].get(form,[]):
            if row.get('company')!=company:
                raise ValueError('History source company mismatch')
            sid=row['id']
            status='candidate_draft' if sid in eligible[form] else (
                'archived_source' if row.get('deleted') else 'preserved_or_not_eligible')
            records[sid]=dict(form=form,row_sha256=b.state_digest(row),eligibility=status,
                parent_source_id=row['values'].get('entry_id') if form==LINE else None)
    if any(not ids.issubset(records) for ids in eligible.values()):
        raise ValueError('Incomplete journal history inventory')
    return dict(company_source_id=company,revision=revision,source_sha256=plan['source_sha256'],
        records=records,forms=forms)


def compare_source_revisions(previous_state,previous_revision,current_state,current_revision,workspace):
    """Read-only diagnostic of two explicit source snapshots, never a migration.

    No assumption of continuous revision history, authenticated provenance,
    stable target identities, unchanged master data, or transferable approvals.
    Absent rows and eligibility losses must be preserved, not deleted.
    """
    if type(previous_revision) is not int or type(current_revision) is not int or current_revision<=previous_revision:
        raise ValueError('History revisions must strictly increase')
    old=_source_revision_inventory(previous_state,workspace,previous_revision)
    new=_source_revision_inventory(current_state,workspace,current_revision)
    if old['company_source_id']!=new['company_source_id']:
        raise ValueError('Cross-company history forbidden')
    before,after=old['records'],new['records']
    counts=Counter();transitions=Counter();changes=[]
    for sid in sorted(set(before)|set(after)):
        a,brow=before.get(sid),after.get(sid)
        if sid in old['forms'] and sid in new['forms'] and old['forms'][sid]!=new['forms'][sid]:
            raise ValueError('Source identity reused across forms')
        kind='added' if a is None else 'absent_preserve' if brow is None else (
            'unchanged' if a['row_sha256']==brow['row_sha256'] else 'changed_preserve')
        previous_eligibility=a['eligibility'] if a else 'absent'
        current_eligibility=brow['eligibility'] if brow else 'absent'
        form=(a or brow)['form']
        counts[form,kind]+=1
        transitions[form,previous_eligibility,current_eligibility]+=1
        changes.append(dict(source_id=sid,form=form,change=kind,
            previous=a,current=brow,
            parent_changed=bool(a and brow and a['parent_source_id']!=brow['parent_source_id']),
            requires_review=(kind!='unchanged' or previous_eligibility!=current_eligibility)))
    return dict(workspace_id=workspace,company_source_id=old['company_source_id'],
        previous_revision=previous_revision,current_revision=current_revision,
        previous_source_sha256=old['source_sha256'],current_source_sha256=new['source_sha256'],
        previous_row_count=len(before),current_row_count=len(after),
        changes=changes,counts=[dict(form=form,change=kind,count=n) for (form,kind),n in sorted(counts.items())],
        eligibility_transitions=[dict(form=form,previous=a,current=b,count=n)
            for (form,a,b),n in sorted(transitions.items())],
        source_history_authenticated=False,intermediate_revisions_verified=False,
        master_data_equivalence_verified=False,target_mapping_verified=False,
        history_persisted=False,write_authorized=False,production_authorized=False)


def _bank_plan(state,workspace,revision,combined,candidates):
    """Conservative all-or-nothing active bank allocations within one dossier.

    The read-only preflight checks both endpoints and cumulative capacities,
    including unresolved allocations. We additionally require every source
    journal line to be in this draft recipe. No selective partial matching.
    """
    rows=state['rows'].get(RECON,[])
    active=[r for r in rows if not r.get('deleted')]
    counts=preflight.inspect(state,workspace,revision,plan=combined)['bank_reconciliation']['counts']
    available={lid for _,_,lines in candidates for lid,_ in lines}
    reason=None; values=[]; seen=set()
    if counts.get('source_dependencies_consistent_normalized_journal_required',0)!=len(active):
        reason='source_preflight_unresolved_preserve'
    else:
        for r in active:
            v=r['values']
            if v['journal_line_id'] not in available:
                reason='journal_line_not_rehearsed_preserve';break
            # Missing methods are not silently interpreted as manual matching.
            if v.get('method') not in ('manual','automatic','suggested') or v.get('source_type') not in (None,'','manual','import','api','calculated'):
                reason='matching_metadata_unresolved_preserve';break
            comment=v.get('comment')
            if comment is not None and (not isinstance(comment,str) or '\x00' in comment or len(comment)>16384):
                reason='matching_metadata_unresolved_preserve';break
            when=b.dt(v,'matched_on');amount=b.amt(v,'matched_amount_base',positive=True)
            key=(v['bank_transaction_id'],v['journal_line_id'],when,amount,v['method'])
            if key in seen:reason='duplicate_matching_identity_preserve';break
            seen.add(key)
            values.append({'bank_transaction_id':key[0],'journal_line_id':key[1],'matched_on':when,'matched_amount_base':amount,'method':key[4],'comment':comment,**META})
    if reason:values=[]
    return values,{'source_rows':len(rows),'archived_rows':len(rows)-len(active),'candidate_rows':len(values),'active_rows_preserved':len(active)-len(values),'preservation_reason':reason,'preflight_counts':counts,'official_matching':False}


def _guard(conn):
    if not conn.in_transaction():raise ValueError('Outer recipe transaction required')
    if conn.dialect.name=='sqlite':
        if conn.engine.url.database not in (None,'',':memory:') or any(row[2] for row in conn.exec_driver_sql('PRAGMA database_list')):
            raise ValueError('Memory-only SQLite recipe required')
    elif conn.dialect.name=='postgresql':
        url=conn.engine.url
        if os.getenv('DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST')!='1' or url.host!='127.0.0.1' or url.database!='diavifin_test_rc301_v4_migration' or url.query:
            raise ValueError('Dedicated local PostgreSQL recipe required')
        db,version,isolation=conn.execute(text("SELECT current_database(), current_setting('server_version_num')::int, current_setting('transaction_isolation')")).one()
        if db!=url.database or isolation!='repeatable read':
            raise ValueError('Consistent PostgreSQL recipe transaction required')
        if version<150000 or conn.execute(text("SELECT count(*) FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='public' AND left(c.relname,6)='pilot_'")).scalar_one():
            raise ValueError('Invalid disposable PostgreSQL target')
    else:raise ValueError('Unsupported recipe backend')


def _empty(conn):
    for table in (ENTRY,LINE,RECON):
        if conn.execute(text(f'SELECT count(*) FROM {table}')).scalar_one():
            raise ValueError('Normalized journal target must be empty')


def _insert(conn,table,values):
    cols={ENTRY:ENTRY_COLS,LINE:LINE_COLS,RECON:RECON_COLS}[table]
    if set(values)!=set(cols):raise ValueError('Unexpected normalized journal columns')
    params={k:str(v) if isinstance(v,Decimal) and conn.dialect.name=='sqlite' else v for k,v in values.items()}
    return conn.execute(text(f'INSERT INTO {table} ({",".join(cols)}) VALUES ({",".join(":"+k for k in cols)}) RETURNING id'),params).scalar_one()


def verify(conn,expected_entries,expected_lines):
    """Exact independent readback; reject extra rows, changed values and imbalance."""
    totals=defaultdict(lambda:[Decimal(0),Decimal(0),set(),set()])
    for table,cols,expected in ((ENTRY,ENTRY_COLS,expected_entries),(LINE,LINE_COLS,expected_lines)):
        actual=conn.execute(text(f'SELECT id,{",".join(cols)} FROM {table}')).mappings().all()
        if len(actual)!=len(expected) or {r['id'] for r in actual}!=set(expected):raise ValueError('Normalized journal cardinality mismatch: '+table)
        for row in actual:
            if any(not rb.equal(row[k],expected[row['id']][k]) for k in cols):raise ValueError('Normalized journal field mismatch: '+table)
            if row['validation_status']!='draft' or (table==ENTRY and row['posting_state']!='draft'):
                raise ValueError('Official posting prohibited')
            if table==LINE:
                d,cr=Decimal(str(row['debit'])),Decimal(str(row['credit']))
                if not d.is_finite() or not cr.is_finite() or not ((d>0 and cr==0) or (cr>0 and d==0)) or row['entry_id'] not in expected_entries or row['company_id']!=expected_entries[row['entry_id']]['company_id']:
                    raise ValueError('Invalid normalized journal line')
                a=totals[row['entry_id']];a[0]+=d;a[1]+=cr;a[2].add(row['account_id']);a[3].add(row['line_number'])
    if set(totals)!=set(expected_entries) or any(d!=cr or d<=0 or len(ac)<2 or nums!=set(range(1,len(nums)+1)) for d,cr,ac,nums in totals.values()):
        raise ValueError('Normalized journal balance mismatch')
    return {'entries_verified':len(expected_entries),'lines_verified':len(expected_lines),'fields_verified':len(expected_entries)*len(ENTRY_COLS)+len(expected_lines)*len(LINE_COLS)}


def _resolve_source_mapping(conn,plan,company,ids):
    """Independently resolve each source identity to its staged SQL draft.

    Re-read the sealed reference map and resolve entry natural keys and line
    numbers, then check all fields against the source plan, not INSERT results.
    Temporary SQL identities never leave this rollback-only verification.
    """
    _guard(conn)
    if not conn.in_nested_transaction():raise ValueError('Source mapping requires rollback-only savepoint')
    params={'w':plan['workspace_id'],'r':plan['revision']}
    rows=conn.execute(text('SELECT source_id,target_id FROM pilot_bridge.source_map WHERE workspace_id=:w AND source_revision=:r'),params).all()
    sealed=dict(rows)
    if len(rows)!=len(sealed) or sealed!=ids:
        raise ValueError('Source reference map mismatch')
    bound=conn.execute(text('SELECT company_id,source_revision,source_state_sha256 FROM pilot_bridge.projection_manifest WHERE workspace_id=:w'),params).one()
    if tuple(bound)!=(company,plan['revision'],plan['source_sha256']):
        raise ValueError('Source mapping manifest mismatch')
    def index(table,cols,key):
        actual=conn.execute(text('SELECT id,'+','.join(cols)+' FROM '+table)).mappings().all()
        result={key(r):r for r in actual}
        if len(result)!=len(actual) or any(r['company_id']!=company for r in actual):
            raise ValueError('Ambiguous or out-of-scope target mapping')
        return result
    def entry_key(r):
        return (r['company_id'],r['journal_id'],r['period_id'],r['entry_number'])
    def line_key(r):
        return (r['company_id'],r['entry_id'],r['line_number'])
    entries=index(ENTRY,ENTRY_COLS,entry_key)
    lines=index(LINE,LINE_COLS,line_key)
    source_ids=set();mapped_entries=set();mapped_lines=set();entry_map=[];line_map=[]
    context=dict(workspace_id=plan['workspace_id'],company_id=company,
        source_revision=plan['revision'],source_sha256=plan['source_sha256'])
    def check(source,expected,target,cols,seen):
        if not isinstance(source,str) or not source or source in source_ids:
            raise ValueError('Duplicate or invalid source mapping identity')
        if target is None or target['id'] in seen or any(not rb.equal(target[k],expected[k]) for k in cols):
            raise ValueError('Source-to-target mapping mismatch')
        source_ids.add(source);seen.add(target['id'])
    for source_entry,entry,source_lines in plan['candidates']:
        ev={**entry,'company_id':company,'journal_id':sealed[entry['journal_id']],
            'period_id':sealed[entry['period_id']]}
        actual=entries.get(entry_key(ev))
        check(source_entry,ev,actual,ENTRY_COLS,mapped_entries)
        entry_map.append(dict(**context,source_entry_id=source_entry,target_entry_id=actual['id']))
        for source_line,line in source_lines:
            lv={**line,'company_id':company,'entry_id':actual['id'],
                'account_id':sealed[line['account_id']],
                **{k:sealed[line[k]] if line[k] is not None else None for k in ledger.AXES}}
            target_line=lines.get(line_key(lv))
            check(source_line,lv,target_line,LINE_COLS,mapped_lines)
            line_map.append(dict(**context,source_entry_id=source_entry,target_entry_id=actual['id'],
                source_line_id=source_line,target_line_id=target_line['id'],line_number=lv['line_number']))
    if len(mapped_entries)!=len(entries) or len(mapped_lines)!=len(lines):
        raise ValueError('Source mapping does not cover all staged rows')
    if len(mapped_entries)!=plan['report']['candidate_entries'] or len(mapped_lines)!=plan['report']['candidate_lines']:
        raise ValueError('Source mapping inventory mismatch')
    return entry_map,line_map


def verify_source_mapping(conn,plan,company,ids):
    entry_map,line_map=_resolve_source_mapping(conn,plan,company,ids)
    return dict(source_entry_mappings_verified=len(entry_map),
        source_line_mappings_verified=len(line_map),source_mapping_bijective=True,
        mapping_scope='rollback_only_drafts',durable_target_mapping_created=False)


ENTRY_MAP='pilot_bridge.journal_entry_identity'
LINE_MAP='pilot_bridge.journal_line_identity'
MAP_SEAL='pilot_bridge.journal_identity_seal'
MAP_GUARD='pilot_bridge.reject_journal_identity_mutation'
MAP_CONTEXT=('workspace_id','company_id','source_revision','source_sha256')
ENTRY_MAP_COLS=(*MAP_CONTEXT,'source_entry_id','target_entry_id')
LINE_MAP_COLS=(*ENTRY_MAP_COLS,'source_line_id','target_line_id','line_number')


def _mapping_registry_absent(conn):
    for name in (ENTRY_MAP,LINE_MAP,MAP_SEAL):
        if conn.dialect.name=='postgresql':
            exists=conn.execute(text('SELECT to_regclass(:name) IS NOT NULL'),{'name':name}).scalar_one()
        else:
            exists=conn.execute(text("SELECT count(*) FROM pilot_bridge.sqlite_master WHERE type='table' AND name=:name"),{'name':name.split('.')[1]}).scalar_one()
        if exists:raise ValueError('Journal identity registry must not preexist')
    if conn.dialect.name=='postgresql' and conn.execute(text('SELECT to_regprocedure(:name) IS NOT NULL'),{'name':MAP_GUARD+'()'}).scalar_one():
        raise ValueError('Journal identity guard must not preexist')


def _verify_mapping_registry(conn,entry_map,line_map):
    for table,cols,expected in ((ENTRY_MAP,ENTRY_MAP_COLS,entry_map),(LINE_MAP,LINE_MAP_COLS,line_map)):
        actual=conn.execute(text('SELECT '+','.join(cols)+' FROM '+table)).mappings().all()
        keys=lambda rows:{tuple(r[k] for k in cols) for r in rows}
        if len(actual)!=len(expected) or keys(actual)!=keys(expected):
            raise ValueError('Journal identity registry readback mismatch')
    wrong=conn.execute(text('SELECT count(*) FROM '+LINE_MAP+' m LEFT JOIN accounting.journal_line l '
        'ON l.company_id=m.company_id AND l.id=m.target_line_id '
        'WHERE l.id IS NULL OR l.entry_id<>m.target_entry_id OR l.line_number<>m.line_number')).scalar_one()
    if wrong:raise ValueError('Journal identity registry line relation mismatch')
    return dict(registry_entry_rows_verified=len(entry_map),registry_line_rows_verified=len(line_map))


def _registry_digest(entry_map,line_map):
    # All values are text or integers. Sort by the source key so physical read
    # order does not influence the fingerprint; include both mapping relations.
    payload=dict(entries=sorted(entry_map,key=lambda r:(r['workspace_id'],r['source_entry_id'])),
        lines=sorted(line_map,key=lambda r:(r['workspace_id'],r['source_line_id'])))
    return sha256(json.dumps(payload,sort_keys=True,separators=(',',':'),
        ensure_ascii=False,allow_nan=False).encode('utf-8')).hexdigest()


def _verify_registry_seal(conn,expected):
    rows=conn.execute(text('SELECT singleton,'+','.join(MAP_CONTEXT)+
        ',entry_count,line_count,mapping_sha256 FROM '+MAP_SEAL)).mappings().all()
    if len(rows)!=1 or dict(rows[0])!=expected:
        raise ValueError('Journal identity seal mismatch')
    entries=[dict(r) for r in conn.execute(text('SELECT '+','.join(ENTRY_MAP_COLS)+' FROM '+ENTRY_MAP)).mappings()]
    lines=[dict(r) for r in conn.execute(text('SELECT '+','.join(LINE_MAP_COLS)+' FROM '+LINE_MAP)).mappings()]
    if (len(entries),len(lines),_registry_digest(entries,lines))!=(expected['entry_count'],expected['line_count'],expected['mapping_sha256']):
        raise ValueError('Journal identity seal content mismatch')
    if any(any(r[k]!=expected[k] for k in MAP_CONTEXT) for r in entries+lines):
        raise ValueError('Journal identity seal revision mismatch')
    manifest=conn.execute(text('SELECT company_id,source_revision,source_state_sha256 FROM pilot_bridge.projection_manifest WHERE workspace_id=:w'),{'w':expected['workspace_id']}).one()
    if tuple(manifest)!=(expected['company_id'],expected['source_revision'],expected['source_sha256']):
        raise ValueError('Journal identity seal manifest mismatch')


def _seal_mapping_registry(conn,plan,company,entry_map,line_map,*,bind_history=False):
    pg=conn.dialect.name=='postgresql'
    fk=',FOREIGN KEY(workspace_id,company_id) REFERENCES pilot_bridge.projection_manifest(workspace_id,company_id)' if pg else ''
    if pg and bind_history:
        fk+=(',CONSTRAINT journal_identity_history_fk FOREIGN KEY(workspace_id,company_id,source_revision,source_sha256) REFERENCES '+
            HISTORY_TABLE+'(workspace_id,company_id,source_revision,source_state_sha256)')
    conn.execute(text('CREATE TABLE '+MAP_SEAL+
        ' (singleton integer PRIMARY KEY CHECK(singleton=1),workspace_id text NOT NULL,company_id bigint NOT NULL,'
        'source_revision integer NOT NULL CHECK(source_revision>=0),source_sha256 text NOT NULL CHECK(length(source_sha256)=64),'
        'entry_count integer NOT NULL CHECK(entry_count>=0),line_count integer NOT NULL CHECK(line_count>=0),'
        'mapping_sha256 text NOT NULL CHECK(length(mapping_sha256)=64)'+fk+')'))
    expected=dict(singleton=1,workspace_id=plan['workspace_id'],company_id=company,
        source_revision=plan['revision'],source_sha256=plan['source_sha256'],
        entry_count=len(entry_map),line_count=len(line_map),mapping_sha256=_registry_digest(entry_map,line_map))
    cols=tuple(expected)
    conn.execute(text('INSERT INTO '+MAP_SEAL+' ('+','.join(cols)+') VALUES ('+
        ','.join(':'+k for k in cols)+')'),expected)
    _verify_registry_seal(conn,expected)
    # Single sealed snapshot per isolated recipe. No append/reseal path,
    # and no trigger attached to the existing accounting or manifest tables.
    if pg:
        # Use a SQL single-quoted function body with doubled interior quotes.
        # Avoid transport-sensitive dollar quoting of this DDL statement.
        conn.execute(text("CREATE FUNCTION "+MAP_GUARD+"() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog AS "
            "'BEGIN RAISE EXCEPTION ''Journal identity registry sealed'' USING ERRCODE=''55000''; END;'"))
        conn.execute(text('REVOKE ALL ON FUNCTION '+MAP_GUARD+'() FROM PUBLIC'))
        for table in (ENTRY_MAP,LINE_MAP,MAP_SEAL):
            conn.execute(text('REVOKE ALL ON '+table+' FROM PUBLIC'))
            conn.execute(text('CREATE TRIGGER journal_identity_immutable BEFORE INSERT OR UPDATE OR DELETE OR TRUNCATE ON '+table+' FOR EACH STATEMENT EXECUTE FUNCTION '+MAP_GUARD+'()'))
    else:
        for table in (ENTRY_MAP,LINE_MAP,MAP_SEAL):
            name=table.split('.')[1]
            for verb in ('INSERT','UPDATE','DELETE'):
                conn.execute(text('CREATE TRIGGER pilot_bridge.'+name+'_sealed_'+verb.lower()+
                    ' BEFORE '+verb+' ON '+name+" BEGIN SELECT RAISE(ABORT, 'Journal identity registry sealed'); END"))
    # Negative tests use nested savepoints so PG errors cannot poison the
    # surrounding recipe transaction. Verify the specific guard, not just
    # a duplicate-key or unrelated failure.
    blocked=0
    for table,first,rows in ((ENTRY_MAP,'source_entry_id',entry_map),
        (LINE_MAP,'source_line_id',line_map),(MAP_SEAL,'singleton',[expected])):
        commands=[]
        if pg or rows:
            commands.extend(('UPDATE '+table+' SET '+first+'='+first,
                'DELETE FROM '+table,'INSERT INTO '+table+' SELECT * FROM '+table))
        if pg:
            # PostgreSQL checks referencing foreign keys before firing TRUNCATE
            # triggers. Include the dependent mapping table explicitly for the
            # parent test, without CASCADE or any accounting table in the list.
            targets=table+(','+LINE_MAP if table==ENTRY_MAP else '')
            commands.append('TRUNCATE TABLE '+targets)
        for sql in commands:
            sp=conn.begin_nested()
            try:
                conn.execute(text(sql))
            except DBAPIError as exc:
                state=getattr(exc.orig,'sqlstate',None) or getattr(exc.orig,'pgcode',None)
                if 'Journal identity registry sealed' not in str(exc.orig) or (pg and state!='55000'):
                    # Emit only operation, static table name and SQLSTATE.
                    # Never log identifiers, business data or connection strings.
                    raise ValueError('Unexpected registry mutation error: '+sql.split()[0]+
                        ' '+table+' SQLSTATE='+str(state)) from exc
                blocked+=1
            else:
                raise ValueError('Sealed journal registry accepted mutation')
            finally:sp.rollback()
    _verify_registry_seal(conn,expected)
    return dict(registry_seal_verified=True,registry_revision_verified=True,
        registry_mutations_blocked=blocked,registry_single_snapshot=True,
        registry_history_migration_supported=False)


def _rehearse_mapping_registry(conn,plan,company,ids,*,bind_history=False):
    """Create the proposed persistent structure only inside the disposable savepoint.

    Never alter the sealed generic source map. SQLite checks data and uniqueness;
    physical foreign keys are PostgreSQL-only. The outer rehearsal always rolls back.
    """
    _guard(conn)
    if not conn.in_nested_transaction():raise ValueError('Registry savepoint required')
    _mapping_registry_absent(conn)
    entry_map,line_map=_resolve_source_mapping(conn,plan,company,ids)
    pg=conn.dialect.name=='postgresql'
    context="workspace_id text NOT NULL,company_id bigint NOT NULL,source_revision integer NOT NULL CHECK(source_revision>=0),source_sha256 text NOT NULL CHECK(length(source_sha256)=64)"
    entry="source_entry_id text NOT NULL CHECK(length(source_entry_id)>0),target_entry_id bigint NOT NULL"
    scope="workspace_id,company_id,source_revision,source_sha256,source_entry_id,target_entry_id"
    efk=(",FOREIGN KEY(workspace_id,company_id) REFERENCES pilot_bridge.projection_manifest(workspace_id,company_id),"
         "FOREIGN KEY(company_id,target_entry_id) REFERENCES accounting.journal_entry(company_id,id)") if pg else ''
    lfk=(",FOREIGN KEY("+scope+") REFERENCES "+ENTRY_MAP+"("+scope+"),"
         "FOREIGN KEY(company_id,target_line_id) REFERENCES accounting.journal_line(company_id,id)") if pg else ''
    conn.execute(text('CREATE TABLE '+ENTRY_MAP+' ('+context+','+entry+
        ',PRIMARY KEY(workspace_id,source_entry_id),UNIQUE(company_id,target_entry_id),UNIQUE('+scope+')'+efk+')'))
    conn.execute(text('CREATE TABLE '+LINE_MAP+' ('+context+','+entry+
        ',source_line_id text NOT NULL CHECK(length(source_line_id)>0),target_line_id bigint NOT NULL,'
        'line_number integer NOT NULL CHECK(line_number>0),PRIMARY KEY(workspace_id,source_line_id),'
        'UNIQUE(company_id,target_line_id),UNIQUE(company_id,target_entry_id,line_number)'+lfk+')'))
    if pg:
        conn.execute(text('REVOKE ALL ON '+ENTRY_MAP+','+LINE_MAP+' FROM PUBLIC'))
    for table,cols,rows in ((ENTRY_MAP,ENTRY_MAP_COLS,entry_map),(LINE_MAP,LINE_MAP_COLS,line_map)):
        if rows:
            conn.execute(text('INSERT INTO '+table+' ('+','.join(cols)+') VALUES ('+
                ','.join(':'+k for k in cols)+')'),rows)
    proof=_verify_mapping_registry(conn,entry_map,line_map)
    seal=_seal_mapping_registry(conn,plan,company,entry_map,line_map,bind_history=bind_history)
    return {**proof,**seal,'registry_schema_rehearsed':True,'registry_postgresql_fks_declared':pg,
        'registry_persisted':False}


HISTORY_TABLE='pilot_bridge.journal_history_revision'
HISTORY_GUARD='pilot_bridge.reject_journal_history_mutation'
HISTORY_FIELDS=('source_revision','source_state_sha256','previous_revision','previous_state_sha256',
    'journal_row_count','journal_event_count')
HISTORY_COLS=('workspace_id','company_id','manifest_sha256',*HISTORY_FIELDS)


def validate_history_manifest(manifest,state,workspace,revision):
    """Check a bounded evidence chain against the exact selected source head.

    Hash consistency is not archive authentication or proof of historical
    signatures. This input cannot authorize a production migration.
    """
    def digest(v):
        return isinstance(v,str) and len(v)==64 and all(c in '0123456789abcdef' for c in v)
    def integer(v):
        return type(v) is int and 0<=v<=2147483647
    if not isinstance(manifest,dict) or set(manifest)!={'workspace_id','revisions','manifest_sha256'}:
        raise ValueError('Invalid revision manifest fields')
    if not isinstance(workspace,str) or not 1<=len(workspace)<=128 or chr(0) in workspace or manifest['workspace_id']!=workspace or not integer(revision):
        raise ValueError('Invalid revision manifest scope')
    items=manifest['revisions']
    if not isinstance(items,list) or not 1<=len(items)<=256 or not digest(manifest['manifest_sha256']):
        raise ValueError('Invalid revision manifest interval')
    previous=None
    for row in items:
        if not isinstance(row,dict) or set(row)!=set(HISTORY_FIELDS):
            raise ValueError('Invalid revision manifest row')
        if not all(integer(row[k]) for k in ('source_revision','journal_row_count','journal_event_count')) or not digest(row['source_state_sha256']):
            raise ValueError('Invalid revision manifest values')
        if row['journal_event_count']>row['journal_row_count']:
            raise ValueError('Excess historical events')
        if previous is None:
            if row['previous_revision'] is not None or row['previous_state_sha256'] is not None or row['journal_event_count']!=0:
                raise ValueError('Invalid revision baseline')
        elif (type(row['previous_revision']) is not int or row['source_revision']!=previous['source_revision']+1
                or row['previous_revision']!=previous['source_revision']
                or row['previous_state_sha256']!=previous['source_state_sha256']
                or row['journal_row_count']<previous['journal_row_count']):
            raise ValueError('Broken revision chain')
        previous=row
    count=sum(len(state['rows'].get(form,[])) for form in (ENTRY,LINE))
    if (previous['source_revision'],previous['source_state_sha256'],previous['journal_row_count'])!=(revision,b.state_digest(state),count):
        raise ValueError('Revision manifest does not match selected source')
    if b.state_digest(dict(workspace_id=workspace,revisions=items))!=manifest['manifest_sha256']:
        raise ValueError('Revision manifest digest mismatch')
    return [dict(row) for row in items]


def _history_registry_absent(conn):
    if conn.dialect.name=='postgresql':
        exists=conn.execute(text('SELECT to_regclass(:name) IS NOT NULL'),{'name':HISTORY_TABLE}).scalar_one()
    else:
        exists=conn.execute(text("SELECT count(*) FROM pilot_bridge.sqlite_master WHERE type='table' AND name=:name"),{'name':HISTORY_TABLE.split('.')[1]}).scalar_one()
    if exists:raise ValueError('Journal history registry must not preexist')
    if conn.dialect.name=='postgresql' and conn.execute(text('SELECT to_regprocedure(:name) IS NOT NULL'),{'name':HISTORY_GUARD+'()'}).scalar_one():
        raise ValueError('Journal history guard must not preexist')


def _verify_history_rows(conn,expected):
    actual=[dict(r) for r in conn.execute(text('SELECT '+','.join(HISTORY_COLS)+' FROM '+HISTORY_TABLE+
        ' ORDER BY source_revision')).mappings()]
    if actual!=expected:raise ValueError('History registry readback mismatch')


def _seal_history_registry(conn,expected):
    """Seal the entire staged interval after its physical FK test."""
    pg=conn.dialect.name=='postgresql'
    message='Journal history registry sealed'
    if pg:
        conn.execute(text("CREATE FUNCTION "+HISTORY_GUARD+"() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog AS "
            "'BEGIN RAISE EXCEPTION ''Journal history registry sealed'' USING ERRCODE=''55000''; END;'"))
        conn.execute(text('REVOKE ALL ON FUNCTION '+HISTORY_GUARD+'() FROM PUBLIC'))
        conn.execute(text('CREATE TRIGGER journal_history_immutable BEFORE INSERT OR UPDATE OR DELETE OR TRUNCATE ON '+
            HISTORY_TABLE+' FOR EACH STATEMENT EXECUTE FUNCTION '+HISTORY_GUARD+'()'))
    else:
        name=HISTORY_TABLE.split('.')[1]
        for verb in ('INSERT','UPDATE','DELETE'):
            conn.execute(text('CREATE TRIGGER pilot_bridge.'+name+'_sealed_'+verb.lower()+
                ' BEFORE '+verb+' ON '+name+" BEGIN SELECT RAISE(ABORT, 'Journal history registry sealed'); END"))
    commands=['UPDATE '+HISTORY_TABLE+' SET source_revision=source_revision',
        'DELETE FROM '+HISTORY_TABLE,'INSERT INTO '+HISTORY_TABLE+' SELECT * FROM '+HISTORY_TABLE]
    if pg:commands.append('TRUNCATE TABLE '+HISTORY_TABLE)
    blocked=0
    for sql in commands:
        sp=conn.begin_nested()
        try:conn.execute(text(sql))
        except DBAPIError as exc:
            code=getattr(exc.orig,'sqlstate',None) or getattr(exc.orig,'pgcode',None)
            if message not in str(exc.orig) or (pg and code!='55000'):
                raise ValueError('Unexpected history mutation error') from exc
            blocked+=1
        else:raise ValueError('Sealed history registry accepted mutation')
        finally:sp.rollback()
    _verify_history_rows(conn,expected)
    return blocked


def _stage_history_manifest(conn,state,workspace,revision,manifest):
    _guard(conn);_history_registry_absent(conn)
    if not conn.in_nested_transaction():raise ValueError('History registry savepoint required')
    rows=validate_history_manifest(manifest,state,workspace,revision)
    company,source_rev,source_sha=conn.execute(text(
        'SELECT company_id,source_revision,source_state_sha256 FROM pilot_bridge.projection_manifest WHERE workspace_id=:w'),
        {'w':workspace}).one()
    if (source_rev,source_sha)!=(revision,b.state_digest(state)):
        raise ValueError('History target manifest mismatch')
    pg=conn.dialect.name=='postgresql'
    expected=[dict(workspace_id=workspace,company_id=company,manifest_sha256=manifest['manifest_sha256'],**r) for r in rows]
    fk=(',FOREIGN KEY(workspace_id,company_id) REFERENCES pilot_bridge.projection_manifest(workspace_id,company_id),'
        'FOREIGN KEY(workspace_id,company_id,previous_revision,previous_state_sha256) REFERENCES '+HISTORY_TABLE+
        '(workspace_id,company_id,source_revision,source_state_sha256)') if pg else ''
    conn.execute(text('CREATE TABLE '+HISTORY_TABLE+' (workspace_id text NOT NULL,company_id bigint NOT NULL,'
        'manifest_sha256 text NOT NULL CHECK(length(manifest_sha256)=64),'
        'source_revision integer NOT NULL CHECK(source_revision>=0),'
        'source_state_sha256 text NOT NULL CHECK(length(source_state_sha256)=64),'
        'previous_revision integer,previous_state_sha256 text,'
        'journal_row_count integer NOT NULL CHECK(journal_row_count>=0),'
        'journal_event_count integer NOT NULL CHECK(journal_event_count>=0 AND journal_event_count<=journal_row_count),'
        'CHECK((previous_revision IS NULL AND previous_state_sha256 IS NULL AND journal_event_count=0) OR '
        '(previous_revision IS NOT NULL AND previous_revision>=0 AND previous_revision=source_revision-1 AND '
        'previous_state_sha256 IS NOT NULL AND length(previous_state_sha256)=64)),'
        'PRIMARY KEY(workspace_id,source_revision),'
        'UNIQUE(workspace_id,company_id,source_revision,source_state_sha256)'+fk+')'))
    if pg:conn.execute(text('REVOKE ALL ON '+HISTORY_TABLE+' FROM PUBLIC'))
    # Insert ordered rows one by one so the parent FK is satisfied even
    # on drivers that do not batch executemany as a single statement.
    ins=text('INSERT INTO '+HISTORY_TABLE+' ('+','.join(HISTORY_COLS)+') VALUES ('+
        ','.join(':'+k for k in HISTORY_COLS)+')')
    for row in expected:conn.execute(ins,row)
    actual=[dict(r) for r in conn.execute(text('SELECT '+','.join(HISTORY_COLS)+' FROM '+HISTORY_TABLE+
        ' ORDER BY source_revision')).mappings()]
    if actual!=expected:raise ValueError('History registry readback mismatch')
    fk_rejected=False
    if pg and len(expected)>1:
        inner=conn.begin_nested()
        try:
            # A wrong but well-formed predecessor digest must be rejected
            # by the physical self-reference, not just by application code.
            wrong='0'*64 if expected[-1]['previous_state_sha256']!='0'*64 else '1'*64
            conn.execute(text('UPDATE '+HISTORY_TABLE+' SET previous_state_sha256=:bad WHERE source_revision=:r'),
                dict(bad=wrong,r=revision))
        except DBAPIError as exc:
            if (getattr(exc.orig,'sqlstate',None) or getattr(exc.orig,'pgcode',None))!='23503':
                raise ValueError('Unexpected history FK test error') from exc
            fk_rejected=True
        else:raise ValueError('Broken history predecessor accepted')
        finally:inner.rollback()
    actual=[dict(r) for r in conn.execute(text('SELECT '+','.join(HISTORY_COLS)+' FROM '+HISTORY_TABLE+
        ' ORDER BY source_revision')).mappings()]
    if actual!=expected:raise ValueError('History registry changed during recipe')

    blocked=_seal_history_registry(conn,expected)
    return dict(history_schema_rehearsed=True,history_revisions_verified=len(rows),
        history_manifest_sha256=manifest['manifest_sha256'],history_postgresql_fks_declared=pg,
        history_predecessor_fk_rejection_verified=fk_rejected,history_seal_verified=True,
        history_mutations_blocked=blocked,archive_authenticated_by_target=False,
        historical_target_ids_verified=False,history_persisted=False,production_authorized=False)


def _verify_history_mapping_binding(conn,manifest,workspace,revision):
    """Re-read the protected history head and current mapping seal together."""
    row=conn.execute(text('SELECT h.workspace_id,h.company_id,h.source_revision,h.source_state_sha256,'
        'h.manifest_sha256,m.entry_count,m.line_count FROM '+HISTORY_TABLE+' h JOIN '+MAP_SEAL+' m ON '
        'm.workspace_id=h.workspace_id AND m.company_id=h.company_id AND m.source_revision=h.source_revision '
        'AND m.source_sha256=h.source_state_sha256 WHERE h.workspace_id=:w AND h.source_revision=:r'),
        {'w':workspace,'r':revision}).mappings().one()
    head=manifest['revisions'][-1]
    if row['source_state_sha256']!=head['source_state_sha256'] or row['manifest_sha256']!=manifest['manifest_sha256']:
        raise ValueError('History and journal identity seal disagree')
    if row['entry_count']+row['line_count']>head['journal_row_count']:
        raise ValueError('History and journal identity cardinality mismatch')
    pg=conn.dialect.name=='postgresql'
    if pg and conn.execute(text("SELECT count(*) FROM pg_catalog.pg_constraint "
        "WHERE conrelid=to_regclass(:seal) AND confrelid=to_regclass(:history) "
        "AND conname='journal_identity_history_fk' AND contype='f' AND convalidated"),
        {'seal':MAP_SEAL,'history':HISTORY_TABLE}).scalar_one()!=1:
        raise ValueError('History identity binding FK absent')
    return dict(history_mapping_head_bound=True,history_mapping_fk_verified=pg,
        mapped_current_entry_count=row['entry_count'],mapped_current_line_count=row['line_count'])


def rehearse_history_manifest(conn,state,workspace,revision,manifest):
    """Exercise a proposed multi-revision SQL schema in a disposable savepoint."""
    _guard(conn);_empty(conn);_history_registry_absent(conn)
    reader.read_verified(conn,state,workspace,revision)
    sp=conn.begin_nested()
    try:proof=_stage_history_manifest(conn,state,workspace,revision,manifest)
    finally:
        sp.rollback();_history_registry_absent(conn)
    _empty(conn);reader.read_verified(conn,state,workspace,revision)
    return {**proof,'rolled_back':True}


def verify_bank(conn,expected):
    rows=conn.execute(text(f'SELECT id,{",".join(RECON_COLS)} FROM {RECON}')).mappings().all()
    if len(rows)!=len(expected) or {r['id'] for r in rows}!=set(expected):raise ValueError('Bank rehearsal cardinality mismatch')
    for r in rows:
        if r['validation_status']!='draft' or any(not rb.equal(r[k],expected[r['id']][k]) for k in RECON_COLS):
            raise ValueError('Bank rehearsal field mismatch')
    return {'bank_rows_verified':len(rows),'bank_fields_verified':len(rows)*len(RECON_COLS)}


def _stage(conn,plan,company,ids):
    """Private staging helper. Caller owns rollback-only savepoint and verifies."""
    _guard(conn);_empty(conn)
    if not conn.in_nested_transaction():raise ValueError('Rollback-only savepoint required')
    entries={};lines={};source_line_ids={};bank_expected={}
    for _,entry,source_lines in plan['candidates']:
        ev={**entry,'company_id':company,'journal_id':ids[entry['journal_id']],'period_id':ids[entry['period_id']]}
        eid=_insert(conn,ENTRY,ev);entries[eid]=ev
        for source_line_id,line in source_lines:
            lv={**line,'company_id':company,'entry_id':eid,'account_id':ids[line['account_id']],**{k:ids[line[k]] if line[k] is not None else None for k in ledger.AXES}}
            lid=_insert(conn,LINE,lv);lines[lid]=lv;source_line_ids[source_line_id]=lid
    for bank in plan['bank_rows']:
        bv={**bank,'company_id':company,'bank_transaction_id':ids[bank['bank_transaction_id']],'journal_line_id':source_line_ids[bank['journal_line_id']]}
        bid=_insert(conn,RECON,bv);bank_expected[bid]=bv
    return entries,lines,bank_expected


def _verify_matching_handoff(conn,state,plan,company,ids,selection):
    """Read-only bridge from auxiliary source inventory to sealed SQL drafts.

    A mapped candidate is not an executable matching request: the normalized
    references and journal remain drafts, without certified residuals or rights.
    """
    from . import auxiliary_ledger as auxiliary
    _guard(conn)
    if not conn.in_nested_transaction():raise ValueError('Matching handoff savepoint required')
    spec=auxiliary.Selection.model_validate(selection)
    if spec.revision!=plan['revision']:raise ValueError('Stale matching source selection')
    companies=[r['id'] for r in state['rows'].get('core.company',[]) if not r.get('deleted')]
    if len(companies)!=1:raise ValueError('Matching handoff company ambiguous')
    records={r['id']:(form,r) for form,rows in state['rows'].items() for r in rows}
    inventory=auxiliary.report(records,companies[0],spec)['matching_preflight']
    rows=inventory['lines']
    if inventory['source_line_count']!=len(rows) or len({r['line_id'] for r in rows})!=len(rows):
        raise ValueError('Matching source inventory mismatch')
    target=conn.execute(text('SELECT m.source_line_id,m.source_entry_id,m.source_revision,m.source_sha256,'
        'l.account_id,l.auxiliary_code,l.debit,l.credit,l.validation_status AS line_status,'
        'e.accounting_date,e.posting_state,e.validation_status AS entry_status,'
        'a.code AS account_code,a.validation_status AS account_status,a.auxiliary_type,'
        'p.fiscal_year_id FROM '+LINE_MAP+' m JOIN '+LINE+' l ON (l.company_id,l.id)=(m.company_id,m.target_line_id) '
        'JOIN '+ENTRY+' e ON (e.company_id,e.id)=(m.company_id,m.target_entry_id) AND e.id=l.entry_id '
        'JOIN accounting.account a ON (a.company_id,a.id)=(l.company_id,l.account_id) '
        'JOIN core.period p ON (p.company_id,p.id)=(e.company_id,e.period_id) '
        'WHERE m.workspace_id=:w AND m.company_id=:c'),
        {'w':plan['workspace_id'],'c':company}).mappings().all()
    mapped={r['source_line_id']:r for r in target}
    staged={lid for _,_,lines in plan['candidates'] for lid,_ in lines}
    if len(mapped)!=len(target) or set(mapped)!=staged:
        raise ValueError('Matching handoff incomplete identity mapping')
    counts=Counter()
    for row in rows:
        candidate=not row['blockers']
        item=mapped.get(row['line_id'])
        if item is None:
            counts['preserved_candidate' if candidate else 'preserved_blocked']+=1
            continue
        if (item['source_entry_id']!=row['entry_id'] or item['source_revision']!=plan['revision']
                or item['source_sha256']!=plan['source_sha256'] or item['account_id']!=ids.get(row['account_id'])
                or item['account_code']!=row['account_code'] or item['fiscal_year_id']!=ids.get(spec.year_id)
                or str(item['accounting_date'])!=row['date'] or (item['auxiliary_code'] or '')!=row['party_code']
                or not rb.equal(item['debit'],Decimal(row['debit'])) or not rb.equal(item['credit'],Decimal(row['credit']))
                or item['posting_state']!='draft' or item['entry_status']!='draft' or item['line_status']!='draft'):
            raise ValueError('Matching handoff line mismatch')
        if candidate:
            party=conn.execute(text('SELECT account_id,code,is_customer,is_supplier,validation_status '
                'FROM operations.party WHERE company_id=:c AND id=:p'),
                {'c':company,'p':ids.get(row['party_id'])}).mappings().one_or_none()
            role=item['auxiliary_type']
            if (party is None or party['account_id']!=item['account_id'] or party['code']!=row['party_code']
                    or role not in ('customer','supplier') or not party['is_'+role]
                    or item['account_status']!='draft' or party['validation_status']!='draft'):
                raise ValueError('Matching handoff party mismatch')
        counts['mapped_candidate' if candidate else 'mapped_blocked']+=1
    if sum(counts.values())!=len(rows) or counts['mapped_candidate']+counts['preserved_candidate']!=inventory['source_candidate_count']:
        raise ValueError('Matching handoff cardinality mismatch')
    return dict(matching_handoff=dict(source_lines=len(rows),source_candidates=inventory['source_candidate_count'],
        source_blockers=inventory['blockers'],mapped_draft_candidates=counts['mapped_candidate'],
        mapped_blocked_lines=counts['mapped_blocked'],preserved_candidates=counts['preserved_candidate'],
        preserved_blocked_lines=counts['preserved_blocked'],source_mapping_verified=True,
        executable_requests=0,residuals_verified=False,coverage_certified=False,
        durable_target_mapping_created=False,write_authorized=False,production_authorized=False))


def rehearse(conn,state,workspace,revision,*,history_manifest=None,matching_selection=None):
    """Rebuild from source, reconcile sealed SQL, insert drafts then always rollback.
    No public or HTTP entry point. PG identity sequences can advance in the disposable DB.
    """
    if matching_selection is not None and history_manifest is None:
        raise ValueError('Matching handoff requires a history manifest')
    _guard(conn);plan=prepare(state,workspace,revision)
    reader.read_verified(conn,state,workspace,revision);_empty(conn);_mapping_registry_absent(conn);_history_registry_absent(conn)
    company=conn.execute(text('SELECT company_id FROM pilot_bridge.projection_manifest WHERE workspace_id=:w'),{'w':workspace}).scalar_one()
    ids={r['source_id']:r['target_id'] for r in conn.execute(text('SELECT source_id,target_id FROM pilot_bridge.source_map WHERE workspace_id=:w AND source_revision=:r'),{'w':workspace,'r':revision}).mappings()}
    sp=conn.begin_nested()
    try:
        history_proof={} if history_manifest is None else _stage_history_manifest(conn,state,workspace,revision,history_manifest)
        entries,lines,bank_expected=_stage(conn,plan,company,ids)
        if conn.dialect.name=='postgresql':conn.execute(text('SET CONSTRAINTS ALL IMMEDIATE'))
        proof={**verify(conn,entries,lines),**verify_bank(conn,bank_expected),
               **verify_source_mapping(conn,plan,company,ids),
               **_rehearse_mapping_registry(conn,plan,company,ids,bind_history=history_manifest is not None),**history_proof}
        if history_manifest is not None:proof.update(_verify_history_mapping_binding(conn,history_manifest,workspace,revision))
        if matching_selection is not None:proof.update(_verify_matching_handoff(conn,state,plan,company,ids,matching_selection))
    finally:
        sp.rollback()
        _mapping_registry_absent(conn);_history_registry_absent(conn)
    _empty(conn);reader.read_verified(conn,state,workspace,revision)
    return {**plan['report'],**proof,'rolled_back':True,'normalized_rows_persisted':0,'postgresql_executed':conn.dialect.name=='postgresql','official_posting':False}



def rehearse_from_archive(conn,archive,scratch,source,workspace,expected_revision,*,start_revision=0,matching_selection=None):
    """Authenticate the archive before staging drafts on the isolated target.

    The caller must provide an existing disposable projection of the same
    workspace and head. No live source connection, SQL publication or commit.
    """
    from .migration_preservation import verified_journal_snapshot
    _guard(conn)
    with verified_journal_snapshot(archive,scratch,source,workspace,expected_revision,
            start_revision=start_revision) as (snap,manifest,evidence):
        item=snap['workspaces'][workspace]
        result=rehearse(conn,item['state'],workspace,item['revision'],
            history_manifest=manifest,matching_selection=matching_selection)
        if (result['history_manifest_sha256']!=evidence['history_manifest_sha256'] or
                result['history_revisions_verified']!=evidence['history_revisions_verified'] or
                not result['history_mapping_head_bound'] or not result['rolled_back'] or
                result['normalized_rows_persisted']!=0 or result['production_authorized'] is not False):
            raise ValueError('Archive and SQL rehearsal evidence mismatch')
    return {**result,'archive_handoff':{**evidence,'source_unchanged':True,
        'archive_unchanged':True,'temporary_restore_removed':True,
        'production_authorized':False}}
