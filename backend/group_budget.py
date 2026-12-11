"""Read-only management budget portfolio (100% gross aggregation).

No statutory consolidation, ownership weighting, intercompany elimination,
FX translation, or inferred zero. Keep each company/account/axis grain.
"""
from collections import defaultdict
from contextlib import nullcontext
from decimal import Decimal
import json
from typing import Literal
from fastapi import APIRouter, Depends, Response
from pydantic import Field, StrictInt, StrictStr, StrictBool
from . import collaboration as c, budget_dashboard as bd, budget_builder as b
from . import accounting_ledger as l, statement_builder as sb, group_review as gr
from . import bi_portfolio as bi, pilot_budget_exports as ex

router=APIRouter(prefix='/api/collab/group-budget',tags=['group-budget'])
NOTE=('Agregation brute a 100 % des societes explicitement selectionnees, en MAD, sur le meme calendrier et arrete. '
      'Montants partiels saisis uniquement ; aucune imputation a zero. Les ecarts utilisent uniquement les paires comparables, '
      'sur la convention debit moins credit (positif defavorable). Les pourcentages sont recalcules sur les bases absolues comparables. '
      'Les effectifs de societes contributrices ne certifient pas la completude. Ne pas additionner detail, syntheses mensuelles et totaux. '
      'Aucune elimination intragroupe, consolidation reglementaire, conversion ou ecriture comptable.')
MAX_ROWS=40000
VALUES=('budget','actual','forecast','rolling_forecast')
VARIANCES=('actual_delta','forecast_delta','rolling_delta')
SUM_AMOUNTS=' '.join(k+'_entered' for k in VALUES)+' '+' '.join(k+' '+k+'_pct' for k in VARIANCES)
SUM_COUNTS=' '.join(k+'_count' for k in (*VALUES,*VARIANCES))+' rolling_missing_count grain_count member_count '+' '.join(k+'_members' for k in (*VALUES,*VARIANCES))
SCHEMA={
    'Source':ex.fields('group_label scope_reference currency budget_scope note',integer='member_count month_count',boolean='scope_confirmed policies_confirmed intercompany_eliminated production_authorized',dates='start_date end_date actual_through'),
    'Members':ex.fields('workspace_id workspace_label company_id entity_key company_label budget_scenario_id forecast_scenario_id budget_scenario_status forecast_scenario_status source_digest year_id',integer='revision budget_scenario_revision forecast_scenario_revision detail_count',dates='fiscal_start fiscal_end',boolean='complete_budget_certified actual_completeness_confirmed'),
    'Periods':ex.fields('month_key',dates='start_date end_date',boolean='actual_in_scope'),
    'BudgetDetail':ex.fields('workspace_id company_id month_key source_period_id account_id account_code account_name project_id project_code cost_center_id cost_center_code rolling_source budget_id forecast_id actual_line_ids',
        money='budget actual forecast rolling_forecast actual_delta actual_delta_pct forecast_delta forecast_delta_pct rolling_delta rolling_delta_pct'),
    'MemberMonthly':ex.fields('workspace_id month_key category',money=SUM_AMOUNTS,integer=SUM_COUNTS),
    'GroupMonthly':ex.fields('month_key category',money=SUM_AMOUNTS,integer=SUM_COUNTS),
    'GroupTotals':ex.fields('horizon category',money=SUM_AMOUNTS,integer=SUM_COUNTS),
    'ActualExclusions':ex.fields('workspace_id month_key reason',integer='count')
}
REL=['Members.workspace_id 1:N BudgetDetail.workspace_id','Periods.month_key 1:N BudgetDetail.month_key',
     'Members.workspace_id 1:N MemberMonthly.workspace_id','Periods.month_key 1:N MemberMonthly.month_key',
     'Periods.month_key 1:N GroupMonthly.month_key','Members.workspace_id 1:N ActualExclusions.workspace_id','Periods.month_key 1:N ActualExclusions.month_key']


