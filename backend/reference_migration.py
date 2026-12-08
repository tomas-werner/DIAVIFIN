"""RC22: private, all-workspace reference inventory and disposable SQL rehearsal.

Global reference tables have no tenant key. Never publish real workspace data to
these tables: the source of truth, ACLs and histories stay in the pilot. Only
synthetic fixtures may be used for SQL rehearsal, which always rolls back.
"""
import argparse
from collections import Counter, defaultdict
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
import json
import os
import re
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import make_url
from . import normalized_bridge as b, legacy_normalization as legacy
from . import analysis_projection as a
from .migration_readback import equal

FX = 'reference.exchange_rate'
OBS = 'reference.economic_observation'
CONTRACT = {
    FX: {'base_currency':'c!', 'quote_currency':'c!', 'rate_date':'d!', 'rate':'x!', 'source_reference':'t!'},
    OBS: {'indicator_code':'t!', 'indicator_label':'t!', 'country_code':'t', 'sector_code':'t',
          'observed_on':'d!', 'value':'a!', 'unit':'t!', 'source_reference':'t!',
          'population_description':'t', 'sample_size':'z', 'statistic':'t',
          'published_on':'d', 'retrieved_at':'D!'},
}
TABLES = tuple(CONTRACT)
# Conservative observation identity. A changed value, label, publication or
# retrieval date for the same identity is a conflict, not a version to overwrite.
KEYS = {FX: ('base_currency','quote_currency','rate_date','source_reference'),
        OBS: ('indicator_code','country_code','sector_code','observed_on','unit',
              'source_reference','population_description','statistic')}


def values(form, raw):
    if not isinstance(raw,dict) or any(k not in CONTRACT[form] and not legacy.blank(v) for k,v in raw.items()):
        raise ValueError('Unmapped reference field')
    v = {k:a.convert(raw,k,kind) for k,kind in CONTRACT[form].items()}
    if form == FX and v['base_currency'] == v['quote_currency']:
        raise ValueError('Identical currencies')
    if form == OBS:
        if v['country_code'] is not None and not re.fullmatch('[A-Z]{2}',v['country_code']):
            raise ValueError('Country format')
        if v['sector_code'] is not None and v['sector_code'] not in b.SECTORS:
            raise ValueError('Unknown sector')
        if v['published_on'] is not None and not v['observed_on'] <= v['published_on'] <= v['retrieved_at'].date():
            raise ValueError('Publication chronology')
        if v['observed_on'] > v['retrieved_at'].date():
            raise ValueError('Observation chronology')
    return v


def prepare(workspaces):
    """Private in-memory plan. Every source record is counted, never published.

    Cross-workspace collisions with different payloads or statuses preserve all
    competing origins. Even exact duplicates retain individual provenance.
    No approval or global visibility is inferred from a source status.
    """
    groups = defaultdict(list); blocked_keys = set(); inventory = {f:Counter() for f in TABLES}
    for wid, item in sorted(workspaces.items()):
        if not isinstance(wid,str) or not wid or type(item['revision']) is not int or item['revision']<0:
            raise ValueError('Invalid source workspace identity')
        state=item['state']; digest=b.state_digest(state); seen=set()
        for form in TABLES:
            for row in state['rows'].get(form,[]):
                rid=row.get('id'); counts=inventory[form]; counts['source_rows']+=1
                if not isinstance(rid,str) or not rid or rid in seen:
                    raise ValueError('Ambiguous source identifier')
                seen.add(rid)
                if row.get('deleted'):
                    counts['archived_preserve']+=1; continue
                if row.get('company') not in ('',None) or row.get('year') not in ('',None):
                    counts['scope_preserve']+=1; continue
                try:
                    status=row.get('status')
                    if status not in ('draft','submitted','reviewed','approved','rejected'):
                        raise ValueError('Unknown source status')
                    v=values(form,row['values'])
                except (ValueError,TypeError,KeyError,ArithmeticError,OverflowError):
                    counts['invalid_preserve']+=1
                    # If the logical identity can still be established, do not
                    # select another workspace's value as the implicit winner.
                    try:
                        identity=tuple(a.convert(row['values'],k,CONTRACT[form][k]) for k in KEYS[form])
                        blocked_keys.add((form,identity))
                    except (ValueError,TypeError,KeyError,ArithmeticError,OverflowError):
                        pass
                    continue
                origin={'workspace_id':wid,'source_revision':item['revision'],'source_id':rid,
                        'source_status':status,'source_state_sha256':digest,'row_sha256':legacy.sha(row)}
                groups[(form,tuple(v[k] for k in KEYS[form]))].append((v,origin))
    planned=[]
    for (form,key), candidates in groups.items():
        first=candidates[0]
        if (form,key) in blocked_keys or any(v!=first[0] or origin['source_status']!=first[1]['source_status'] for v,origin in candidates):
            inventory[form]['conflict_preserve']+=len(candidates); continue
        origins=[o for _,o in candidates]
        inventory[form]['candidate_source_rows']+=len(origins)
        inventory[form]['candidate_target_rows']+=1
        inventory[form]['exact_duplicate_origins']+=len(origins)-1
        planned.append({'table':form,'values':first[0],'origins':origins})
    for c in inventory.values():
        if c['source_rows'] != sum(c[k] for k in ('archived_preserve','scope_preserve','invalid_preserve','conflict_preserve','candidate_source_rows')):
            raise ValueError('Unreconciled reference inventory')
    report={'scope':'private_global_reference_inventory','workspace_count':len(workspaces),
            'forms':{f:dict(inventory[f]) for f in TABLES},'source_rows':sum(c['source_rows'] for c in inventory.values()),
            'candidate_source_rows':sum(c['candidate_source_rows'] for c in inventory.values()),
            'candidate_target_rows':len(planned),'source_of_truth':'pilot_register',
            'cross_workspace_visibility_authorized':False,'approvals_transferred':False,
            'production_authorized':False,'full_migration':False}
    return {'rows':planned,'report':report}


