"""Create a checked SQLite backup. For PostgreSQL use infrastructure-native backups."""
import argparse,os,sqlite3
from contextlib import closing
from datetime import datetime,timezone
from pathlib import Path
from backend.collaboration import DB_PATH

def backup(source:Path,destination:Path):
    if not source.is_file():raise FileNotFoundError('Base SQLite inexistante.')
    if source.resolve()==destination.resolve():raise ValueError('Destination identique à la source.')
    destination.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    fd=os.open(destination,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600);os.close(fd)
    try:
        with closing(sqlite3.connect(source.resolve().as_uri()+'?mode=ro',uri=True)) as src,closing(sqlite3.connect(destination)) as dst:
            src.backup(dst)
            if dst.execute('PRAGMA integrity_check').fetchone()[0]!='ok':raise RuntimeError('Contrôle d’intégrité échoué.')
    except Exception:
        destination.unlink(missing_ok=True);raise
    return destination

if __name__=='__main__':
    p=argparse.ArgumentParser(description='Sauvegarde SQLite DIAVIFIN avec contrôle d’intégrité')
    p.add_argument('--source',type=Path,default=DB_PATH);p.add_argument('--destination',type=Path)
    args=p.parse_args()
    if os.environ.get('DIAVIFIN_DATABASE_URL') and args.source==DB_PATH:raise SystemExit('Source personnalisée : préciser --source pour SQLite; pour PostgreSQL utiliser pg_dump.')
    target=args.destination or DB_PATH.parent/'backups'/('DIAVIFIN_'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'.sqlite3')
    print(backup(args.source,target))