class Member(bd.Selection):
    workspace_id:bi.Ident
    entity_key:StrictStr=Field(min_length=1,max_length=128)


class Portfolio(b.StrictBody):
    group_label:StrictStr=Field(min_length=1,max_length=160)
    scope_reference:StrictStr=Field(min_length=1,max_length=500)
    confirm_scope:StrictBool
    confirm_policies:StrictBool
    members:list[Member]=Field(min_length=2,max_length=6)


class Export(Portfolio):
    expected_digest:StrictStr=Field(pattern='^[a-f0-9]{64}$')
    format:Literal['xlsx','csv']='xlsx'


def summarize(rows,member_count):
    out=[]
    for category,summary in bd.aggregate(rows).items():
        prefix='6' if category=='charges' else '7'
        selected=[r for r in rows if r['account_code'].startswith(prefix)]
        contributing={k+'_members':len({r['workspace_id'] for r in selected if r.get(k) is not None})
                      for k in (*VALUES,*VARIANCES)}
        out.append(dict(category=category,member_count=member_count,**summary,**contributing))
    return out


def dataset(body,user,conn=None):
    if not body.confirm_scope or not body.confirm_policies:
        b.fail('Confirmer le perimetre et les conventions comparables.')
    label=gr.text_required(body.group_label);note=gr.text_required(body.scope_reference)
    sels=sorted(body.members,key=lambda x:x.workspace_id)
    if len({s.workspace_id for s in sels})!=len(sels) or len({gr.key(gr.text_required(s.entity_key)) for s in sels})!=len(sels):
        b.fail('Dossier ou identifiant juridique declare en double.')
    if len({s.budget_scope for s in sels})!=1:b.fail('Le statut du budget doit etre commun.')
    tables={k:[] for k in SCHEMA}
    detail=tables['BudgetDetail'];baseline=None;identities=set()
    with (c.engine().begin() if conn is None else nullcontext(conn)) as conn:
        spaces=[c.indexed_read(conn,s.workspace_id,user)[0] for s in sels]
        for s,sp in zip(sels,spaces):
            if sp['revision']!=s.revision:b.fail('Dossier modifie : recharger la selection.',409)
            state=json.loads(sp['state']);cid=sp['company_id']
            rec,co,_,year,periods=b.horizon(state,cid,s.budget_scenario_id)
            if len(rec)>50000:b.fail('Dossier trop volumineux.',413)
            for identity in gr.identity_keys(co):
                if identity in identities:b.fail('Identifiant fiscal ou juridique identique : verifier le doublon.')
                identities.add(identity)
            standard=l.val(co,'accounting_standard')
            if standard!='CGNC':b.fail('Referentiel CGNC commun requis pour cette agregation.')
            r=bd.report(state,cid,bd.Selection(**s.model_dump(include=set(bd.Selection.model_fields))))
            dates=[(m['period']['start_date'],m['period']['end_date'],m['actual_in_scope']) for m in r['monthly']]
            fiscal=(l.val(year,'start_date'),l.val(year,'end_date'))
            signature=(fiscal,dates,r['currency'],r['budget_scope'])
            if baseline is None:baseline=signature
            elif signature!=baseline:b.fail('Exercice, calendrier, arrete, devise ou statut divergents.')
            mkeys={m['period']['id']:m['period']['start_date'] for m in r['monthly']}
            if len(mkeys)!=len(dates):b.fail('Mois source en double.',503)
            source=dict(workspace_id=s.workspace_id,workspace_label=sp['label'],company_id=cid,
                company_label=l.val(co,'legal_name'),entity_key=gr.text_required(s.entity_key),revision=s.revision,
                year_id=year['id'],fiscal_start=fiscal[0],fiscal_end=fiscal[1],
                source_digest=r['digest'],detail_count=len(r['rows']),
                complete_budget_certified=False,actual_completeness_confirmed=False)
            for kind in ('budget','forecast'):
                scenario=r[kind+'_scenario']
                source.update({kind+'_scenario_id':scenario['id'],kind+'_scenario_revision':int(scenario['revision']),
                               kind+'_scenario_status':scenario['status']})
            tables['Members'].append(ex.pick(source,SCHEMA['Members']))
            member_rows=[];seen=set()
            for row in r['rows']:
                grain=(row['period_id'],row['account_id'],row['project_id'],row['cost_center_id'])
                if grain in seen:b.fail('Grain budgetaire source duplique.',503)
                seen.add(grain)
                if not row['account_code'].startswith(('6','7')):continue
                item=dict(row,workspace_id=s.workspace_id,company_id=cid,month_key=mkeys[row['period_id']],
                    source_period_id=row['period_id'],actual_line_ids=json.dumps(row['actual_line_ids'],ensure_ascii=False,separators=(',',':')))
                item=ex.pick(item,SCHEMA['BudgetDetail'])
                member_rows.append(item);detail.append(item)
                if len(detail)>MAX_ROWS:b.fail('Perimetre budgetaire trop volumineux.',413)
            by_month=defaultdict(list)
            for item in member_rows:by_month[item['month_key']].append(item)
            for m in r['monthly']:
                month=m['period']['start_date']
                for x in summarize(by_month[month],1):
                    tables['MemberMonthly'].append(dict(workspace_id=s.workspace_id,month_key=month,**x))
                for reason,count in sorted((m['excluded'] or {}).items()):
                    tables['ActualExclusions'].append(dict(workspace_id=s.workspace_id,month_key=month,reason=reason,count=count))
    _,dates,currency,scope=baseline
    cutoff=max(end for _,end,actual in dates if actual)
    tables['Source']=[dict(group_label=label,scope_reference=note,currency=currency,budget_scope=scope,
        member_count=len(sels),month_count=len(dates),scope_confirmed=True,policies_confirmed=True,
        intercompany_eliminated=False,production_authorized=False,start_date=dates[0][0],end_date=dates[-1][1],
        actual_through=cutoff,note=NOTE)]
    by_month=defaultdict(list)
    for row in detail:by_month[row['month_key']].append(row)
    for start,end,actual in dates:
        tables['Periods'].append(dict(month_key=start,start_date=start,end_date=end,actual_in_scope=actual))
        tables['GroupMonthly'].extend(dict(month_key=start,**x) for x in summarize(by_month[start],len(sels)))
    ytd={start for start,_,actual in dates if actual}
    for horizon,rows in (('full_horizon',detail),('year_to_date',[r for r in detail if r['month_key'] in ytd])):
        tables['GroupTotals'].extend(dict(horizon=horizon,**x) for x in summarize(rows,len(sels)))
    return ex.finish('group_budget',SCHEMA,tables,REL,NOTE)


