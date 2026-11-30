"""Explicit key provisioning. Keep the 32-byte key outside database backups and Git."""
import argparse, os, secrets
from pathlib import Path
from hashlib import sha256
ROOT=Path(__file__).resolve().parent.parent

def key_path():
    return Path(os.environ.get('DIAVIFIN_ARCHIVE_KEY_FILE',str(ROOT/'data'/'archive.key')))

def load_key():
    p=key_path()
    try:
        if os.name=='posix' and p.stat().st_mode & 0o077:
            raise ValueError('Permissions de la cle trop ouvertes (0600 requis).')
        data=p.read_bytes()
    except OSError as e:
        raise ValueError('Cle du coffre absente ou inaccessible.') from e
    if len(data)!=32:raise ValueError('Cle du coffre invalide (32 octets requis).')
    return data

def init_key(path=None):
    p=Path(path or key_path());p.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
    fd=os.open(p,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    with os.fdopen(fd,'wb') as f:f.write(secrets.token_bytes(32));f.flush();os.fsync(f.fileno())
    return p

if __name__=='__main__':
    p=argparse.ArgumentParser(description='Initialiser une cle documentaire (jamais ecraser une cle existante)');p.add_argument('--path',type=Path);a=p.parse_args()
    print('Cle creee :',init_key(a.path));print('Conserver une copie protegee separee. Ne jamais partager dans Git.')
