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
from . import cash_forecast_store as cfs
from . import pilot_project_forecast as pf, project_forecast_store as pfs, pilot_cost_price as cp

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
    'OpeningReview':fields('review_digest register_id kind register_code account_id account_code statement_id issues',money='book_balance statement_closing book_minus_statement statement_gross_movement approved_matched_amount bank_unmatched_absolute',integer='book_line_count opening_line_count statement_line_count',boolean='physical_cash_verified',dates='statement_start'),
    'OpeningBookLinks':fields('account_id line_id'),
    'OpeningIssues':fields('issue',integer='count'),
    'CashDaily':fields('period_id',money='planned_incoming_entered planned_outgoing_entered incoming outgoing net_cash_flow opening_cash closing_cash funding_gap_to_minimum',integer='eligible_flow_count blocked_flow_count',boolean='coverage_usable',dates='date'),
    'DebtSchedules':fields('schedule_id financing_id reference lender status issues',money='principal_due interest_due fees_due total_due principal_paid interest_paid fees_paid total_paid principal_remaining interest_remaining fees_remaining total_remaining explicit_linked_plan remaining_not_explicitly_linked',integer='schedule_version allocation_count not_deducted_count',boolean='overdue net_documentary_usable',dates='due_date'),
    'DebtPayments':fields('allocation_id schedule_id payment_id status issues',money='principal_paid interest_paid fees_paid',boolean='deducted',dates='cleared_on'),
    'CashFlows':fields('flow_id period_id label direction flow_class status party_id invoice_due_id debt_schedule_id issue financing_id',money='amount debt_gross_due debt_paid debt_net_due',integer='schedule_version',boolean='eligible internal_transfer debt_balance_verified',dates='date debt_due_date'),
    'OpenItems':fields('invoice_id number party_id party direction due_id aging_bucket',money='open explicit_linked_plan remaining_not_explicitly_linked',integer='days_overdue',dates='due_date'),
    'AgingBuckets':fields('direction bucket',money='open explicit_linked_plan remaining_not_explicitly_linked',integer='item_count'),
    'AgingTotals':fields('direction',money='open explicit_linked_plan remaining_not_explicitly_linked overdue unknown_due'),
    'CashTotals':fields('opening_reason opening_basis opening_review_digest',money='opening_cash opening_book_total minimum_cash total_incoming total_outgoing closing_cash peak_funding_gap lowest_daily_cash peak_daily_funding_gap',integer='months_with_usable_coverage future_month_count daily_day_count',boolean='daily_trajectory_complete',dates='lowest_daily_cash_date peak_daily_funding_gap_date first_daily_shortfall_date'),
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
CASH_REL=['Periods.period_id 1:N CashMonthly.period_id','Periods.period_id 1:N CashDaily.period_id','Periods.period_id 1:N CashFlows.period_id','DebtSchedules.schedule_id 1:N DebtPayments.schedule_id']
BUDGET_NOTE=('Detail signe debit moins credit ; produits en signe economique dans la synthese. '
    'Ecarts sur paires comparables uniquement, positif defavorable. Ne pas additionner detail, '
    'synthese et totaux, ni Horizon et YTD. ActualLinks contient la provenance sans montants. '
    'Couverture non certifiee.')
CASH_NOTE=('Flux futurs en MAD. Encours TTC : comparatif, jamais des flux a ajouter. '
    'Ne retenir que les flux eligibles ; virements internes exclus. Les echeances nettes documentaires ne constituent pas un capital restant du certifie. DebtSchedules et DebtPayments ne sont pas des flux a ajouter. '
    'Solde initial et couverture mensuelle declaratifs, meme en cas de reprise explicite du diagnostic comptable. OpeningReview compare les releves exacts et les soldes comptables partiels ; OpeningBookLinks trace les lignes sans montant. Ne pas additionner le diagnostic au plan. Soldes non additifs entre mois. '
    'Besoin mensuel aux bornes mensuelles et besoin quotidien aux fins de jour, sans ordre intrajournalier. Ne jamais additionner CashDaily, CashMonthly, CashFlows et CashTotals : ils decrivent les memes flux a des grains distincts. Les tables AgingBuckets et AgingTotals sont des syntheses des OpenItems, non additives entre elles et jamais des flux a ajouter.')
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
    review=src['opening_review'];links=set()
    for r in review['rows']:
        tables['OpeningReview'].append(pick(dict(r,review_digest=review['digest'],issues='; '.join(r['issues'])),CASH['OpeningReview']))
        for lid in r.get('book_line_ids',[]):links.add((r['account_id'],lid))
    tables['OpeningBookLinks']=[dict(account_id=aid,line_id=lid) for aid,lid in sorted(links)]
    tables['OpeningIssues']=[dict(issue=k,count=v) for k,v in sorted(review['issues'].items())]
    debt=src['debt_review']
    tables['DebtSchedules']=[pick(dict(r,issues='; '.join(r['issues'])),CASH['DebtSchedules']) for r in debt['schedules']]
    tables['DebtPayments']=[pick(dict(r,issues='; '.join(r['issues'])),CASH['DebtPayments']) for r in debt['payments']]
    tables['CashDaily']=[pick(r,CASH['CashDaily']) for r in report['days']]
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


