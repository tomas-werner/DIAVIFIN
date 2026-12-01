"""Operational status restricted to administrators; no financial content or secrets."""
from datetime import datetime,timezone
from pathlib import Path
import shutil,subprocess,sys,time
from fastapi import APIRouter,Depends
from sqlalchemy import select,func,text
from backend import collaboration as c
from backend.deployment import settings
from backend.archive_key import load_key
from backend.release import RELEASE

router=APIRouter(prefix='/api/ops')
START=time.monotonic()

def check_node():
    root=Path(__file__).resolve().parent.parent
    required=('backend/financial_runner.cjs','frontend/financial_engine.js','frontend/reporting_engine.js','frontend/formula_engine.js')
    missing=[name for name in required if not (root/name).is_file()]
    try:
        p=subprocess.run(['node','--version'],capture_output=True,text=True,timeout=3,check=True)
        v=p.stdout.strip();return {'ready':v.startswith('v22.') and not missing,'version':v[:40],'missing_assets':missing}
    except (OSError,subprocess.SubprocessError):return {'ready':False,'version':None,'missing_assets':missing}

@router.get('/status')
def status(user=Depends(c.require_admin)):
    db=c.engine();counts={};ready=False;coverage=None
    try:
        with db.connect() as conn:
            conn.execute(text('SELECT 1')).scalar_one()
            for k,t in [('accounts',c.users),('workspaces',c.spaces),('records',c.record_index),('revisions',c.versions),('mfa_credentials',c.mfa_credentials),('write_policies',c.write_policies),('read_policies',c.read_policies),('team_tasks',c.team_tasks),('team_events',c.team_events)]:
                counts[k]=conn.execute(select(func.count()).select_from(t)).scalar_one()
            from backend.commissioning import coverage as policy_coverage
            coverage=policy_coverage(conn)
            ready=True
    except Exception:counts={}
    try:load_key();vault=True
    except ValueError:vault=False
    node=check_node()
    from tools.recipe_postgres_rc301 import PROFILES
    return {'version':'3.0 RC32.1E','release':RELEASE,'utc':datetime.now(timezone.utc).isoformat(),'profile':settings.mode,'production_authorized':False,'mfa_required':settings.require_mfa,'write_policy_required':settings.require_write_policy,'read_policy_required':settings.require_read_policy,'uptime_seconds':round(time.monotonic()-START),'database':{'engine':db.dialect.name,'reachable':ready,'storage':'pilot-register','transaction_guard':'snapshot-index-latest-event','normalized_cutover':False},'acceptance_recipe':{'runner':'tools.reception_v3','isolated_copy':True,'automatic_execution':False,'production_authorized':False},'postgres_recipe':{'runner':'tools/recipe_postgres_rc301.py','profiles':len(PROFILES),'automatic_execution':False,'production_authorized':False},'backup_recipe':{'runner':'backend.backup_job','scope':'linux_sqlite_recipe','automatic_execution':False,'live_status_available':False},'counts':counts,'policy_coverage':coverage,'financial_node':node,'vault_key_available':vault,'ocr_available':bool(shutil.which('tesseract')),'python':sys.version.split()[0], 'pending':['PostgreSQL and normalized API recipe','SSO, broader filtered editing and independent security audit','Business acceptance','Backup schedule and isolated recovery exercise','Production authorization']}
