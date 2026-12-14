"""Prepare a NEW offline synthetic pilot for private Neon commissioning.

No network, no real records, no remote transfer and no production approval.
Run in a fresh process on an encrypted, operator-owned private volume.
"""
import argparse
import base64
import calendar
import json
import os
from pathlib import Path
import secrets
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
H = {'X-DIAVIFIN-Request': 'workspace'}


def new_root(path):
    p = Path(path)
    if os.name != 'posix' or not p.is_absolute() or p != p.resolve():
        raise ValueError('Canonical absolute POSIX destination required')
    if p == ROOT or ROOT in p.parents or p.exists():
        raise ValueError('New destination outside the repository required')
    parent = p.parent
    if not parent.is_dir() or parent.stat().st_uid != os.geteuid() or parent.stat().st_mode & 0o077:
        raise ValueError('Operator-owned private parent (0700) required')
    p.mkdir(mode=0o700)
    return p


def private_json(path, value):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'w', encoding='utf-8') as out:
        json.dump(value, out, ensure_ascii=False, indent=2)
        out.write('\n'); out.flush(); os.fsync(out.fileno())


def record(ident, values, company='', year=''):
    return dict(id=ident, values=values, company=company, year=year, status='draft',
                version=1, created='2027-01-01', updated='2027-01-01')


