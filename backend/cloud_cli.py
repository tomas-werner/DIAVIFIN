"""Explicit .env-aware operator commands; never use old SQLite backup on Neon."""
import argparse
import os
import runpy
import sys
from .cloud_config import ROOT, load_project_env, database_url, ConfigError


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('module',choices=['collaboration','mfa','archive_key','encrypted_backup','backup','migrate_records','restore_copy'])
    args,rest=p.parse_known_args()
    os.chdir(ROOT)
    try:
        load_project_env()
        # Key initialization is independent of an incomplete Neon connection.
        key_only=args.module=='archive_key' or (args.module=='encrypted_backup' and rest[:1]==['init-key'])
        url=None if key_only else database_url()
        if url and url.startswith('postgresql') and (args.module=='backup' or (args.module=='encrypted_backup' and rest[:1]==['seal'])):
            raise ConfigError('Sauvegarde SQLite incompatible avec Neon. Utiliser pg_dump et verifier la restauration isolee.')
        # Legacy implicit backup only knows the default local database. Refuse rather than select the wrong file.
        if url and (args.module=='backup' or (args.module=='encrypted_backup' and rest[:1]==['seal'])):
            raise ConfigError('Source SQLite personnalisee : utiliser la commande explicite avec le chemin exact.')
    except ConfigError as exc:
        print(str(exc),file=sys.stderr);return 1
    sys.argv=[args.module,*rest]
    runpy.run_module('backend.'+args.module,run_name='__main__')
    return 0

if __name__=='__main__':raise SystemExit(main())
