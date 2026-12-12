"""RC31.6: independent, read-only comparison of a verified pilot source and
an isolated post-transfer candidate. No cutover, no production approval.
Run with source and target services stopped; only sessions are excluded from
source (the candidate MUST contain zero). Do not use on a live database.
"""
import argparse
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from sqlalchemy import create_engine, inspect, text
from .pilot_transfer import EXPECTED, exact_schema, fingerprint, recipe_url, verified_source, meta
from .pg_recipe_url import supported_recipe_version


def compare(src, dst):
    """Both connections must already represent stable read transactions."""
    exact_schema(src)
    exact_schema(dst)
    rows = []
    for table in meta.sorted_tables:
        left = fingerprint(src, table)
        right = fingerprint(dst, table)
        rows.append({'table': table.name, 'source_rows': left[0],
                     'target_rows': right[0], 'content_match': left == right})
    sessions_empty = next(r for r in rows if r['table'] == 'pilot_sessions')['target_rows'] == 0
    matched = sum(r['content_match'] for r in rows)
    ready = matched == EXPECTED and sessions_empty
    return {'status': 'matched' if ready else 'divergent', 'tables_checked': len(rows),
            'tables_matched': matched, 'sessions_empty': sessions_empty,
            'source_rows': sum(r['source_rows'] for r in rows),
            'target_rows': sum(r['target_rows'] for r in rows), 'tables': rows,
            'content_parity': ready, 'production_authorized': False,
            'normalized_migration_validated': False, 'cutover_executed': False}


def reconcile(source, target, expected_database=None):
    """Internal core; SQLite is an algorithm test only. CLI accepts PG only."""
    with verified_source(source) as (src, integrity):
        with target.connect() as dst:
            if dst.dialect.name == 'postgresql':
                dst.execute(text('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY'))
                dst.execute(text('SET LOCAL search_path TO public, pg_catalog'))
                dst.execute(text("SET LOCAL statement_timeout = '120s'"))
                dst.execute(text("SET LOCAL lock_timeout = '5s'"))
                # Refuse silently RLS-filtered SELECTs instead of treating a
                # partial view of the target as evidence of full parity.
                dst.execute(text('SET LOCAL row_security = off'))
                info = dst.execute(text("SELECT current_database(), current_setting('server_version_num')::int, current_setting('server_encoding'), current_user=session_user, current_setting('transaction_read_only'), current_schema()")).one()
                if (not expected_database or not re.fullmatch(r'diavifin_test_[a-z0-9_]{1,40}', expected_database) or
                    info[0] != expected_database or not supported_recipe_version(info[1]) or
                    tuple(info[2:]) != ('UTF8', True, 'on', 'public')):
                    raise ValueError('Identite de recette incompatible')
                if any(not x.startswith('pg_') for x in set(inspect(dst).get_schema_names())-{'public','information_schema'}):
                    raise ValueError('Cible pilote distincte requise')
            elif dst.dialect.name == 'sqlite':
                # Preserve the connection's previous setting when it is returned
                # to a test pool. The report itself performs no writes.
                previous = dst.exec_driver_sql('PRAGMA query_only').scalar_one()
                try:
                    dst.exec_driver_sql('PRAGMA query_only=ON')
                    dst.exec_driver_sql('BEGIN')
                    if dst.exec_driver_sql('PRAGMA integrity_check').scalars().all() != ['ok'] or dst.exec_driver_sql('PRAGMA foreign_key_check').fetchone():
                        raise ValueError('Cible SQLite incoherente')
                    result = compare(src, dst)
                finally:
                    dst.rollback()
                    dst.exec_driver_sql('PRAGMA query_only='+('ON' if previous else 'OFF'))
                    dst.rollback()
            else:
                raise ValueError('Dialecte non pris en charge')
            if dst.dialect.name == 'postgresql':
                result = compare(src, dst)
            result.update(scope='synthetic_post_transfer_parity', target_dialect=dst.dialect.name,
                          source_sessions_revoked_in_copy=integrity['revoked_sessions'],
                          source_integrity_verified=True,
                          checked_utc=datetime.now(timezone.utc).isoformat())
            return result


def check(source, url):
    if os.getenv('DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST') != '1':
        raise ValueError('Accord explicite de recette synthetique requis')
    u = recipe_url(url)
    target = create_engine(u, hide_parameters=True, connect_args={'connect_timeout':5})
    try:
        return reconcile(source, target, u.database)
    finally:
        target.dispose()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--source', required=True, type=Path)
    p.add_argument('--report', type=Path, help='Nouveau fichier JSON uniquement')
    args = p.parse_args()
    if args.report and args.report.exists():
        p.error('Le rapport existe deja')
    try:
        result = check(args.source, os.getenv('DIAVIFIN_MIGRATION_TARGET_URL',''))
    except Exception as exc:
        # Never output database URLs, paths, source contents or SQL exception text.
        result = {'status':'refused_or_failed','error_type':type(exc).__name__,
                  'production_authorized':False,'cutover_executed':False}
    data = json.dumps(result, indent=2, ensure_ascii=False)
    if args.report:
        with args.report.open('x',encoding='utf-8') as f:
            f.write(data+'\n')
    print(data)
    return 0 if result['status']=='matched' else 1

if __name__ == '__main__':
    raise SystemExit(main())
