"""Authenticated exports of current planning reports, with no business approval."""
from datetime import date
from decimal import Decimal
from hashlib import sha256
import csv, io, json, zipfile
from typing import Literal
from fastapi import APIRouter, Depends, Request, Response
from pydantic import Field
from . import collaboration as c, budget_builder as b, statement_builder as sb
from . import budget_dashboard as budget, pilot_cash_forecast as cash, auxiliary_ledger as auxiliary
from .bi_portfolio import csv_cell

router=APIRouter(prefix='/api/collab',tags=['pilot-planning-exports'])
VERSION='diavifin.pilot-planning-export.v1'
LIMIT=150000

class BudgetExport(budget.Selection):
    report_digest:str=Field(pattern='^[a-f0-9]{64}$')
    format:Literal['xlsx','csv']='xlsx'

class CashExport(cash.Calculation):
    report_digest:str=Field(pattern='^[a-f0-9]{64}$')
    format:Literal['xlsx','csv']='xlsx'

class AuxiliaryExport(auxiliary.Selection):
    report_digest:str=Field(pattern='^[a-f0-9]{64}$')
    format:Literal['xlsx','csv']='xlsx'

def fields(text='',money='',integer='',boolean='',dates=''):
    return {k:t for t,keys in [('text',text),('decimal',money),('integer',integer),
            ('boolean',boolean),('date',dates)] for k in keys.split()}

BASE=fields('kind workspace_id company_id report_digest source_digest currency scenario_id scenario_code scenario_status forecast_scenario_id forecast_scenario_code forecast_scenario_status scope cutoff_period_id note',integer='workspace_revision scenario_revision forecast_scenario_revision',boolean='production_authorized')
AMOUNTS='budget_entered actual_entered forecast_entered rolling_forecast_entered actual_delta forecast_delta rolling_delta actual_delta_pct forecast_delta_pct rolling_delta_pct'
COUNTS='budget_count actual_count forecast_count rolling_forecast_count actual_delta_count forecast_delta_count rolling_delta_count rolling_missing_count grain_count'
BUDGET={
    'Source':BASE,
    'Periods':fields('period_id period_label',boolean='actual_in_scope',dates='start_date end_date'),
    'BudgetDetail':fields('detail_id period_id account_id account_code account_name project_id project_code cost_center_id cost_center_code nature rolling_source budget_id forecast_id',money='budget actual forecast rolling_forecast actual_delta actual_delta_pct forecast_delta forecast_delta_pct rolling_delta rolling_delta_pct'),
    'ActualLinks':fields('detail_id journal_line_id'),
    'MonthlySummary':fields('period_id nature',money=AMOUNTS,integer=COUNTS),
    'Totals':fields('range nature',money=AMOUNTS,integer=COUNTS),
    'Exclusions':fields('period_id reason',integer='count')}
CASH={
    'Source':BASE,
    'Periods':fields('period_id period_label',dates='start_date end_date'),
    'CashMonthly':fields('period_id coverage_reason',money='planned_incoming_entered planned_outgoing_entered incoming outgoing net_cash_flow net_operating net_investing net_financing opening_cash closing_cash funding_gap_to_minimum',integer='blocked_flow_count eligible_flow_count',boolean='coverage_confirmed_by_operator coverage_usable'),
    'CashFlows':fields('flow_id period_id label direction flow_class status party_id invoice_due_id debt_schedule_id issue financing_id',money='amount debt_gross_due',integer='schedule_version',boolean='eligible internal_transfer debt_balance_verified',dates='date debt_due_date'),
    'OpenItems':fields('invoice_id number party_id party direction due_id aging_bucket',money='open explicit_linked_plan remaining_not_explicitly_linked',integer='days_overdue',dates='due_date'),
    'AgingBuckets':fields('direction bucket',money='open explicit_linked_plan remaining_not_explicitly_linked',integer='item_count'),
    'AgingTotals':fields('direction',money='open explicit_linked_plan remaining_not_explicitly_linked overdue unknown_due'),
    'CashTotals':fields('opening_reason',money='opening_cash minimum_cash total_incoming total_outgoing closing_cash peak_funding_gap',integer='months_with_usable_coverage future_month_count'),
    'Exclusions':fields('group reason',integer='count')}