def prepare(destination):
    if any(n == "backend" or n.startswith("backend.") for n in sys.modules):
        raise ValueError("Run in a fresh process before importing the backend")
    os.umask(0o077)
    p = new_root(destination)
    for name in ('data', 'keys', 'credentials', 'scratch', 'backups'):
        (p/name).mkdir(mode=0o700)
    db = p/'data'/'recipe.sqlite3'
    # Ignore ambient database URLs, hosted flags and cloud credentials.
    for k in list(os.environ):
        if k.startswith(('DIAVIFIN_', 'CLOUDINARY_', 'PG')) or k in ('DATABASE_URL', 'CLOUDINARY_URL'):
            del os.environ[k]
    os.environ.update(DIAVIFIN_RECIPE_NO_DOTENV='1', DIAVIFIN_SYNTHETIC_PILOT='1',
        DIAVIFIN_DEPLOYMENT_MODE='local', DIAVIFIN_DB_MODE='sqlite',
        DIAVIFIN_DATABASE_URL='sqlite:///'+str(db), DIAVIFIN_CLOUD_MIRROR='0',
        DIAVIFIN_ARCHIVE_KEY_FILE=str(p/'keys'/'archive.key'),
        DIAVIFIN_BACKUP_KEY_FILE=str(p/'keys'/'backup.key'), TMPDIR=str(p/'scratch'))
    tempfile.tempdir = str(p/'scratch')
    from fastapi.testclient import TestClient
    from backend.server import app
    from backend import collaboration as c, mfa, backup_job
    from backend.archive_key import init_key
    from backend.encrypted_backup import provision
    from backend.commissioning import inspect_sqlite
    from backend.deployment import settings
    from backend.write_access import catalog
    from backend.pilot_transfer import plan
    from sqlalchemy import select, func
    init_key(); provision()
    names = ('admin', 'analyst', 'reviewer', 'director', 'other')
    passwords = {n: secrets.token_urlsafe(32) for n in names}
    otp = {n: secrets.token_bytes(20) for n in names}
    accounts = {n: c.create_account('recipe-'+n, 'Synthetic '+n, passwords[n], n=='admin') for n in names}
    families = catalog()[0]
    budget_family = families['planning.scenario']
    company_family = families['core.company']

    def request(client, method, url, body=None):
        kwargs = {'headers': H}
        if body is not None: kwargs['json'] = body
        return client.request(method, url, **kwargs).raise_for_status().json()

    def login(client, n, use_mfa=False):
        body = {'login': 'recipe-'+n, 'password': passwords[n]}
        if use_mfa: body['otp'] = mfa.code_at(otp[n], int(time.time())//30)
        return request(client, 'POST', '/api/collab/login', body)

    def policy(client, adm, n, grants):
        url = adm+'/members/'+accounts[n]
        request(client, 'PUT', url+'/read-policy', {'mode':'full','forms':{},'approved_only':True})
        request(client, 'PUT', url+'/write-policy', {'restricted':True,'families':grants})

    with TestClient(app) as admin:
        login(admin, 'admin')
        workspaces = []
        for primary in (True, False):
            wid = request(admin, 'POST', '/api/collab/admin/workspaces',
                          {'label':'Synthetic budget recipe' if primary else 'Synthetic isolation recipe'})['id']
            workspaces.append(wid)
            adm = '/api/collab/admin/workspaces/'+wid
            url = '/api/collab/workspaces/'+wid
            users = {'analyst':'editor','reviewer':'reviewer','director':'reviewer'} if primary else {'other':'editor'}
            for n, role in users.items():
                request(admin, 'PUT', adm+'/members', {'user_id':accounts[n],'role':role})
            s = c.empty_state()
            s['rows'] = {'core.company':[record('co',dict(code='SYN-A' if primary else 'SYN-B',legal_name='Synthetic A' if primary else 'Synthetic B',currency_code='MAD',country_code='MA',accounting_standard='CGNC'))]}
            if primary:
                def rr(i,v,y=''): return record(i,v,'co',y)
                s['rows'].update({
                    'core.fiscal_year':[rr('fy',dict(label='2027',start_date='2027-01-01',end_date='2027-12-31'))],
                    'core.period':[rr(f'm{m:02}',dict(fiscal_year_id='fy',period_type='month',label=f'2027-{m:02}',start_date=f'2027-{m:02}-01',end_date=f'2027-{m:02}-{calendar.monthrange(2027,m)[1]:02}'),'fy') for m in range(1,13)],
                    'core.project':[rr('project',dict(code='P1',name='Synthetic project',start_date='2027-01-01',end_date='2027-12-31',status='planned'))],
                    'core.cost_center':[rr('center',dict(code='C01',name='Synthetic center',active=True))],
                    'accounting.account':[rr('cost',dict(code='6121000000',name='Synthetic cost',account_class='6',nature='expense',active=True)),rr('bank',dict(code='5141000000',name='Synthetic bank',account_class='5',nature='asset',active=True))],
                    'accounting.journal':[rr('bq',dict(code='BQ',name='Synthetic bank',journal_type='bank'))],
                    'planning.scenario':[rr('sc',dict(code='B2027',label='Synthetic budget',revision=1,scenario_type='base',start_date='2027-01-01',end_date='2027-12-31'),'fy')]})
            request(admin,'PUT',url,{'revision':0,'state':s})
            if primary:
                request(admin,'PUT',adm+'/workflow-policy',dict(expected_version=0,rules={'planning.scenario':dict(reviewers=[accounts['reviewer']],approvers=[accounts['director']],distinct=True)},reason='Synthetic distinct budget approval'))
                policy(admin,adm,'admin',{})
                policy(admin,adm,'analyst',{budget_family:['create','edit','submit']})
                for n in ('reviewer','director'):
                    policy(admin,adm,n,{budget_family:['review','approve']})
            else:
                policy(admin,adm,'admin',{company_family:['review','approve']})
                policy(admin,adm,'other',{company_family:['create','edit','submit']})
        request(admin,'POST','/api/collab/logout')
    for n in names:
        now = int(time.time())-30
        mfa.enroll('recipe-'+n,passwords[n],otp[n],mfa.code_at(otp[n],now//30),now)
    settings.require_mfa = settings.require_read_policy = settings.require_write_policy = True
    primary_url = '/api/collab/workspaces/'+workspaces[0]
    with TestClient(app) as analyst:
        login(analyst,'analyst',True)
        rev = request(analyst,'GET',primary_url)['revision']
        body = dict(revision=rev,scenario_id='sc',plan_type='budget',lines=[
            dict(month=f'2027-{m:02}',account_code='6121000000',project_code='P1',cost_center_code='C01',debit='100.00',credit='0',justification='Synthetic budget') for m in range(1,13)])
        preview = request(analyst,'POST',primary_url+'/budget-builder/monthly-preview',body)
        if not preview['can_create'] or preview['net_total']!='1200.00': raise ValueError('Budget preview differs')
        created = request(analyst,'POST',primary_url+'/budget-builder/monthly-create-drafts',{**body,'digest':preview['digest']})
        if created['created_count']!=12 or created['status']!='draft': raise ValueError('Budget draft differs')
        rev = request(analyst,'GET',primary_url)['revision']
        q = request(analyst,'POST',primary_url+'/budget-approval/preview',dict(revision=rev,scenario_id='sc'))
        if not q['policy_configured'] or q['line_count']!=12 or q['status']!='draft': raise ValueError('Budget policy differs')
        if analyst.get('/api/collab/workspaces/'+workspaces[1]).status_code not in (403,404): raise ValueError('Isolation failed')
        request(analyst,'POST','/api/collab/logout')
    with TestClient(app) as other:
        login(other,'other',True)
        if other.get(primary_url).status_code not in (403,404): raise ValueError('Isolation failed')
        request(other,'GET','/api/collab/workspaces/'+workspaces[1])
        request(other,'POST','/api/collab/logout')
    with c.engine().connect() as conn:
        if conn.execute(select(func.count()).select_from(c.sessions)).scalar_one()!=0: raise ValueError('Active sessions remain')
    c._engine.dispose(); c._engine=None
    db.chmod(0o600)
    inspection = inspect_sqlite(db)
    coverage = inspection['coverage']
    if (inspection['schema']['tables_checked']!=19 or coverage['active_accounts']!=5 or coverage['workspaces']!=2
            or any(coverage[k] for k in ('active_without_mfa','missing_read_policies','missing_write_policies','workspaces_without_distinct_review_candidate'))):
        raise ValueError('Commissioning coverage differs')
    transfer = plan(db)
    if transfer['tables']['pilot_sessions'] or transfer['tables']['pilot_workflow_policies']!=1: raise ValueError('Transfer inventory differs')
    backup = backup_job.create(db,p/'backups',p/'scratch')
    private_json(p/'credentials'/'passwords.json',{'recipe-'+n:passwords[n] for n in names})
    private_json(p/'credentials'/'totp.json',{'recipe-'+n:base64.b32encode(otp[n]).decode('ascii') for n in names})
    report = {'status':'synthetic_source_verified','tables':19,'coverage':coverage,'budget_draft_lines':12,
        'budget_draft_mad':'1200.00','budget_policy_configured':True,'budget_approved':False,
        'cross_workspace_access_refused':True,'transfer_rows':transfer['total_rows'],'sessions':0,
        'backup_run_id':backup['run_id'],'backup_sha256':backup['sha256'],
        'neon_written':False,'production_authorized':False}
    private_json(p/'report.json',report)
    return report


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--destination',required=True,type=Path)
    parser.add_argument('--synthetic-only',required=True,action='store_true')
    args=parser.parse_args()
    try:
        print(json.dumps(prepare(args.destination),indent=2)); return 0
    except Exception as exc:
        print(json.dumps({'status':'failed','error_type':type(exc).__name__,'production_authorized':False})); return 1


if __name__=='__main__':
    raise SystemExit(main())