@router.get('/workspaces')
def workspaces(user=Depends(c.require_user)):
    return bi.workspaces(user)


@router.post('/report',dependencies=[Depends(c.write_guard)])
def report(body:Portfolio,response:Response,user=Depends(c.require_user)):
    response.headers['Cache-Control']='no-store'
    return dataset(body,user)


@router.post('/export',dependencies=[Depends(c.write_guard)])
def export(body:Export,user=Depends(c.require_user)):
    d=dataset(body,user)
    if d['digest']!=body.expected_digest:b.fail('Selection ou sources modifiees : recalculer avant export.',409)
    return ex.download(d,body.format)


# Separate working paper: never modify the gross report or source records.
from . import group_budget_adjustments as ga

@router.post('/intercompany/report',dependencies=[Depends(c.write_guard)])
def intercompany_report(body:ga.Request,response:Response,user=Depends(c.require_user)):
    response.headers['Cache-Control']='no-store'
    return ga.dataset(body,user)

@router.post('/intercompany/export',dependencies=[Depends(c.write_guard)])
def intercompany_export(body:ga.Export,user=Depends(c.require_user)):
    d=ga.dataset(body,user)
    if d['digest']!=body.expected_digest:b.fail('Rapprochements ou sources modifies : recalculer avant export.',409)
    return ex.download(d,body.format)