AUX_AMOUNTS='opening_debit_gross opening_credit_gross opening_net movement_debit movement_credit closing_net closing_debit closing_credit'
AUX={
    'Source':fields('kind workspace_id company_id report_digest currency year_id note',integer='workspace_revision source_line_count opening_entry_count',boolean='policy_active commercial_comparison_included coverage_certified production_authorized',dates='start_date end_date'),
    'AuxBalance':fields('balance_id account_id account_code account_name party_id party_code party_name reason',money=AUX_AMOUNTS),
    'AuxLines':fields('line_id entry_id journal entry_number piece account_id account_code party_id party_code reason label matching_code',money='debit credit running_net',dates='date'),
    'AccountControl':fields('account_id account_code scope',money=AUX_AMOUNTS,boolean='conserved'),
    'CommercialComparison':fields('party_id party_code party_name direction party_type account_id account_code status',money='commercial_open commercial_overdue unknown_due book_balance_normal_sign difference',integer='open_item_count'),
    'OtherBookBalances':fields('account_id account_code party_id party_code reason',money='closing_net'),
    'MatchingPreflight':fields('line_id entry_id account_id account_code party_id party_code blockers',money='debit credit',boolean='source_candidate',dates='date'),
    'MatchingCodes':fields('group_id account_id account_code matching_code party_id party_code status blockers',money='debit credit difference',integer='line_count'),
    'MatchingCodeLines':fields('group_id line_id'),
    'Exclusions':fields('group reason',integer='count')}
AUX_REL=['MatchingCodes.group_id 1:N MatchingCodeLines.group_id','MatchingPreflight.line_id 1:N MatchingCodeLines.line_id']
AUX_NOTE=('Grand livre de la periode et balance auxiliaire a la date de coupure, ecritures controlees approuvees. '
    'MatchingPreflight reprend les mouvements de tout exercice selectionne jusqu a la coupure, y compris ouverture. '
    'Les trois scopes de AccountControl sont non additifs. Comparatif commercial TTC tous exercices et solde du seul '
    'exercice comptable choisi ; les ecarts et montants egaux sont a justifier. Les avances et autres comptes restent '
    'separes. Ne pas additionner detail, balance, comparatif et controles. Aucune certification de couverture, '
    'aucun lettrage execute et aucune validation metier supplementaire.')
BUDGET_REL=['Periods.period_id 1:N BudgetDetail.period_id','BudgetDetail.detail_id 1:N ActualLinks.detail_id','Periods.period_id 1:N MonthlySummary.period_id','Periods.period_id 1:N Exclusions.period_id']
CASH_REL=['Periods.period_id 1:N CashMonthly.period_id','Periods.period_id 1:N CashFlows.period_id']
BUDGET_NOTE=('Detail signe debit moins credit ; produits en signe economique dans la synthese. '
    'Ecarts sur paires comparables uniquement, positif defavorable. Ne pas additionner detail, '
    'synthese et totaux, ni Horizon et YTD. ActualLinks contient la provenance sans montants. '
    'Couverture non certifiee.')
CASH_NOTE=('Flux futurs en MAD. Encours TTC : comparatif, jamais des flux a ajouter. '
    'Ne retenir que les flux eligibles ; virements internes exclus. Restant dette non certifie. '
    'Solde initial et couverture mensuelle declaratifs. Soldes non additifs entre mois. '
    'Besoin mesure aux bornes mensuelles, pas en cours de mois. Les tables AgingBuckets et AgingTotals sont des syntheses des OpenItems, non additives entre elles et jamais des flux a ajouter.')