# Financial simulation exports use the existing typed, formula-safe file writer.
FORECAST_METRICS='selected_cost complementary_incurred_cost incurred_cost_estimate contract_remaining additional_to_engage other_remaining remaining_cost cost_at_completion full_life_budget cost_variance cost_variance_pct revenue_ht forecast_margin forecast_margin_pct realized_margin'
FORECAST_NOTE=('Simulation conditionnelle, en MAD, non approuvee. Les charges retenues ne sont pas un cout complet certifie. '
    'Les hypotheses et sources historiques ne sont pas recalculees a la date courante. '
    'Les totaux, biens, immeubles, marches et categories ont des grains distincts : ne pas les additionner. '
    'Les taux sont des pourcentages, jamais des montants ; vide signifie inconnu. '
    'Aucune valorisation de stock, marge realisee certifiee ni validation metier.')
FORECAST_SCHEMA={
    'Source':fields('workspace_id company_id project_id scenario_id year_id cutoff_period_id currency source_digest report_digest assumptions_digest receipt_digest reference reconciliation_status mode additional_cost_basis additional_cost_reason note',
        integer='source_revision workspace_revision version_no',boolean='historical coverage_confirmed cost_scope_certified production_authorized',dates='start_date cutoff completion_date'),
    'ForecastTotals':fields('complementary_reason budget_reason',money=FORECAST_METRICS),
    'ForecastContracts':fields('contract_id reference recorded_currency reason reference_receipt_digest',money='recorded_amount reference_remaining_cost remaining_cost',integer='reference_version_no',boolean='after_horizon',dates='start_date'),
    'ForecastCategories':fields('category reason',money='to_engage other_remaining'),
    'ForecastUnits':fields('unit_id code program_id building',money='direct_cost distributed_cost selected_cost complementary_cost remaining_cost cost_at_completion revenue_ht margin margin_pct'),
    'ForecastBuildings':fields('program_id building',integer='unit_count',money='selected_cost complementary_cost remaining_cost cost_at_completion revenue_ht margin margin_pct'),
    'AccountRules':fields('account_id category justification'),
    'ProjectWeights':fields('project_id reason',money='weight'),
    'UnitAssignments':fields('line_id unit_id justification'),
    'CategoryKeys':fields('category basis justification'),
    'Issues':fields('issue')}
COMPARE_SCHEMA={
    'Source':fields('workspace_id company_id project_id scenario_id cutoff_period_id currency base_receipt_digest target_receipt_digest base_source_digest target_source_digest note',
        integer='workspace_revision base_version target_version',boolean='same_source_digest source_freshness_verified production_authorized'),
    'VersionComparison':fields('metric unit',money='base target delta')}
COST_SCHEMA={
    'Source':fields('workspace_id company_id project_id scenario_id year_id cutoff_period_id currency source_digest report_digest unit_basis allocation_reason note',
        integer='workspace_revision',boolean='cost_scope_complete production_authorized',dates='start_date cutoff'),
    'CostTotals':fields(money='total_selected_cost total_allocated unassigned_cost project_cost excluded_charge_total'),
    'CostProjects':fields('project_id code name status',money='allocated_cost'),
    'CostCategories':fields('category',money='amount'),
    'CostCenters':fields('cost_center_id code',money='amount'),
    'CostAllocations':fields('line_id period_id account_id account_code project_id cost_center_id cost_center_code category basis',money='amount'),
    'CostExceptions':fields('line_id account_code project_id category reason justification kind',money='amount'),
    'CostUnits':fields('unit_id code label',money='weight allocated_cost'),
    'AccountRules':fields('account_id category justification'),
    'ProjectWeights':fields('project_id',money='weight')}
