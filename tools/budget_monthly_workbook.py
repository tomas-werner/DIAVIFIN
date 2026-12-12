"""Offline preflight for the DIAVIFIN monthly budget workbook (no HTTP or DB writes).
Read raw input cells, not Excel's cached calculated values. Only an explicitly
selected, fully populated scenario can be exported for server-side preview.
"""
import argparse
from collections import Counter, defaultdict
from datetime import date, datetime, time
from decimal import Decimal, InvalidOperation
import hashlib
import json
import os
from pathlib import Path
import re
from openpyxl import load_workbook

HEADERS=('Mois','Scénario','Compte (texte)','Nature indicative','Projet','Centre de coûts',
         'Débit prévu (DH*)','Crédit prévu (DH*)','Net prévu D-C (DH*)','Hypothèse / preuve','Contrôle')
INPUTS=(0,1,2,4,5,6,7,9)
LIMIT=1200
MAX_MONEY=Decimal('900719925474.09')


def code(value,limit=128):
    if type(value) is not str or not value or value!=value.strip() or len(value)>limit or any(ord(c)<32 for c in value):
        raise ValueError('invalid_text')
    return value


def month(value):
    if isinstance(value,datetime):
        if value.time()!=time(0):raise ValueError('invalid_month')
        value=value.date()
    if isinstance(value,date) and value.day==1:return value.strftime('%Y-%m')
    raise ValueError('invalid_month')


def money(value):
    if type(value) not in (int,float,Decimal,str):raise ValueError('missing_or_invalid_amount')
    if isinstance(value,str) and not re.fullmatch(r'[0-9]{1,12}(\.[0-9]{1,2})?',value):raise ValueError('invalid_amount_text')
    try:
        d=Decimal(str(value))
        if not d.is_finite() or d<0 or d>MAX_MONEY or d!=d.quantize(Decimal('.01')):raise ValueError('invalid_amount')
    except InvalidOperation as exc:raise ValueError('invalid_amount') from exc
    return format(d,'.2f')


def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()


def inspect_workbook(path):
    path=Path(path);before=sha(path);groups=defaultdict(list);errors=[];seen=set()
    book=load_workbook(path,read_only=True,data_only=False,keep_links=False)
    try:
        if 'Budget' not in book.sheetnames:raise ValueError('Budget sheet missing')
        sheet=book['Budget'];sheet.reset_dimensions();n=0
        for n,cells in enumerate(sheet.iter_rows(min_col=1,max_col=11),1):
            v=[cell.value for cell in cells]
            if n==4:
                if tuple(v)!=HEADERS:raise ValueError('Unexpected Budget header')
                continue
            if n<5 or all(x is None for x in v):continue
            if n>LIMIT+4:raise ValueError('Too many budget rows')
            try:
                if any(cells[i].data_type=='f' for i in INPUTS):raise ValueError('formula_in_input')
                scenario=code(v[1]);m=month(v[0]);account=code(v[2])
                if not re.fullmatch(r'[67][0-9]{9}',account):raise ValueError('invalid_account_code')
                if all(v[i] is None or v[i]=='' for i in (4,5,6,7,9)):
                    groups[scenario].append(dict(row=n,month=m,status='not_entered'));continue
                project=code(v[4]);center=code(v[5]);justification=code(v[9],500)
                debit=money(v[6]);credit=money(v[7]);key=(scenario,m,account,project,center)
                if key in seen:raise ValueError('duplicate_grain')
                seen.add(key)
                groups[scenario].append(dict(row=n,month=m,status='candidate',line=dict(month=m,account_code=account,
                    project_code=project,cost_center_code=center,debit=debit,credit=credit,justification=justification)))
            except ValueError as exc:
                errors.append(dict(row=n,reason=str(exc)))
        if n<4:raise ValueError('Missing header')
    finally:book.close()
    if sha(path)!=before:raise ValueError('Source workbook changed while reading')
    return dict(source_sha256=before,groups=dict(groups),errors=errors,source_modified=False)


def report(data):
    summaries=[]
    for name,rows in data['groups'].items():
        counts=Counter(r['status'] for r in rows)
        summaries.append(dict(scenario=name,rows=len(rows),months=sorted({r['month'] for r in rows}),
                              candidate=counts['candidate'],not_entered=counts['not_entered'],
                              eligible_for_payload=not data['errors'] and counts['candidate']==len(rows)))
    return dict(source_sha256=data['source_sha256'],groups=summaries,errors=data['errors'],
                rows=sum(len(v) for v in data['groups'].values())+len(data['errors']),
                source_modified=False,server_preview_performed=False,complete_budget_certified=False,production_authorized=False)


def payload(data,scenario,scenario_id,revision,plan_type,confirm_mad):
    if confirm_mad is not True:raise ValueError('Confirm MAD explicitly')
    code(scenario_id)
    if type(revision) is not int or not 0<=revision<=2147483646 or plan_type not in ('budget','forecast'):
        raise ValueError('Invalid target revision or plan type')
    rows=data['groups'].get(scenario,[])
    if data['errors'] or not rows or any(r['status']!='candidate' for r in rows):
        raise ValueError('Incomplete or invalid workbook: no import payload')
    if len({r['month'][:4] for r in rows})!=1:raise ValueError('One exercise per import')
    return dict(revision=revision,scenario_id=scenario_id,plan_type=plan_type,lines=[r['line'] for r in rows])


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('workbook',type=Path);p.add_argument('--report',type=Path)
    p.add_argument('--payload',type=Path);p.add_argument('--scenario');p.add_argument('--scenario-id');p.add_argument('--revision',type=int)
    p.add_argument('--plan-type',choices=['budget','forecast']);p.add_argument('--confirm-mad',action='store_true');a=p.parse_args()
    data=inspect_workbook(a.workbook);result=report(data)
    def write(path,obj):
        # Never overwrite the source or a previous evidence file.
        with os.fdopen(os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600),'w',encoding='utf-8') as f:
            json.dump(obj,f,ensure_ascii=False,indent=2)
    if a.report:write(a.report,result)
    print(json.dumps(result,ensure_ascii=False,indent=2))
    if a.payload:write(a.payload,payload(data,a.scenario,a.scenario_id,a.revision,a.plan_type,a.confirm_mad))


if __name__=='__main__':main()
