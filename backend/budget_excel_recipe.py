"""Offline strict workbook-to-JSON bridge. No credentials or database connection.

The workbook is data, never executable. Codes and amounts are exact text.
Only the explicit budget or adjustment recipe contract is accepted.
"""
from io import BytesIO
from pathlib import Path, PurePosixPath
import argparse
import json
from zipfile import ZipFile, BadZipFile
from defusedxml.ElementTree import fromstring
from openpyxl import load_workbook
from openpyxl.xml import DEFUSEDXML
from pydantic import ValidationError
from .normalized_budget_api_recipe import AppendDraft, DraftLine, AdjustDraft
from .modules.budgeting.application.recipe_contract import DraftAdjustmentLine

HEADERS=('period','account_code','project_code','cost_center_code','plan_type','amount','justification')
SHEET='Budget'
ADJUSTMENT_HEADERS=('line_id','amount','reason')
ADJUSTMENT_SHEET='Adjustments'
MAX_FILE=4*1024*1024
MAX_EXPANDED=16*1024*1024
MAX_ROWS=1200

class WorkbookRefused(ValueError):
    pass

def need(ok,reason):
    if not ok: raise WorkbookRefused(reason)

def check_zip(raw):
    need(type(raw) is bytes and 0<len(raw)<=MAX_FILE,'Invalid file size')
    with ZipFile(BytesIO(raw)) as z:
        items=z.infolist()
        need(len(items)<=128 and len({i.filename for i in items})==len(items),'Invalid archive structure')
        need(sum(i.file_size for i in items)<=MAX_EXPANDED,'Workbook expanded size exceeded')
        for i in items:
            name=i.filename; parts=PurePosixPath(name).parts; low=name.lower()
            need(not name.startswith('/') and '\\' not in name and '..' not in parts and not(i.flag_bits&1),'Unsafe archive entry')
            need(not any(x in low for x in ('vbaproject','externallinks','activex','embeddings','connections.xml','querytables','customxml','macrosheet','dialogsheets','pivotcache','drawings/','xl/media/')),'Unsupported workbook component')
            if low.endswith(('.xml','.rels')):
                root=fromstring(z.read(i))
                # Reject relationships outside package and executable spreadsheet objects.
                for node in root.iter():
                    local=node.tag.rsplit('}',1)[-1]
                    if local=='Relationship':
                        need(node.attrib.get('TargetMode','Internal')=='Internal','External relationship forbidden')
                    if local in ('f','definedName','externalReference','oleObject','control','hyperlink'):
                        # Print areas and other workbook-defined names are deliberately not imported.
                        raise WorkbookRefused('Formula or active workbook content forbidden')
            else:
                need(i.is_dir(),'Unexpected binary component')

def _read_rows(raw, sheet, headers, model, key, duplicate_message):
    try:
        check_zip(raw)
        need(DEFUSEDXML,'Safe XML parser required')
        wb=load_workbook(BytesIO(raw),read_only=False,data_only=False,keep_links=False)
        try:
            need(wb.sheetnames==[sheet],f'Exactly one sheet named {sheet} is required')
            ws=wb[sheet]
            need(ws.sheet_state=='visible' and not ws.merged_cells.ranges,'Hidden or merged sheet refused')
            need(ws.max_column==len(headers) and 2<=ws.max_row<=MAX_ROWS+1,'Unexpected dimensions')
            need(not any(r.hidden for r in ws.row_dimensions.values()) and not any(c.hidden for c in ws.column_dimensions.values()),'Hidden rows or columns refused')
            need(tuple(c.value for c in ws[1])==headers,'Header mismatch')
            rows=[]; keys=set()
            for i,cells in enumerate(ws.iter_rows(min_row=2,max_col=len(headers),max_row=ws.max_row),2):
                values=[c.value for c in cells]
                # No blank lines, formula, dates or coerced numbers. Empty optional cells are null.
                need(any(x is not None for x in values),f'Empty row {i}')
                need(all(c.data_type in ('s','inlineStr','n') and (c.value is None or type(c.value) is str) for c in cells),f'Row {i}: exact text cells required')
                try:
                    r=model.model_validate(dict(zip(headers,values)))
                except ValidationError:
                    raise WorkbookRefused(f'Row {i}: invalid field') from None
                row_key=key(r)
                need(row_key not in keys,f'Row {i}: {duplicate_message}')
                keys.add(row_key);rows.append(r.model_dump())
            return rows
        finally:
            wb.close()
    except WorkbookRefused:
        raise
    except Exception:
        raise WorkbookRefused('Invalid or unsupported workbook') from None

def workbook_rows(raw):
    return _read_rows(raw,SHEET,HEADERS,DraftLine,lambda r:r.grain(),'duplicate budget grain')

def adjustment_rows(raw):
    return _read_rows(raw,ADJUSTMENT_SHEET,ADJUSTMENT_HEADERS,DraftAdjustmentLine,
                      lambda r:r.line_id,'duplicate adjustment line')

def prepare_adjustment(raw,company_id,scenario_id,version,fingerprint,request_key):
    """Prepare a fixed snapshot-bound request. No database or HTTP writes."""
    try:
        return AdjustDraft(company_id=company_id,scenario_id=scenario_id,version=version,
                           fingerprint=fingerprint,request_key=request_key,
                           rows=[DraftAdjustmentLine(**r) for r in adjustment_rows(raw)]).model_dump()
    except ValidationError:
        raise WorkbookRefused('Invalid adjustment selection') from None

def prepare(raw,company_id,scenario_id,version):
    try:
        return AppendDraft(company_id=company_id,scenario_id=scenario_id,version=version,rows=[DraftLine(**r) for r in workbook_rows(raw)]).model_dump()
    except ValidationError:
        raise WorkbookRefused('Invalid scenario selection') from None

def main():
    p=argparse.ArgumentParser(description='Offline Excel-to-JSON budget recipe; never writes to the database')
    p.add_argument('source',type=Path); p.add_argument('destination',type=Path)
    p.add_argument('--company-id',required=True,type=int);p.add_argument('--scenario-id',required=True,type=int);p.add_argument('--version',required=True,type=int)
    p.add_argument('--adjustments',action='store_true',help='Use the three-column Adjustments sheet')
    p.add_argument('--fingerprint');p.add_argument('--request-key')
    args=p.parse_args()
    try:
        need(args.source.suffix.lower()=='.xlsx' and args.destination.suffix.lower()=='.json','Expected .xlsx input and .json output')
        with args.source.open('rb') as f:raw=f.read(MAX_FILE+1)
        if args.adjustments:
            need(args.fingerprint is not None and args.request_key is not None,'Explicit snapshot and request key required')
            data=prepare_adjustment(raw,args.company_id,args.scenario_id,args.version,args.fingerprint,args.request_key)
        else:
            need(args.fingerprint is None and args.request_key is None,'Adjustment options require --adjustments')
            data=prepare(raw,args.company_id,args.scenario_id,args.version)
        # Never overwrite existing files; create private file on POSIX.
        import os
        fd=os.open(args.destination,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        with os.fdopen(fd,'w',encoding='utf-8') as f: json.dump(data,f,ensure_ascii=False,indent=2);f.write('\n')
        print(json.dumps({'status':'prepared','rows':len(data['rows']),'production_authorized':False}))
        return 0
    except (WorkbookRefused,OSError):
        print(json.dumps({'status':'refused','production_authorized':False}))
        return 2

if __name__=='__main__':raise SystemExit(main())