IMPORT_NOTE=('CSV UTF-8 BOM, separateur point-virgule, decimales avec point. Importer via Power Query, '
    'sans detection automatique des types. Codes, identifiants et empreintes en texte ; types du manifeste, '
    'culture en-US pour decimales. Vide = inconnu ou non applicable, pas zero. XLSX : cellules numeriques '
    'et colonnes _exact en texte. Excel/BI peut arrondir les nombres. Ne joindre que les tables '
    'du meme dataset_digest. Les textes a risque de formule sont proteges dans les CSV. '
    'Power BI Desktop et Service non executes ni certifies.')

def pick(row,cols):
    return {k:row.get(k) for k in cols}

def meta(wid,report,scenario,scope,cutoff,kind,note,forecast=None,source_digest=None):
    forecast=forecast or {}
    return pick(dict(kind=kind,workspace_id=wid,company_id=report['company_id'],
        workspace_revision=report['revision'],report_digest=report['digest'],source_digest=source_digest,
        currency=report['currency'],scenario_id=scenario['id'],scenario_code=scenario.get('code'),
        scenario_status=scenario.get('status'),scenario_revision=int(scenario['revision']),
        forecast_scenario_id=forecast.get('id'),forecast_scenario_code=forecast.get('code'),
        forecast_scenario_status=forecast.get('status'),
        forecast_scenario_revision=int(forecast['revision']) if forecast else None,
        scope=scope,cutoff_period_id=cutoff,note=note,production_authorized=False),BASE)

def finish(kind,schemas,tables,relations,note):
    if set(schemas)!=set(tables):raise ValueError('Missing export table')
    if sum(map(len,tables.values()))>LIMIT:b.fail('Export trop volumineux.',413)
    for name,rows in tables.items():
        for row in rows:
            if set(row)!=set(schemas[name]):raise ValueError('Invalid export schema '+name)
            for k,t in schemas[name].items():
                v=row[k]
                if v is None:continue
                if t=='decimal':
                    if not isinstance(v,str) or not Decimal(v).is_finite():raise ValueError('Invalid decimal')
                elif t=='integer':
                    if type(v) is not int:raise ValueError('Invalid integer')
                elif t=='boolean':
                    if type(v) is not bool:raise ValueError('Invalid boolean')
                elif t=='date':
                    if not isinstance(v,str) or date.fromisoformat(v).isoformat()!=v:raise ValueError('Invalid date')
                elif not isinstance(v,str):raise ValueError('Invalid text')
    d=dict(version=VERSION,kind=kind,schema=schemas,tables=tables,relationships=relations,
           note=note,production_authorized=False,powerbi_execution_verified=False)
    d['digest']=sb.digest(d)
    return d

def budget_dataset(wid,report):
    tables={k:[] for k in BUDGET}
    tables['Source']=[meta(wid,report,report['budget_scenario'],report['budget_scope'],
        report['actual_through_period_id'],'budget',BUDGET_NOTE,report['forecast_scenario'])]
    for m in report['monthly']:
        p=m['period']
        tables['Periods'].append(dict(period_id=p['id'],period_label=p['label'],
            start_date=p['start_date'],end_date=p['end_date'],actual_in_scope=m['actual_in_scope']))
        for nature in ('charges','products'):
            tables['MonthlySummary'].append(dict(period_id=p['id'],nature=nature,**m['summary'][nature]))
        for reason,count in sorted((m['excluded'] or {}).items()):
            tables['Exclusions'].append(dict(period_id=p['id'],reason=reason,count=count))
    seen=set()
    for r in report['rows']:
        rid=sb.digest([r[k] for k in ('period_id','account_id','project_id','cost_center_id')])
        if rid in seen:raise ValueError('Duplicate budget grain')
        seen.add(rid)
        row=pick(r,BUDGET['BudgetDetail'])
        row.update(detail_id=rid,nature='charges' if r['account_code'].startswith('6') else 'products')
        tables['BudgetDetail'].append(row)
        for lid in r['actual_line_ids']:
            tables['ActualLinks'].append(dict(detail_id=rid,journal_line_id=lid))
    for label,key in (('horizon','summary'),('ytd','year_to_date')):
        for nature in ('charges','products'):
            tables['Totals'].append(dict(range=label,nature=nature,**report[key][nature]))
    return finish('budget',BUDGET,tables,BUDGET_REL,BUDGET_NOTE)

