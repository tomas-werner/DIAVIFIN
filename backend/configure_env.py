"""Provision a local .env from a public template, without overwriting secrets."""
import argparse
import os
from pathlib import Path
from .cloud_config import ROOT

TEMPLATES = {'local': '.env.example', 'neon': '.env.neon.example'}


def provision(profile='local', root=ROOT):
    root = Path(root)
    data = (root / TEMPLATES[profile]).read_bytes()
    target = root / '.env'
    try:
        fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        if target.is_symlink() or not target.is_file():
            raise ValueError('Le chemin .env existant doit etre un fichier ordinaire.') from None
        return False
    with os.fdopen(fd, 'wb') as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    return True


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--profile', choices=tuple(TEMPLATES), default='local')
    args = p.parse_args()
    try:
        created = provision(args.profile)
    except (OSError, ValueError):
        print('Impossible de preparer .env. Verifier le fichier et les permissions.')
        return 1
    print('.env cree (configuration sans secret).' if created else '.env existant conserve sans modification.')
    if created and args.profile == 'neon':
        print('Completer la chaine Neon de recette et autoriser uniquement une base synthetique dediee.')
    return 0

if __name__ == '__main__':
    raise SystemExit(main())
