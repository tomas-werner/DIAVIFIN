"""Read-only deployment diagnostic. Never initializes or changes the database."""
import argparse,importlib.metadata,importlib.util,json,os,shutil,sqlite3,subprocess,sys
from contextlib import closing
from pathlib import Path
# CLI only: load .env before deployment settings are instantiated; imports
# remain side-effect free for synthetic tests and the isolated TLS launcher.
if __name__ == '__main__' and os.getenv('DIAVIFIN_DEPLOYMENT_MODE','local') != 'tls-pilot':
    from backend.cloud_config import ROOT, load_project_env, ConfigError
    from backend.cloudinary_storage import MirrorError
    from backend.project_config import validate_runtime
    try:
        os.chdir(ROOT)
        load_project_env()
        validate_runtime()
    except (ConfigError, MirrorError) as exc:
        print('DIAVIFIN : '+str(exc),file=sys.stderr)
        raise SystemExit(1)
from backend.operations_status import check_node
from backend.archive_key import load_key
from backend.encrypted_backup import read_key
from backend.deployment import settings

PACKAGES=['fastapi','uvicorn','SQLAlchemy','cryptography','PyMuPDF','pytesseract','Pillow','openpyxl','python-docx','python-pptx','python-multipart','defusedxml','python-dotenv']
def check(source=None):
    deps={}
    for p in PACKAGES:
        try:deps[p]=importlib.metadata.version(p)
        except importlib.metadata.PackageNotFoundError:deps[p]=None
    try:load_key();archive=True
    except (ValueError,OSError):archive=False
    try:read_key();backup=True
    except (ValueError,OSError):backup=False
    lang=[]
    if shutil.which('tesseract'):
        try:lang=subprocess.run(['tesseract','--list-langs'],capture_output=True,text=True,timeout=5,check=True).stdout.splitlines()[1:]
        except (OSError,subprocess.SubprocessError):pass
    db={'checked':False,'integrity':None}
    if source:
        db={'checked':True,'integrity':False}
        try:
            with closing(sqlite3.connect(Path(source).resolve().as_uri()+'?mode=ro',uri=True)) as c:
                db['integrity']=(c.execute('PRAGMA quick_check').fetchone()[0]=='ok' and not c.execute('PRAGMA foreign_key_check').fetchone())
                db['pilot_schema_present']=bool(c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='pilot_workspaces'").fetchone())
        except (OSError,sqlite3.Error):pass
    postgres={'driver_available':importlib.util.find_spec('psycopg') is not None,'psql_available':bool(shutil.which('psql')),'docker_available':bool(shutil.which('docker')),'connected':False,'production_authorized':False}
    node=check_node();ready=all(deps.values()) and node['ready'] and sys.version_info>=(3,11)
    if source:ready=ready and db['integrity'] and db.get('pilot_schema_present',False)
    return {'version':'3.0 RC30.2','profile':settings.mode,'mfa_required':settings.require_mfa,'write_policy_required':settings.require_write_policy,'read_policy_required':settings.require_read_policy,'python':sys.version.split()[0],'runtime_ready':bool(ready),'packages':deps,'node':node,'ocr_languages':lang,'ocr_french_english_ready':{'fra','eng'}<=set(lang),'archive_key_available':archive,'independent_backup_key_available':backup,'sqlite':db,'postgresql_recipe':postgres,'production_authorized':False}
if __name__=='__main__':
    p=argparse.ArgumentParser(description='Diagnostic DIAVIFIN sans modification de base');p.add_argument('--source',type=Path);p.add_argument('--require-runtime',action='store_true');a=p.parse_args();r=check(a.source);print(json.dumps(r,ensure_ascii=False,indent=2));raise SystemExit(1 if a.require_runtime and not r['runtime_ready'] else 0)
