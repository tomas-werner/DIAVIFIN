"""Rejouer les six reprises fictives et vérifier chaque restauration PostgreSQL.

À lancer depuis la racine du projet sous Linux avec PostgreSQL dans le PATH.
Chaque scénario crée son propre serveur temporaire sur la boucle locale.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile

import psycopg
from psycopg import sql

from tools.recipe_postgres_rc301 import PROFILES, USER, clean_environment, env_for

ROOT = Path(__file__).resolve().parents[1]
# Each scenario must leave these sealed tables and row counts in the dump.
CASES = {
    'reports': ('report_snapshot_migration', {'report_snapshot_identity': 2}),
    'documents': ('document_migration', {'document_metadata_identity': 1}),
    'references': ('reference_migration', {'private_exchange_rate': 1, 'private_economic_observation': 1}),
    'workflow': ('review_migration', {'workflow_identity': 3}),
    'intercompany': ('intercompany_migration', {'intercompany_identity': 2}),
    'basis': ('analysis_basis_rehearsal', {'analysis_candidate': 2}),
}


def snapshot(env, database, data, expected):
    tables, sequences = {}, {}
    with psycopg.connect(host='127.0.0.1', port=env['PGPORT'], user=USER,
                         password=env['PGPASSWORD'], dbname=database, connect_timeout=5) as conn:
        conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
        conn.execute("SET LOCAL TIME ZONE 'UTC'")
        folder, name, user = conn.execute(
            "SELECT current_setting('data_directory'),current_database(),current_user").fetchone()
        if Path(folder).resolve() != data.resolve() or name != database or user != USER:
            raise ValueError('Serveur temporaire non reconnu.')
        rows = conn.execute("""SELECT n.nspname, c.relname, c.relkind
            FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
            WHERE n.nspname NOT LIKE 'pg_%' AND n.nspname<>'information_schema'
            AND c.relkind IN ('r','S') ORDER BY 1,2""").fetchall()
        for schema, name, kind in rows:
            identifier = sql.Identifier(schema, name)
            if kind == 'S':
                query = sql.SQL('SELECT last_value,is_called FROM {}').format(identifier)
                sequences[schema, name] = conn.execute(query).fetchone()
                continue
            query = sql.SQL('SELECT to_jsonb(t)::text AS v FROM ONLY {} t ORDER BY 1').format(identifier)
            digest = hashlib.sha256()
            count = 0
            for (value,) in conn.execute(query):
                raw = value.encode()
                digest.update(len(raw).to_bytes(8, 'big'))
                digest.update(raw)
                count += 1
            tables[schema, name] = (count, digest.digest())
        for table, count in expected.items():
            if tables.get(('pilot_bridge', table), (None,))[0] != count:
                raise ValueError('Registre absent ou incomplet.')
            guards = conn.execute("""SELECT count(*) FROM pg_catalog.pg_trigger
                WHERE tgrelid=to_regclass(%s) AND tgenabled='O' AND tgtype=62
                AND NOT tgisinternal""", ('pilot_bridge.'+table,)).fetchone()[0]
            if guards != 1:
                raise ValueError('Protection du registre absente ou ambiguë.')
    return tables, sequences


def exercise(case):
    module, expected = CASES[case]
    profile = 'v4-migration'
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    password = secrets.token_hex(24)
    temp = Path(tempfile.mkdtemp(prefix='diavifin-archive-')).resolve()
    env = env_for(clean_environment(os.environ), profile, port, password, temp)
    env.update(PATH=str(Path(sys.executable).parent)+os.pathsep+env['PATH'],
               PYTHONPATH=str(ROOT), TMPDIR=str(temp), HOME=str(temp))
    db, restored = env['PGDATABASE'], 'diavifin_test_restored'
    data, archive, key = temp/'data', temp/'dump', temp/'initial-password'

    def run(*cmd):
        subprocess.run(cmd, check=True, env=env, cwd=ROOT, stdin=subprocess.DEVNULL,
                       stdout=sys.stderr if cmd[0]==sys.executable else subprocess.DEVNULL, timeout=600)

    try:
        with os.fdopen(os.open(key, os.O_CREAT|os.O_EXCL|os.O_WRONLY, 0o600), 'w') as f:
            f.write(password+'\n')
        run('initdb', '-D', data, '-U', USER, '--pwfile='+str(key), '-A', 'scram-sha-256',
            '--locale=C', '-E', 'UTF8')
        key.unlink()
        run('pg_ctl', '-D', data, '-l', temp/'server.log', '-o',
            f'-h 127.0.0.1 -p {port} -c unix_socket_directories=', '-w', 'start')
        run('createdb', db)
        for kind, path, *args in PROFILES[profile][1]:
            if (kind,path) == ('python','tests/test_migration_v4rc11.py'):
                break
            if kind == 'psql':
                run('psql', '-X', '-v', 'ON_ERROR_STOP=1', '-f', path)
            elif kind in ('bash','python'):
                run(sys.executable if kind=='python' else kind, path, *args)
            else:
                raise ValueError('Étape de préparation inconnue.')
        else:
            raise ValueError('Profil de migration incompatible.')
        run(sys.executable, f'tests/test_{module}_v4rc22.py', '--persist-'+case)
        original = snapshot(env, db, data, expected)
        run('pg_dump', '-Fc', '-f', archive, db)
        run('createdb', restored)
        run('pg_restore', '--exit-on-error', '--single-transaction', '-d', restored, archive)
        if original != snapshot(env, restored, data, expected):
            raise ValueError('Données ou séquences divergentes après restauration.')
        tables, sequences = original
        return dict(case=case, tables=len(tables), rows=sum(n for n, _ in tables.values()),
                    sequences=len(sequences), restored=True, production_authorized=False)
    finally:
        if (data/'postmaster.pid').exists():
            run('pg_ctl', '-D', data, '-m', 'fast', '-w', 'stop')
        if (data/'postmaster.pid').exists():
            raise RuntimeError('Arrêt du serveur temporaire non confirmé.')
        shutil.rmtree(temp)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--case', choices=CASES)
    args = parser.parse_args()
    if not __debug__ or not sys.platform.startswith('linux') or os.geteuid()==0:
        parser.error('Utiliser Linux, Python sans optimisation et un compte non root.')
    for program in ('initdb','pg_ctl','createdb','psql','pg_dump','pg_restore','bash'):
        if not shutil.which(program):
            parser.error('Programme manquant dans le PATH pour la recette locale ('+program+').')
    for key in list(os.environ):
        if key.upper().startswith('PG'):
            del os.environ[key]
    for case in ([args.case] if args.case else CASES):
        print(json.dumps(exercise(case)), flush=True)


if __name__ == '__main__':
    main()