COST_NOTE=('Charges analytiques partielles, signe debit moins credit. Le detail de ventilation et les syntheses ne sont pas additifs entre eux. '
    'Les charges exclues et non affectees ne sont pas des couts du projet. Les stocks et immobilisations ne sont pas valorises. '
    'Aucune certification ni ecriture.')


def forecast_dataset(wid,revision,src,hyp,report,receipt=None):
    tables={k:[] for k in FORECAST_SCHEMA}
    detail=hyp.get('detailed_units') or {};q=hyp['cost_request'];receipt=receipt or {}
    tables['Source']=[pick(dict(src,workspace_id=wid,workspace_revision=revision,source_revision=src['revision'],
        start_date=src['start'],completion_date=report['completion_date'],source_digest=src['digest'],
        report_digest=report['digest'],assumptions_digest=report['assumptions_digest'],receipt_digest=receipt.get('receipt_digest'),
        version_no=receipt.get('version_no'),reference=report['reference'],historical=bool(receipt),
        coverage_confirmed=report['coverage_confirmed_by_operator'],mode='detail' if detail else q['unit_basis'],
        additional_cost_basis=detail.get('future_basis'),additional_cost_reason=detail.get('future_reason'),
        note=FORECAST_NOTE),FORECAST_SCHEMA['Source'])]
    tables['ForecastTotals']=[pick(dict(report['metrics'],complementary_reason=report['complementary_reason'],
        budget_reason=report['budget_reason']),FORECAST_SCHEMA['ForecastTotals'])]
    for ct in report['contracts']:
        hint=ct.get('reference_hint') or {}
        tables['ForecastContracts'].append(pick(dict(ct,contract_id=ct['id'],
            reference_receipt_digest=hint.get('receipt_digest'),reference_version_no=hint.get('version_no'),
            reference_remaining_cost=hint.get('remaining_cost')),FORECAST_SCHEMA['ForecastContracts']))
    tables['ForecastCategories']=[pick(r,FORECAST_SCHEMA['ForecastCategories']) for r in report['other']]
    tables['ForecastUnits']=[pick(dict(r,unit_id=r['id']),FORECAST_SCHEMA['ForecastUnits']) for r in report['unit_estimates']]
    tables['ForecastBuildings']=[pick(r,FORECAST_SCHEMA['ForecastBuildings']) for r in report.get('building_estimates',[])]
    tables['AccountRules']=[pick(r,FORECAST_SCHEMA['AccountRules']) for r in q['rules']]
    tables['ProjectWeights']=[pick(dict(r,reason=q['allocation_reason']),FORECAST_SCHEMA['ProjectWeights']) for r in q['shares']]
    tables['UnitAssignments']=[pick(r,FORECAST_SCHEMA['UnitAssignments']) for r in detail.get('unit_assignments',[])]
    tables['CategoryKeys']=[pick(r,FORECAST_SCHEMA['CategoryKeys']) for r in detail.get('category_bases',[])]
    tables['Issues']=[dict(issue=r) for r in report['issues']]
    return finish('forecast',FORECAST_SCHEMA,tables,[],FORECAST_NOTE)


def forecast_compare_dataset(wid,revision,key,report):
    a,z=report['base'],report['target']
    row=pick(dict(key,workspace_id=wid,workspace_revision=revision,currency='MAD',
        base_receipt_digest=a['receipt_digest'],target_receipt_digest=z['receipt_digest'],
        base_source_digest=a['source_digest'],target_source_digest=z['source_digest'],
        base_version=a['version_no'],target_version=z['version_no'],
        same_source_digest=report['same_source_digest'],source_freshness_verified=False,
        production_authorized=False,note=report['note']),COMPARE_SCHEMA['Source'])
    facts=[dict(metric=k,unit='percentage_points' if k=='forecast_margin_pct' else 'MAD',
        base=a['metrics'][k],target=z['metrics'][k],delta=report['deltas'][k]) for k in pfs.METRICS]
    return finish('forecast_compare',COMPARE_SCHEMA,{'Source':[row],'VersionComparison':facts},[],FORECAST_NOTE+' '+report['note'])


