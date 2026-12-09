"""RC06.4 physical recipe coordinator: no input DSN or production writes.
Each profile gets its own disposable Docker cluster using the historical runner.
Plan is default. Actual execution requires local Docker, psql and Psycopg.
"""
import argparse
import csv
import io
import json
import os
from pathlib import Path
import subprocess
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from unittest.mock import patch
from tools import recipe_postgres_rc301 as runner
from tools.v5_rc02_audit import inventory,sql_header
from tools.v5_preflight import structural_sql

ROOT=Path(__file__).resolve().parents[1]
PROFILES=('rc064-structure','rc064-transaction','v4-migration','cloud-journal')
STRUCTURE_PATH='docs/v5_rc06_1/00_DIAGNOSTIC_STRUCTURE.sql'


def additional_profiles():
    # Follow the original Cloud4 ordering, including late Alpha additions, but
    # omit all business fixture tests for the structure-only recipe.
    installs=tuple(cmd for cmd in runner.PROFILES['cloud-journal'][1] if cmd[0]=='psql' and '/neutral/v5_' in cmd[1])
    return {
        'rc064-structure':(False,(('bash','database/recipe_normalized.sh'),*runner.NORMALIZED_UPGRADES,('psql','database/migrations/025_cloud4_transaction_recipe.sql'),('psql','database/migrations/026_cloud7_relation_indexes.sql'),*installs,('python','tools/v5_rc064_recipe.py','--structure-check'))),
        'rc064-transaction':(False,(('bash','database/recipe_normalized.sh'),*runner.NORMALIZED_UPGRADES,('python','tests/test_readback_rc064.py','--postgres'))),
    }


def validate_structure(csv_text, reference):
    """Fail closed on missing, duplicated, malformed or nonmatching evidence.
    REVIEW differences need a DBA review, never treated as a physical pass.
    """
    parsed=csv.DictReader(io.StringIO(csv_text))
    header=['severity','check_name','object_name','expected','actual']
    if parsed.fieldnames!=header:raise ValueError('Unexpected structural report header')
    rows=list(parsed)
    if not rows or any(set(r)!=set(header) or any(v is None for v in r.values()) or r['severity'] not in ('INFO','BLOCK','REVIEW') for r in rows):raise ValueError('Malformed structural report')
    counts={}
    for name in ('tables','columns','foreign_keys','unique_key_shapes','views'):
        a=[r for r in rows if (r['check_name'],r['object_name'])==('count',name)]
        if len(a)!=1 or a[0]['severity']!='INFO' or a[0]['expected']!=str(reference[name]) or a[0]['actual']!=str(reference[name]):raise ValueError('Structure inventory mismatch: '+name)
        counts[name]=int(a[0]['actual'])
    for name in ('blocking_differences','review_differences','production_authorized'):
        a=[r for r in rows if (r['check_name'],r['object_name'])==('summary',name)]
        if len(a)!=1 or a[0]['severity']!='INFO' or a[0]['actual']!=('false' if name=='production_authorized' else '0'):raise ValueError('Structural summary not cleared: '+name)
    if any(r['severity']!='INFO' for r in rows):raise ValueError('Structural differences require review')
    for name in ('database','server_version'):
        a=[r for r in rows if (r['check_name'],r['object_name'])==('environment',name)]
        if len(a)!=1 or a[0]['severity']!='INFO' or (name=='database' and a[0]['actual']!='diavifin_test_normalized_cloud4') or (name=='server_version' and not a[0]['actual'].startswith('16.')):raise ValueError('Wrong physical recipe environment')
    return {'counts':counts,'blocking_differences':0,'review_differences':0,'physical_postgresql_verified':True,'production_authorized':False}


def structure_check():
    e=os.environ
    if e.get('DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST')!='1' or e.get('PGHOST')!='127.0.0.1' or e.get('PGDATABASE')!='diavifin_test_normalized_cloud4' or e.get('PGUSER')!='diavifin_test' or not e.get('PGPASSWORD') or not 1024<=int(e.get('PGPORT','0'))<=65535:
        raise ValueError('Isolated structure recipe target required')
    inv=inventory(); path=ROOT/STRUCTURE_PATH
    if path.read_text(encoding='utf8')!=sql_header(structural_sql(inv)):raise ValueError('Structural SQL differs from inventory')
    env=runner.clean_environment(e)
    env.update({k:e[k] for k in ('PGHOST','PGDATABASE','PGUSER','PGPASSWORD','PGPORT')},PGCONNECT_TIMEOUT='5')
    proc=subprocess.run(['psql','-X','-q','--csv','-v','ON_ERROR_STOP=1','-f',str(path)],env=env,capture_output=True,text=True,timeout=120)
    if proc.returncode:raise ValueError('Read-only structural SQL did not complete')
    proof=validate_structure(proc.stdout,inv['reference'])
    print('RC064_STRUCTURE='+json.dumps(proof,sort_keys=True))


def coordinate(execute=False,timeout=600):
    result={'version':'diavifin.v5.rc064.physical-recipe.v1','scope':'synthetic_disposable_postgresql_only','profiles':{},'production_authorized':False,'cutover_authorized':False,'real_data_migrated':False,'neon_connected':False}
    with patch.dict(runner.PROFILES,additional_profiles()):
        for profile in PROFILES:
            report=runner.run([profile],execute,timeout)
            complete=report.get('status')=='passed' and report.get('postgresql_connected') is True and report.get('cleanup_passed') is True and report.get('profiles_passed')==[profile] and runner.steps_complete(report,[profile])
            result['profiles'][profile]={'physical_pass':complete,'expected_steps':runner.expected_steps([profile]),'report':report}
    passed=sum(x['physical_pass'] for x in result['profiles'].values())
    result['physical_profiles_passed']=passed
    result['status']='plan_only' if not execute else 'synthetic_recipes_passed' if passed==len(PROFILES) else 'blocked_or_incomplete'
    return result


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--execute',action='store_true');p.add_argument('--report',type=Path);p.add_argument('--timeout',type=int,default=600);p.add_argument('--structure-check',action='store_true');a=p.parse_args()
    if not __debug__:p.error('Assertions must remain enabled')
    if not 60<=a.timeout<=1800:p.error('Timeout 60..1800 seconds')
    if a.structure_check:
        if a.execute or a.report:p.error('Internal structure step only')
        try:structure_check();return 0
        except (ValueError,OSError,subprocess.TimeoutExpired):print('FAIL RC06.4 physical structural gate');return 1
    if a.report and a.report.exists():p.error('New report file required')
    r=coordinate(a.execute,a.timeout);s=json.dumps(r,indent=2,ensure_ascii=False)+'\n'
    if a.report:
        with a.report.open('x',encoding='utf8') as f:f.write(s)
    print(s,end='');return 0 if r['status'] in ('plan_only','synthetic_recipes_passed') else 1

if __name__=='__main__':raise SystemExit(main())
