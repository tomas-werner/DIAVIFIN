"""RC04.3: authenticated, read-only pilot management cockpit.
The existing exact-grain budget engine remains authoritative. No normalized V5
cost/margin results or implicit allocations are exposed as actual data.
"""
import json
from collections import Counter, defaultdict
from decimal import Decimal
from fastapi import APIRouter, Depends, HTTPException, Query, Response
from . import collaboration as c, analytic_budget as b, accounting_ledger as l

router = APIRouter(prefix='/api/collab', tags=['management-center'])
REGISTERS = (
    ('projects','Projets','core.project'),
    ('centers','Centres de coûts','core.cost_center'),
    ('contracts','Marchés et contrats','operations.contract'),
    ('progress','Décomptes / avancement','sector.project_progress'),
    ('units','Biens immobiliers','sector.property_unit'),
    ('budget_lines','Lignes budgétaires','planning.budget_line'),
)
WINDOWS = (
    ('budget-dashboard','Pilotage Budget / Réalisé / Forecast'),
    ('budget-approval','Validation budgétaire — scénario et lignes'),
    ('budget-commitments','Engagements et budget disponible'),
    ('cost-price','Coûts de revient — charges analytiques'),
    ('cash-forecast','Plan de trésorerie prévisionnelle'),
    ('budget-workbench','Poste de travail budgétaire complet'),
    ('budget-builder','Construction et consolidation budgétaire'),
    ('analytic-budget','Budget analytique détaillé'),
    ('accounting-ledger','Journal et analytique'),
    ('real-estate','Registre immobilier'),
    ('fpa-review','Scénarios et FP&A'),
    ('accounting-center','Poste comptable'),
    ('commercial-center','Commerce et trésorerie'),
)


def inventory(rec,cid):
    return [{'key':k,'label':label,'form':form,'count':len(rows),
             'statuses':dict(Counter(r.get('status') or 'unknown' for r in rows))}
            for k,label,form in REGISTERS for rows in [b.live(rec,form,cid)]]


def summarize(report):
    def totals(rows):
        comparable=[r for r in rows if r['state']=='comparable']
        # Never include unmatched amounts in a variance. Empty != zero.
        def total(key):
            return format(sum((Decimal(r[key]) for r in comparable),Decimal(0)), 'f') if comparable else None
        counts=Counter(r['state'] for r in rows)
        return {'counts':{k:counts[k] for k in ('comparable','budget_only','actual_only')},
                'budget':total('budget'),'actual':total('actual'),'delta':total('delta')}
    groups=defaultdict(list)
    for r in report['rows']:
        groups[(r['project_id'],r['project_code'])].append(r)
    return {'totals':totals(report['rows']),
            'projects':[{'project_id':pid,'project_code':code,**totals(rows)} for (pid,code),rows in sorted(groups.items())],
            'scenario':report['scenario'],'period':report['period'],'year_id':report['year_id'],
            'request':report['request'],'currency':report['currency'],'excluded':report['excluded'],
            'approved_entry_count':report['approved_entry_count'],'actual_line_count':report['actual_line_count'],
            'note':report['note']}


@router.get('/workspaces/{wid}/management-center')
def center(wid:str,response:Response,scenario_id:str=Query('',max_length=128),period_id:str=Query('',max_length=128),
           plan_type:str=Query('budget',pattern='^(budget|forecast)$'),budget_scope:str=Query('approved',pattern='^(approved|working)$'),
           revision:int|None=Query(None,ge=0,le=2147483646),user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        space,role=c.indexed_read(conn,wid,user)
        if bool(scenario_id)!=bool(period_id):raise HTTPException(422,'Choisir un scénario et une période.')
        if scenario_id and revision is None:raise HTTPException(422,'Révision obligatoire pour le comparatif.')
        if revision is not None and revision!=space['revision']:raise HTTPException(409,'Révision modifiée : actualiser le dossier.')
        state=json.loads(space['state']);rec=c.record_map(state);cid=space['company_id']
        summary=None
        if scenario_id:
            q=b.Request(revision=space['revision'],scenario_id=scenario_id,period_id=period_id,plan_type=plan_type,budget_scope=budget_scope)
            summary=summarize(b.report(state,cid,q))
        response.headers['Cache-Control']='no-store'
        return {'scope':'authenticated_pilot_management','label':space['label'],'role':role,'revision':space['revision'],
                'scenarios':[b.brief(r) for r in b.live(rec,'planning.scenario',cid)],
                'periods':[b.brief(r) for r in b.live(rec,l.PERIOD,cid)],
                'years':[b.brief(r) for r in b.live(rec,l.FY,cid)],
                'registers':inventory(rec,cid),'comparison':summary,
                'windows':[{'path':p,'label':label} for p,label in WINDOWS],
                'normalized_cost_price_connected':False,'normalized_forecast_connected':False,
                'normalized_inventory_margin_connected':False,'physical_postgresql_verified':False,'production_authorized':False}