def cash_dataset(wid,src,report):
    tables={k:[] for k in CASH}
    r=dict(report,company_id=src['company_id'],revision=src['revision'])
    tables['Source']=[meta(wid,r,src['scenario'],src['scope'],
        src['cutoff_period_id'],'cash',CASH_NOTE,source_digest=src['digest'])]
    for m in report['months']:
        p=m['period']
        tables['Periods'].append(dict(period_id=p['id'],period_label=p['label'],
            start_date=p['start_date'],end_date=p['end_date']))
        row=pick(m,CASH['CashMonthly'])
        row.update(period_id=p['id'],**{'net_'+k:v for k,v in m['net_by_class'].items()})
        tables['CashMonthly'].append(row)
    for flow in src['flows']:
        row=pick(flow,CASH['CashFlows']);row['flow_id']=flow['id'];tables['CashFlows'].append(row)
    tables['OpenItems']=[pick(r,CASH['OpenItems']) for r in src['open_items']]
    for group in src['commercial_aging']['summary']:
        tables['AgingTotals'].append(pick(group,CASH['AgingTotals']))
        for row in group['buckets']:
            tables['AgingBuckets'].append(pick(dict(row,direction=group['direction']),CASH['AgingBuckets']))
    tables['CashTotals']=[pick({**report,**report['metrics']},CASH['CashTotals'])]
    for group in ('skipped','commercial_exclusions'):
        for reason,count in sorted(src[group].items()):
            tables['Exclusions'].append(dict(group=group,reason=reason,count=count))
    return finish('cash',CASH,tables,CASH_REL,CASH_NOTE)

def auxiliary_dataset(wid,report):
    tables={k:[] for k in AUX}
    comparison=report['commercial_comparison']
    tables['Source']=[pick(dict(report,kind='auxiliary',workspace_id=wid,report_digest=report['digest'],
        workspace_revision=report['revision'],commercial_comparison_included=comparison is not None,
        note=AUX_NOTE),AUX['Source'])]
    seen=set()
    for r in report['balance']:
        identity=sb.digest([r[k] for k in ('account_id','party_id','party_code','reason')])
        if identity in seen:raise ValueError('Duplicate auxiliary balance grain')
        seen.add(identity)
        tables['AuxBalance'].append(pick(dict(r,balance_id=identity),AUX['AuxBalance']))
    tables['AuxLines']=[pick(r,AUX['AuxLines']) for r in report['lines']]
    for r in report['reconciliation']:
        for scope in ('general','allocated','unassigned'):
            tables['AccountControl'].append(pick(dict(r[scope],account_id=r['account_id'],
                account_code=r['account_code'],scope=scope,conserved=r['conserved']),AUX['AccountControl']))
    if comparison is not None:
        tables['CommercialComparison']=[pick(r,AUX['CommercialComparison']) for r in comparison['rows']]
        tables['OtherBookBalances']=[pick(r,AUX['OtherBookBalances']) for r in comparison['other_book_balances']]
    preflight=report['matching_preflight']
    for r in preflight['lines']:
        tables['MatchingPreflight'].append(pick(dict(r,blockers='; '.join(r['blockers']),
            source_candidate=not r['blockers']),AUX['MatchingPreflight']))
    ids={r['line_id'] for r in tables['MatchingPreflight']}
    if len(ids)!=len(tables['MatchingPreflight']) or len(ids)!=report['source_line_count']:
        raise ValueError('Duplicate or missing preflight line')
    detail_ids=[r['line_id'] for r in tables['AuxLines']]
    if len(set(detail_ids))!=len(detail_ids) or not set(detail_ids)<=ids:
        raise ValueError('Invalid auxiliary detail identity')
    seen=set();linked=set()
    for r in report['matching_review']['groups']:
        gid=sb.digest([r['account_id'],r['matching_code']])
        if gid in seen or len(r['line_ids'])!=r['line_count']:
            raise ValueError('Invalid matching group identity')
        seen.add(gid)
        tables['MatchingCodes'].append(pick(dict(r,group_id=gid,blockers='; '.join(r['blockers'])),AUX['MatchingCodes']))
        for lid in r['line_ids']:
            if lid not in ids or lid in linked:raise ValueError('Invalid matching group link')
            linked.add(lid);tables['MatchingCodeLines'].append(dict(group_id=gid,line_id=lid))
    diagnostics={'auxiliary_issues':report['issues'],'entry_exclusions':report['excluded'],
        'matching_blockers':preflight['blockers'],
        'existing_code_status':report['matching_review']['counts']}
    if comparison is not None:diagnostics['commercial_exclusions']=comparison['commercial_exclusions']
    for group,reasons in diagnostics.items():
        for reason,count in sorted(reasons.items()):
            tables['Exclusions'].append(dict(group=group,reason=reason,count=count))
    return finish('auxiliary',AUX,tables,AUX_REL,AUX_NOTE)


