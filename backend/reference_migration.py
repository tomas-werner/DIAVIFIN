"""RC22: private, all-workspace reference inventory and disposable SQL rehearsal.

Global reference tables have no tenant key. Never publish real workspace data to
these tables: the source of truth, ACLs and histories stay in the pilot. Only
synthetic fixtures may be used. Global SQL trials roll back. The separate
private recipe can commit into company-bound bridge tables only.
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


# The existing global tables are intentionally never populated by this path.
# Keep one typed record per source, including distinct identical observations.
PRIVATE_TABLES = {FX: 'pilot_bridge.private_exchange_rate',
                  OBS: 'pilot_bridge.private_economic_observation'}
PRIVATE_GUARD = 'pilot_bridge.reject_private_reference_mutation'
_PRIVATE_FIELDS = {
    FX: """base_currency char(3) NOT NULL REFERENCES reference.currency(code),
           quote_currency char(3) NOT NULL REFERENCES reference.currency(code),
           rate_date date NOT NULL, rate core.fx_rate NOT NULL, source_reference text NOT NULL,
           CHECK(base_currency <> quote_currency)""",
    OBS: """indicator_code text NOT NULL, indicator_label text NOT NULL, country_code char(2),
            sector_code text REFERENCES reference.sector(code), observed_on date NOT NULL,
            value core.money_amount NOT NULL, unit text NOT NULL, source_reference text NOT NULL,
            population_description text, sample_size integer CHECK(sample_size >= 0),
            statistic text, published_on date, retrieved_at timestamptz NOT NULL"""
}


def _private_rows(workspaces, workspace, company):
    """Check all collisions, but retain only the selected dossier's own origins."""
    plan = prepare(workspaces)
    item = workspaces[workspace]
    rows = {form: {} for form in TABLES}
    for group in plan['rows']:
        form = group['table']
        for origin in group['origins']:
            if origin['workspace_id'] != workspace:
                continue
            token = b.state_digest([workspace, form, origin['source_id']])
            rows[form][token] = dict(workspace_id=workspace, company_id=company,
                source_token=token, source_revision=origin['source_revision'],
                state_sha256=origin['source_state_sha256'], source_sha256=origin['row_sha256'],
                **group['values'])
    for form in TABLES:
        active = sum(not r.get('deleted') for r in item['state']['rows'].get(form, []))
        if active != len(rows[form]):
            raise ValueError('Invalid, scoped or conflicting private reference')
    if not any(rows.values()):
        raise ValueError('No active references in the selected workspace')
    return rows


def _write_private(conn, rows):
    conn.execute(text('CREATE FUNCTION ' + PRIVATE_GUARD + '() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog AS '
                      "'BEGIN RAISE EXCEPTION ''Private reference sealed'' USING ERRCODE=''55000''; END;'"))
    conn.execute(text('REVOKE ALL ON FUNCTION ' + PRIVATE_GUARD + '() FROM PUBLIC'))
    for form, table in PRIVATE_TABLES.items():
        conn.execute(text(f"""CREATE TABLE {table} (
            workspace_id text NOT NULL, company_id bigint NOT NULL, source_revision bigint NOT NULL,
            source_token text NOT NULL CHECK(length(source_token)=64),
            state_sha256 text NOT NULL CHECK(length(state_sha256)=64),
            source_sha256 text NOT NULL CHECK(length(source_sha256)=64),
            PRIMARY KEY(workspace_id, source_token),
            FOREIGN KEY(workspace_id,company_id) REFERENCES pilot_bridge.projection_manifest(workspace_id,company_id),
            {_PRIVATE_FIELDS[form]})"""))
        conn.execute(text('REVOKE ALL ON ' + table + ' FROM PUBLIC'))
        if rows[form]:
            records = list(rows[form].values())
            cols = tuple(records[0])
            conn.execute(text('INSERT INTO ' + table + ' (' + ','.join(cols) +
                              ') VALUES (' + ','.join(':'+k for k in cols) + ')'), records)
        conn.execute(text('CREATE TRIGGER private_reference_immutable BEFORE INSERT OR UPDATE OR DELETE OR TRUNCATE '
                          'ON ' + table + ' FOR EACH STATEMENT EXECUTE FUNCTION ' + PRIVATE_GUARD + '()'))
    conn.execute(text('SET CONSTRAINTS ALL IMMEDIATE'))