def fixture_values(v, dialect):
    # SQLite fixture deliberately stores exact decimal and date strings, never
    # binary floating point. PostgreSQL uses native bound types.
    return {k:str(x) if dialect=='sqlite' and isinstance(x,(Decimal,date,datetime)) else x for k,x in v.items()}


def verify(conn, plan, target_ids):
    """Independent table readback, including empty tables and unexpected rows."""
    fields=0; count=0
    for form in TABLES:
        expected={tid:r['values'] for tid,r in zip(target_ids,plan['rows'],strict=True) if r['table']==form}
        cols=tuple(CONTRACT[form]); actual=conn.execute(text(f'SELECT id,{",".join(cols)} FROM {form}')).mappings().all()
        if len(actual)!=len(expected) or {r['id'] for r in actual}!=set(expected):
            raise ValueError('Reference readback cardinality')
        for r in actual:
            if any(not equal(r[k],v) for k,v in expected[r['id']].items()):
                raise ValueError('Reference readback divergence')
            fields+=len(cols); count+=1
    return {'tables_checked':len(TABLES),'rows_checked':count,'fields_checked':fields,
            'origins_preserved_in_plan':sum(len(r['origins']) for r in plan['rows'])}


def _insert_synthetic(conn, plan):
    """Internal recipe helper; caller must use an isolated rollback transaction."""
    for form in TABLES:
        if conn.execute(text(f'SELECT count(*) FROM {form}')).scalar_one()!=0:
            raise ValueError('Reference target not empty')
    currencies=set(conn.execute(text('SELECT code FROM reference.currency')).scalars())
    sectors=set(conn.execute(text('SELECT code FROM reference.sector')).scalars())
    ids=[]
    for row in plan['rows']:
        form=row['table']; v=row['values']
        if form not in TABLES or set(v)!=set(CONTRACT[form]):
            raise ValueError('Unexpected reference contract')
        if form==FX and not {v['base_currency'],v['quote_currency']}<=currencies:
            raise ValueError('Missing target currency')
        if form==OBS and v['sector_code'] is not None and v['sector_code'] not in sectors:
            raise ValueError('Missing target sector')
        cols=tuple(CONTRACT[form]); sql=f'INSERT INTO {form} ({",".join(cols)}) VALUES ({",".join(":"+k for k in cols)}) RETURNING id'
        ids.append(conn.execute(text(sql),fixture_values(v,conn.dialect.name)).scalar_one())
    return ids


def postgres_synthetic(workspaces, url):
    """Explicit disposable PG recipe only. No commit, even after success."""
    u=make_url(url)
    if os.getenv('DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST')!='1' or u.drivername!='postgresql+psycopg' or not re.fullmatch(r'diavifin_test_[a-z0-9_]{1,40}',u.database or '') or u.host != '127.0.0.1' or u.query:
        raise ValueError('Local disposable PostgreSQL recipe required')
    plan=prepare(workspaces); engine=create_engine(u,hide_parameters=True)
    try:
        with engine.connect() as conn:
            tx=conn.begin()
            try:
                if conn.execute(text('SELECT current_database()')).scalar_one()!=u.database:
                    raise ValueError('Target database identity')
                if any(n.startswith('pilot_') for n in inspect(conn).get_table_names(schema='public')):
                    raise ValueError('Mixed pilot target')
                conn.execute(text('LOCK TABLE reference.exchange_rate,reference.economic_observation IN ACCESS EXCLUSIVE MODE'))
                ids=_insert_synthetic(conn,plan); proof=verify(conn,plan,ids)
            finally:
                tx.rollback()
        return {**proof,'rolled_back':True,'postgresql_executed':True,'production_authorized':False}
    finally:engine.dispose()


def inspect_frozen(path):
    """Only a verified private frozen pilot copy; report contains counts only."""
    from .migration_preservation import full_snapshot
    from .cloud_backup import private_dir
    from .recovery_drill import fingerprint
    p=Path(path)
    if not p.is_absolute() or p.is_symlink() or not p.is_file():
        raise ValueError('Private absolute frozen copy required')
    p=p.resolve(strict=True); private_dir(p.parent)
    if os.name=='posix' and (p.stat().st_uid!=os.geteuid() or p.stat().st_mode & 0o077):
        raise ValueError('Private source permissions required')
    if any(Path(str(p)+s).exists() for s in ('-wal','-shm','-journal')):
        raise ValueError('Frozen standalone copy required')
    before=fingerprint(p); snap=full_snapshot(p); result=prepare(snap['workspaces'])['report']
    if fingerprint(p)!=before or any(Path(str(p)+s).exists() for s in ('-wal','-shm','-journal')):
        raise ValueError('Source changed during inventory')
    return {**result,'source_unchanged':True,'verified_pilot_snapshot':True,'postgresql_executed':False}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--frozen-source',required=True,type=Path)
    args=parser.parse_args()
    try: print(json.dumps(inspect_frozen(args.frozen_source),ensure_ascii=False,indent=2))
    except (OSError,ValueError,KeyError,TypeError,ArithmeticError) as exc:
        print(json.dumps({'status':'blocked','error_type':type(exc).__name__,'production_authorized':False}))
        return 2
    return 0


if __name__=='__main__':raise SystemExit(main())