def cost_dataset(wid,src,q,report):
    tables={k:[] for k in COST_SCHEMA}
    tables['Source']=[pick(dict(src,workspace_id=wid,workspace_revision=src['revision'],cutoff_period_id=q.cutoff_period_id,
        start_date=src['start'],source_digest=src['digest'],report_digest=report['digest'],
        unit_basis=q.unit_basis,allocation_reason=q.allocation_reason,note=COST_NOTE),COST_SCHEMA['Source'])]
    tables['CostTotals']=[pick(report,COST_SCHEMA['CostTotals'])]
    tables['CostProjects']=[pick(dict(r,project_id=r['id']),COST_SCHEMA['CostProjects']) for r in report['projects']]
    tables['CostCategories']=[pick(r,COST_SCHEMA['CostCategories']) for r in report['categories']]
    tables['CostCenters']=[pick(r,COST_SCHEMA['CostCenters']) for r in report['centers']]
    tables['CostAllocations']=[pick(r,COST_SCHEMA['CostAllocations']) for r in report['allocations']]
    for group in ('excluded','unassigned'):
        tables['CostExceptions'].extend(pick(dict(r,line_id=r['id'],kind=group),COST_SCHEMA['CostExceptions']) for r in report[group])
    tables['CostUnits']=[pick(dict(r,unit_id=r['id']),COST_SCHEMA['CostUnits']) for r in (report['unit_result'] or {}).get('units',[])]
    tables['AccountRules']=[pick(r.model_dump(),COST_SCHEMA['AccountRules']) for r in q.rules]
    tables['ProjectWeights']=[pick(r.model_dump(),COST_SCHEMA['ProjectWeights']) for r in q.shares]
    return finish('cost_price',COST_SCHEMA,tables,[],COST_NOTE)


class ProjectForecastExport(b.StrictBody):
    forecast:pf.Forecast
    report_digest:cp.HASH
    format:Literal['xlsx','csv']='xlsx'

class ProjectHistoryExport(pf.ForecastLoad):
    receipt_digest:cp.HASH
    format:Literal['xlsx','csv']='xlsx'

class ProjectCompareExport(pf.ForecastCompare):
    base_receipt_digest:cp.HASH
    target_receipt_digest:cp.HASH
    format:Literal['xlsx','csv']='xlsx'

class CostPriceExport(b.StrictBody):
    calculation:cp.Calculation
    report_digest:cp.HASH
    format:Literal['xlsx','csv']='xlsx'


@router.post('/workspaces/{wid}/cost-price/export',dependencies=[Depends(c.write_guard)])
def export_cost_price(wid:str,body:CostPriceExport,request:Request,user=Depends(c.require_user)):
    q=body.calculation
    with c.engine().begin() as conn:
        sp,_,state=b._space(conn,wid,user,request,q.revision)
        c.ensure_record_index(conn,sp)
        src=cp.source(state,sp['company_id'],q);report=cp.calculate(src,q)
        if report['digest']!=body.report_digest:b.fail('Sources modifiees : recalculer avant export.',409)
        d=cost_dataset(wid,src,q,report)
    return download(d,body.format)


@router.post('/workspaces/{wid}/cost-price/forecast/export',dependencies=[Depends(c.write_guard)])
def export_project_forecast(wid:str,body:ProjectForecastExport,request:Request,user=Depends(c.require_user)):
    q=body.forecast
    with c.engine().begin() as conn:
        sp,_,state=b._space(conn,wid,user,request,q.cost_request.revision)
        c.ensure_record_index(conn,sp)
        src=pf.source(state,sp['company_id'],q);report=pf.calculate(src,q)
        if report['digest']!=body.report_digest:b.fail('Sources modifiees : recalculer avant export.',409)
        d=forecast_dataset(wid,sp['revision'],src,q.model_dump(),report)
    return download(d,body.format)