def _verify_private(conn, rows):
    for form, table in PRIVATE_TABLES.items():
        sealed = conn.execute(text(
            "SELECT count(*) FROM pg_catalog.pg_trigger WHERE tgrelid=to_regclass(:t) "
            "AND tgname='private_reference_immutable' AND tgfoid=to_regprocedure(:f) "
            "AND tgenabled='O' AND tgtype=62 AND NOT tgisinternal"),
            {'t': table, 'f': PRIVATE_GUARD+'()'}).scalar_one()
        if sealed != 1:
            raise ValueError('Missing private reference protection')
        # A custom default grant to another role must fail even after REVOKE PUBLIC.
        exposed = conn.execute(text(
            "SELECT EXISTS (SELECT 1 FROM pg_catalog.pg_class c CROSS JOIN LATERAL "
            "pg_catalog.aclexplode(coalesce(c.relacl,pg_catalog.acldefault('r',c.relowner))) a "
            "WHERE c.oid=to_regclass(:t) AND a.grantee<>c.relowner "
            "UNION ALL SELECT 1 FROM pg_catalog.pg_class c JOIN pg_catalog.pg_attribute col "
            "ON col.attrelid=c.oid CROSS JOIN LATERAL pg_catalog.aclexplode(col.attacl) a "
            "WHERE c.oid=to_regclass(:t) AND NOT col.attisdropped AND a.grantee<>c.relowner)"), {'t':table}).scalar_one()
        if exposed:
            raise ValueError('Unexpected grant on private reference table')
        pending = rows[form].copy()
        for actual in conn.execute(text('SELECT * FROM ' + table)).mappings():
            expected = pending.pop(actual['source_token'], None)
            if (not expected or set(actual) != set(expected)
                    or any(not equal(actual[k], v) for k, v in expected.items())):
                raise ValueError('Private reference mismatch')
        if pending:
            raise ValueError('Missing private reference')
    return dict(exchange_rates_verified=len(rows[FX]), observations_verified=len(rows[OBS]),
                fields_verified=sum(len(rows[f])*len(CONTRACT[f]) for f in TABLES),
                mapping_sha256=b.state_digest({f: {k:v['source_sha256'] for k,v in rows[f].items()} for f in TABLES}),
                approvals_transferred=False, cross_workspace_visibility_authorized=False,
                production_authorized=False)


def _project_private(conn, snap, workspace, write):
    from . import unified_read
    item = snap['workspaces'][workspace]
    unified_read.read_verified(conn, item['state'], workspace, item['revision'])
    company = conn.execute(text('SELECT company_id FROM pilot_bridge.projection_manifest '
                                'WHERE workspace_id=:w'), {'w': workspace}).scalar_one()
    rows = _private_rows(snap['workspaces'], workspace, company)
    if write:
        _write_private(conn, rows)
    return _verify_private(conn, rows)


def verify_from_archive(engine, archive, scratch, source, workspace, expected_revision):
    from . import archive_projection
    return archive_projection.verify(engine, 'references', _project_private, archive, scratch,
                                     source, workspace, expected_revision)


def publish_from_archive(engine, archive, scratch, source, workspace, expected_revision, *,
                         confirm_disposable=False):
    """Seal one company's private references after its unified synthetic projection."""
    from . import archive_projection
    return archive_projection.publish(engine, 'references', _project_private, archive, scratch,
                                      source, workspace, expected_revision,
                                      confirm_disposable=confirm_disposable)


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