def csv_table(cols,rows,digest):
    buf=io.StringIO(newline='')
    w=csv.writer(buf,delimiter=';',lineterminator='\r\n',quoting=csv.QUOTE_ALL)
    w.writerow(['dataset_digest',*cols])
    for r in rows:
        w.writerow([digest,*[(r[k] if cols[k]=='decimal' else csv_cell(r[k])) for k in cols]])
    return ('\ufeff'+buf.getvalue()).encode('utf-8')

def csv_zip(d):
    files={name+'.csv':csv_table(cols,d['tables'][name],d['digest'])
           for name,cols in d['schema'].items()}
    manifest=dict(version=VERSION,kind=d['kind'],digest=d['digest'],schema=d['schema'],
        row_counts={k:len(v) for k,v in d['tables'].items()},
        files_sha256={k:sha256(v).hexdigest() for k,v in files.items()},
        relationships=d['relationships'],note=d['note'],import_note=IMPORT_NOTE,
        production_authorized=False,powerbi_execution_verified=False)
    buf=io.BytesIO()
    with zipfile.ZipFile(buf,'w',zipfile.ZIP_DEFLATED) as z:
        for name,value in files.items():z.writestr(name,value)
        z.writestr('manifest.json',json.dumps(manifest,ensure_ascii=False,indent=2))
        z.writestr('LISEZ_MOI.txt',d['note']+'\n\n'+IMPORT_NOTE+'\n\n'+'\n'.join(d['relationships']))
    return buf.getvalue()