@router.post('/workspaces/{wid}/cost-price/forecast/history-export',dependencies=[Depends(c.write_guard)])
def export_project_history(wid:str,body:ProjectHistoryExport,request:Request,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        records,key=pf.historical_context(conn,wid,user,request,body)
        saved=pfs.load(records,key,body.version_no)
        if saved['receipt']['receipt_digest']!=body.receipt_digest:b.fail('Recu historique divergent.',409)
        d=forecast_dataset(wid,body.revision,saved['source'],saved['assumptions'],saved['calculation'],saved['receipt'])
    return download(d,body.format)


@router.post('/workspaces/{wid}/cost-price/forecast/compare-export',dependencies=[Depends(c.write_guard)])
def export_project_compare(wid:str,body:ProjectCompareExport,request:Request,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        records,key=pf.historical_context(conn,wid,user,request,body)
        report=pfs.compare(records,key,body.base_version,body.target_version)
        if report['base']['receipt_digest']!=body.base_receipt_digest or report['target']['receipt_digest']!=body.target_receipt_digest:
            b.fail('Recus historiques divergents.',409)
        d=forecast_compare_dataset(wid,body.revision,key,report)
    return download(d,body.format)


# Historical exports preserve the saved source revision and never recalculate.
CASH_HISTORY_NOTE=CASH_NOTE+' Version historique immuable, non certifiee ; aucune verification de fraicheur des sources.'
CASH_HISTORY_SCHEMA={**CASH,'HistoryReceipt':fields('id previous_id reference author_id created_at receipt_digest source_digest assumptions_digest report_digest status',
    integer='version_no source_revision',boolean='historical source_freshness_verified daily_trajectory_complete')}
CASH_COMPARE_SCHEMA={
    'Source':fields('workspace_id company_id scenario_id cutoff_period_id scope currency base_receipt_digest target_receipt_digest base_source_digest target_source_digest base_reference target_reference note',
        integer='workspace_revision base_version target_version base_source_revision target_source_revision',
        boolean='same_source_digest same_month_horizon source_freshness_verified production_authorized'),
    'CashVersionComparison':fields('metric unit',money='base target delta'),
    'CashDateComparison':fields('metric',dates='base target'),
    'CashMonthComparison':fields(money='base_closing target_closing delta',boolean='both_periods_present',dates='start_date end_date')}


def cash_history_dataset(wid,saved):
    src=saved['source'];calc=saved['calculation'];receipt=saved['receipt']
    d=cash_dataset(wid,src,calc)
    tables=d['tables']
    tables['Source'][0].update(kind='cash_history',note=CASH_HISTORY_NOTE)
    tables['HistoryReceipt']=[pick(dict(receipt,assumptions_digest=calc['assumptions_digest'],report_digest=calc['digest']),
        CASH_HISTORY_SCHEMA['HistoryReceipt'])]
    return finish('cash_history',CASH_HISTORY_SCHEMA,tables,CASH_REL,CASH_HISTORY_NOTE)


def cash_compare_dataset(wid,revision,key,report):
    a,z=report['base'],report['target']
    row=pick(dict(key,workspace_id=wid,workspace_revision=revision,currency='MAD',
        base_receipt_digest=a['receipt_digest'],target_receipt_digest=z['receipt_digest'],
        base_source_digest=a['source_digest'],target_source_digest=z['source_digest'],
        base_reference=a['reference'],target_reference=z['reference'],
        base_source_revision=a['source_revision'],target_source_revision=z['source_revision'],
        base_version=a['version_no'],target_version=z['version_no'],
        same_source_digest=report['same_source_digest'],same_month_horizon=report['same_month_horizon'],
        source_freshness_verified=False,production_authorized=False,note=report['note']),CASH_COMPARE_SCHEMA['Source'])
    return finish('cash_compare',CASH_COMPARE_SCHEMA,dict(Source=[row],
        CashVersionComparison=[dict(metric=k,unit='MAD',base=a['metrics'][k],target=z['metrics'][k],delta=report['deltas'][k]) for k in cfs.METRICS],
        CashDateComparison=[dict(metric=k,base=a['dates'][k],target=z['dates'][k]) for k in cfs.DATES],
        CashMonthComparison=[pick(m,CASH_COMPARE_SCHEMA['CashMonthComparison']) for m in report['months']]),
        [],CASH_HISTORY_NOTE+' '+report['note'])


class CashHistoryExport(cash.CashLoad):
    receipt_digest:cash.Digest
    format:Literal['xlsx','csv']='xlsx'


class CashCompareExport(cash.CashCompare):
    base_receipt_digest:cash.Digest
    target_receipt_digest:cash.Digest
    format:Literal['xlsx','csv']='xlsx'


@router.post('/workspaces/{wid}/cash-forecast/history-export',dependencies=[Depends(c.write_guard)])
def export_cash_history(wid:str,body:CashHistoryExport,request:Request,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        records,key=cash.historical_context(conn,wid,user,request,body)
        saved=cfs.load(records,key,body.version_no)
        if saved['receipt']['receipt_digest']!=body.receipt_digest:b.fail('Recu historique divergent.',409)
        d=cash_history_dataset(wid,saved)
    return download(d,body.format)


@router.post('/workspaces/{wid}/cash-forecast/compare-export',dependencies=[Depends(c.write_guard)])
def export_cash_comparison(wid:str,body:CashCompareExport,request:Request,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        records,key=cash.historical_context(conn,wid,user,request,body)
        report=cfs.compare(records,key,body.base_version,body.target_version)
        if report['base']['receipt_digest']!=body.base_receipt_digest or report['target']['receipt_digest']!=body.target_receipt_digest:
            b.fail('Recus historiques divergents.',409)
        d=cash_compare_dataset(wid,body.revision,key,report)
    return download(d,body.format)
