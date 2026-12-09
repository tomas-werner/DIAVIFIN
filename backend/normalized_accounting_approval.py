"""V5 Alpha: reviewer-only reference approval and new calendar, synthetic Cloud4.
No CGNC certification, posting, closure, HTTP route or production migration.
"""
import argparse
import calendar
from datetime import date, timedelta
import json
from pathlib import Path
from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool
from . import cloud_journal, normalized_accounting_setup as setup
from .cloud_config import ROOT, load_project_env
from .normalized_references import integer, name_ok, MAX_BYTES

ROLE = 'diavifin_v5_acctreview_operator'
A,J,Y,P = setup.ACCOUNT,setup.JOURNAL,setup.YEAR,setup.PERIOD


def monthly_plan(start, end):
    start,end=setup.iso_date(start),setup.iso_date(end)
    if not date(1900,1,1)<=start<=end<=date(2199,12,31) or (end-start).days>365:
        raise ValueError('Invalid synthetic fiscal interval')
    rows=[]
    d=start
    while d<=end:
        last=min(end,date(d.year,d.month,calendar.monthrange(d.year,d.month)[1]))
        rows.append(dict(label=f'{d.year:04d}-{d.month:02d}',start_date=d.isoformat(),end_date=last.isoformat(),period_type='month',closed=False))
        d=last+timedelta(days=1)
    return rows


def parse(action, raw):
    if not isinstance(raw,str) or len(raw.encode('utf-8'))>MAX_BYTES:
        raise ValueError('Invalid input size')
    obj=json.loads(raw,object_pairs_hook=cloud_journal.unique_object,parse_constant=cloud_journal.bad_constant)
    extras={'inspect':{'form_code','id'},'approve':{'form_code','id','expected_version'},'calendar':{'label','start_date','end_date'}}
    if action not in extras or not isinstance(obj,dict) or set(obj)!={'company_id'}|extras[action] or not integer(obj['company_id']):
        raise ValueError('Invalid reviewer contract')
    if action=='calendar':
        if not name_ok(obj['label']):raise ValueError('Invalid label')
        monthly_plan(obj['start_date'],obj['end_date'])
    else:
        if not setup.member(obj['form_code'],{A,J}) or not integer(obj['id']):raise ValueError('Invalid reference')
        if action=='approve' and not integer(obj['expected_version'],1,2147483646):raise ValueError('Invalid version')
    return obj


def check_result(action,args,result,actor=None,before=None):
    if action=='calendar':
        if not isinstance(result,dict) or set(result)!={'year','periods'} or not isinstance(result['periods'],list):raise ValueError('Invalid calendar response')
        y=setup.check_row(result['year'],Y)
        if any(y[k]!=args[k] for k in ('label','start_date','end_date')) or y['closed']:raise ValueError('Unexpected year')
        expected=monthly_plan(args['start_date'],args['end_date'])
        if len(result['periods'])!=len(expected):raise ValueError('Incomplete period list')
        seen=set()
        for p,e in zip(result['periods'],expected):
            setup.check_row(p,P)
            if p['id'] in seen or p['fiscal_year_id']!=y['id'] or any(p[k]!=v for k,v in e.items()):raise ValueError('Unexpected period')
            seen.add(p['id'])
    else:
        form=args['form_code']
        if not isinstance(result,dict) or set(result)!=setup.ROW_FIELDS[form]|{'created_by'} or not integer(result['created_by']):raise ValueError('Invalid approval row')
        row={k:v for k,v in result.items() if k!='created_by'}
        setup.check_row(row,form)
        if row['id']!=args['id']:raise ValueError('Unexpected record')
        if action=='approve':
            if before is None or before['validation_status']!='draft' or before['row_version']!=args['expected_version'] or (actor is not None and before['created_by']==actor):raise ValueError('Stale or self approval')
            expected={**before,'row_version':args['expected_version']+1,'validation_status':'validated'}
            if form==A:expected['active']=True
            if result!=expected:raise ValueError('Unexpected approval readback')
    return result


def execute(action,params,env=None):
    args=parse(action,json.dumps(params,ensure_ascii=False))
    target=cloud_journal.target_url(env)
    engine=create_engine(target,poolclass=NullPool,hide_parameters=True,connect_args={'connect_timeout':5})
    try:
        with engine.begin() as conn:
            conn.execute(text("SET LOCAL statement_timeout='30s'"));conn.execute(text("SET LOCAL lock_timeout='10s'"))
            info=conn.execute(text("SELECT current_database(),current_setting('server_version_num')::int,session_user,current_user,pg_has_role(session_user,'diavifin_v5_acctreview_operator','MEMBER'),rolsuper,rolcreaterole,rolcreatedb,rolbypassrls,rolreplication FROM pg_roles WHERE rolname=session_user")).one()
            if info[0]!=target.database or info[1]<150000 or info[2]!=target.username or info[2]!=info[3] or not info[4] or any(info[5:]):raise ValueError('Restricted individual reviewer required')
            if conn.execute(text("SELECT to_regclass('public.pilot_records') IS NOT NULL")).scalar_one():raise ValueError('Pilot database forbidden')
            before=None
            if action=='approve':
                inspect={k:v for k,v in args.items() if k!='expected_version'}
                before=check_result('inspect',inspect,conn.execute(text('SELECT cloud4.acctreview_inspect(:company_id,:form_code,:id)'),inspect).scalar_one())
                if before['validation_status']!='draft' or before['row_version']!=args['expected_version']:raise ValueError('Stale approval')
            queries={'inspect':'SELECT cloud4.acctreview_inspect(:company_id,:form_code,:id)',
                'approve':'SELECT cloud4.acctreview_approve(:company_id,:form_code,:id,:expected_version)',
                'calendar':'SELECT cloud4.acctreview_create_calendar(:company_id,:label,CAST(:start_date AS date),CAST(:end_date AS date))'}
            result=conn.execute(text(queries[action]),args).scalar_one()
            return check_result(action,args,result,before=before)
    finally:engine.dispose()


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--recipe-only',action='store_true',required=True)
    p.add_argument('action',choices=['inspect','approve','calendar','plan-calendar']);p.add_argument('--input',type=Path,required=True)
    a=p.parse_args()
    try:
        if not a.input.is_file() or a.input.stat().st_size>MAX_BYTES:raise ValueError('Invalid recipe file')
        args=parse('calendar' if a.action=='plan-calendar' else a.action,a.input.read_text(encoding='utf-8'))
        if a.action=='plan-calendar':result=monthly_plan(args['start_date'],args['end_date'])
        else:
            load_project_env(ROOT/'.env');result=execute(a.action,args)
        print(json.dumps({'recipe_only':True,'production_authorized':False,'result':result},ensure_ascii=False));return 0
    except Exception:
        print(json.dumps({'status':'blocked_or_failed','production_authorized':False,'instruction':'Inspect the exact record or calendar before retry; no automatic retry or production use'}));return 2


if __name__=='__main__':raise SystemExit(main())
