"""RC4: encrypted full SQLite snapshots, including metadata and vault blobs.
An independent key is required. Plaintext staging exists in an OS-protected
local temporary directory; use an encrypted volume for that directory.
Never restores over an existing file. PostgreSQL uses native backup procedures.
"""
import argparse, hmac, json, os, secrets, tempfile
from pathlib import Path
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.exceptions import InvalidTag
from backend.archive_key import init_key, key_path
from backend.backup import backup
from backend.restore_copy import restore_copy,verify
from backend.collaboration import ROOT,DB_PATH
import sqlite3
from contextlib import closing

MAGIC=b'DIAVIFIN-BACKUP-RC4\x00'
CHUNK=1024*1024

def backup_key_path():
    return Path(os.getenv('DIAVIFIN_BACKUP_KEY_FILE',str(ROOT/'data'/'backup.key')))

def read_key(path=None):
    p=Path(path or backup_key_path())
    if p.resolve()==key_path().resolve():raise ValueError('Utiliser une clé distincte du coffre.')
    if os.name=='posix' and p.stat().st_mode&0o077:raise ValueError('Permissions de la clé : 0600 requis.')
    key=p.read_bytes()
    if len(key)!=32:raise ValueError('Clé de sauvegarde invalide (32 octets).')
    archive=key_path()
    if archive.is_file() and hmac.compare_digest(key,archive.read_bytes()):raise ValueError('Clés de coffre et de sauvegarde identiques.')
    return key

def provision(path=None):
    p=Path(path or backup_key_path())
    if p.resolve()==key_path().resolve():raise ValueError('Utiliser une clé distincte du coffre.')
    return init_key(p)

def seal(source:Path,destination:Path,key_file=None,*,scratch=None):
    source=Path(source);destination=Path(destination)
    if source.resolve()==destination.resolve():raise ValueError('Destination identique.')
    key=read_key(key_file)
    if destination.exists():raise FileExistsError(destination)
    with tempfile.TemporaryDirectory(prefix='diavifin-seal-',dir=scratch) as td:
        plain=Path(td)/'snapshot.sqlite3';backup(source,plain)
        with closing(sqlite3.connect(plain)) as c:report=verify(c)
        nonce=secrets.token_bytes(12);header=MAGIC+nonce
        encrypt=Cipher(algorithms.AES(key),modes.GCM(nonce)).encryptor();encrypt.authenticate_additional_data(header)
        destination.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
        fd=os.open(destination,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        try:
            with os.fdopen(fd,'wb') as out,plain.open('rb') as src:
                out.write(header)
                for block in iter(lambda:src.read(CHUNK),b''):out.write(encrypt.update(block))
                out.write(encrypt.finalize());out.write(encrypt.tag);out.flush();os.fsync(out.fileno())
        except BaseException:
            destination.unlink(missing_ok=True);raise
    return {'status':'encrypted_backup','bytes':destination.stat().st_size,**report}

def open_backup(source:Path,destination:Path,key_file=None,*,scratch=None):
    source=Path(source);destination=Path(destination)
    if destination.exists():raise FileExistsError(destination)
    key=read_key(key_file)
    with tempfile.TemporaryDirectory(prefix='diavifin-unseal-',dir=scratch) as td:
        plain=Path(td)/'snapshot.sqlite3'
        with source.open('rb') as src:
            header=src.read(len(MAGIC)+12)
            if len(header)!=len(MAGIC)+12 or not header.startswith(MAGIC):raise ValueError('Format de sauvegarde inconnu.')
            end=src.seek(0,os.SEEK_END);remaining=end-len(header)-16
            if remaining<=0:raise ValueError('Sauvegarde tronquée.')
            src.seek(-16,os.SEEK_END);tag=src.read(16);src.seek(len(header))
            decrypt=Cipher(algorithms.AES(key),modes.GCM(header[-12:],tag)).decryptor();decrypt.authenticate_additional_data(header)
            fd=os.open(plain,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
            try:
                with os.fdopen(fd,'wb') as out:
                    while remaining:
                        block=src.read(min(CHUNK,remaining))
                        if not block:raise ValueError('Sauvegarde tronquée.')
                        remaining-=len(block);out.write(decrypt.update(block))
                    out.write(decrypt.finalize())
            except InvalidTag as e:raise ValueError('Clé incorrecte ou sauvegarde altérée.') from e
        return restore_copy(plain,destination)

def main():
    p=argparse.ArgumentParser(description='Sauvegarde SQLite chiffrée, restauration isolée');s=p.add_subparsers(dest='cmd',required=True)
    k=s.add_parser('init-key');k.add_argument('--key',type=Path)
    for cmd in ('seal','restore'):
        a=s.add_parser(cmd);a.add_argument('--source',required=True,type=Path);a.add_argument('--destination',required=True,type=Path);a.add_argument('--key',type=Path)
    args=p.parse_args()
    if args.cmd=='init-key':print('Clé de sauvegarde créée :',provision(args.key));return
    print(json.dumps((seal if args.cmd=='seal' else open_backup)(args.source,args.destination,args.key),ensure_ascii=False,indent=2))
if __name__=='__main__':main()
