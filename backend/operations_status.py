"""Operational status restricted to administrators; no financial content or secrets."""
from datetime import datetime,timezone
import shutil,subprocess,sys,time
from fastapi import APIRouter,Depends
from sqlalchemy import select,func,text
from backend import collaboration as c
from backend.deployment import settings
from backend.archive_key import load_key

router=APIRouter(prefix='/api/ops')
START=time.monotonic()

def check_node():
    try:
        p=subprocess.run(['node','--version'],capture_output=True,text=True,timeout=3,check=True)
        v=p.stdout.strip();return {'ready':v.startswith('v22.'),'version':v[:40]}
    except (OSError,subprocess.SubprocessError):return {'ready':False,'version':None}

@router.get('/status')
def status(user=Depends(c.require_admin)):
    db=c.engine();counts={};ready=False
    try:
        with db.connect() as conn:
            conn.execute(text('SELECT 1')).scalar_one()
            for k,t in [('accounts',c.users),('workspaces',c.spaces),('records',c.record_index),('revisions',c.versions),('mfa_credentials',c.mfa_credentials),('write_policies',c.write_policies),('read_policies',c.read_policies),('team_tasks',c.team_tasks),('team_events',c.team_events)]:
                counts[k]=conn.execute(select(func.count()).select_from(t)).scalar_one()
            ready=True
    except Exception:counts={}
    try:load_key();vault=True
    except ValueError:vault=False
    node=check_node()
    return {'version':'1.0 RC8','utc':datetime.now(timezone.utc).isoformat(),'profile':settings.mode,'production_authorized':False,'mfa_required':settings.require_mfa,'write_policy_required':settings.require_write_policy,'read_policy_required':settings.require_read_policy,'uptime_seconds':round(time.monotonic()-START),'database':{'engine':db.dialect.name,'reachable':ready,'storage':'pilot-register'},'counts':counts,'financial_node':node,'vault_key_available':vault,'ocr_available':bool(shutil.which('tesseract')),'python':sys.version.split()[0], 'pending':['PostgreSQL and normalized API recipe','SSO, broader filtered editing and independent security audit','Business acceptance','Backup schedule and isolated recovery exercise','Production authorization']}