def xlsx(d):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment
    from openpyxl.worksheet.table import Table, TableStyleInfo
    from openpyxl.utils import get_column_letter
    from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
    w=Workbook();info=w.active;info.title='Notice'
    for k,v in [('DIAVIFIN','Rapport non certifie'),('Empreinte',d['digest']),
                ('Perimetre',d['note']),('Import',IMPORT_NOTE),('Relations','\n'.join(d['relationships']))]:
        info.append([k,v])
    info.column_dimensions['A'].width=24;info.column_dimensions['B'].width=110
    for i in range(3,6):
        info.cell(i,2).alignment=Alignment(wrap_text=True,vertical='top');info.row_dimensions[i].height=100
    def text(cell,v):
        cell.value=ILLEGAL_CHARACTERS_RE.sub('',v);cell.data_type='s';cell.number_format='@'
    def header(sh):
        for cell in sh[1]:
            cell.font=Font(color='FFFFFF',bold=True);cell.fill=PatternFill('solid',fgColor='173B55')
    header(info)
    for name,cols in d['schema'].items():
        sh=w.create_sheet(name)
        columns=[('dataset_digest','text')]+list(cols.items())+[(k+'_exact','exact') for k,t in cols.items() if t=='decimal']
        sh.append([k for k,t in columns])
        for i,r in enumerate(d['tables'][name],2):
            for j,(k,t) in enumerate(columns,1):
                v=d['digest'] if k=='dataset_digest' else r[k[:-6]] if t=='exact' else r[k]
                if v is None:continue
                cell=sh.cell(i,j)
                if t=='decimal':
                    cell.value=Decimal(v);cell.number_format='#,##0.0000;[Red](#,##0.0000);0.0000'
                elif t=='date':cell.value=date.fromisoformat(v);cell.number_format='yyyy-mm-dd'
                elif t in ('boolean','integer'):cell.value=v
                else:text(cell,v)
        sh.freeze_panes='C2';header(sh)
        for i,(k,t) in enumerate(columns,1):
            sh.column_dimensions[get_column_letter(i)].width=42 if k in ('note','label','account_name','coverage_reason','opening_reason','party') else 24
        if sh.max_row>1:
            tbl=Table(displayName='T_'+name,ref=sh.dimensions)
            tbl.tableStyleInfo=TableStyleInfo(name='TableStyleMedium2',showRowStripes=True,
                showColumnStripes=False,showFirstColumn=False,showLastColumn=False)
            sh.add_table(tbl)
    buf=io.BytesIO();w.save(buf);return buf.getvalue()

def download(d,fmt):
    data=csv_zip(d) if fmt=='csv' else xlsx(d)
    ext='zip' if fmt=='csv' else 'xlsx'
    media='application/zip' if fmt=='csv' else 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    filename='DIAVIFIN_'+d['kind']+'_'+d['digest'][:12]+'.'+ext
    return Response(data,media_type=media,headers={'Content-Disposition':'attachment; filename="'+filename+'"','Cache-Control':'no-store'})

@router.post('/workspaces/{wid}/budget-dashboard/export',dependencies=[Depends(c.write_guard)])
def export_budget(wid:str,body:BudgetExport,request:Request,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        sp,_,state=b._space(conn,wid,user,request,body.revision)
        c.ensure_record_index(conn,sp)
        report=budget.report(state,sp['company_id'],body)
        if report['digest']!=body.report_digest:b.fail('Sources modifiees : recalculer avant export.',409)
        d=budget_dataset(wid,report)
    return download(d,body.format)

@router.post('/workspaces/{wid}/cash-forecast/export',dependencies=[Depends(c.write_guard)])
def export_cash(wid:str,body:CashExport,request:Request,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        sp,_,state=b._space(conn,wid,user,request,body.revision)
        c.ensure_record_index(conn,sp)
        src=cash.source(state,sp['company_id'],body)
        report=cash.calculate(src,body)
        if report['digest']!=body.report_digest:b.fail('Sources modifiees : recalculer avant export.',409)
        d=cash_dataset(wid,src,report)
    return download(d,body.format)


@router.post('/workspaces/{wid}/auxiliary-ledger/export',dependencies=[Depends(c.write_guard)])
def export_auxiliary(wid:str,body:AuxiliaryExport,request:Request,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        sp,_,state=b._space(conn,wid,user,request,body.revision)
        c.ensure_record_index(conn,sp)
        report=auxiliary.report(c.record_map(state),sp['company_id'],body)
        report['workspace_id']=wid;report['digest']=sb.digest(report)
        if report['digest']!=body.report_digest:b.fail('Sources modifiees : recalculer avant export.',409)
        d=auxiliary_dataset(wid,report)
    return download(d,body.format)
