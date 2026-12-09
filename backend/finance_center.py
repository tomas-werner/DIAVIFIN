"""RC04.4: read-only financial cockpit using the historical pilot engines.
A single locked workspace revision per calculation; no accounting writes,
implicit assumptions, normalized V5 runtime access or production approval.
"""
import json
from collections import Counter
from fastapi import APIRouter, Depends, HTTPException, Query, Response
from . import collaboration as c, financial_analysis as fa, statement_builder as sb
from . import fpa_review as fp, valuation_review as vr

router = APIRouter(prefix='/api/collab', tags=['finance-center'])
WINDOWS = (
    ('statement-builder','États financiers et mapping'),
    ('financial-analysis','Ratios et analyses horizontale / verticale'),
    ('financial-diagnostic','Diagnostic pluriannuel'),
    ('financial-scoring','Scoring interne paramétré'),
    ('funding-table','Tableau de financement'),
    ('fpa-review','Business plan et scénarios FP&A'),
    ('valuation-review','Valorisation DCF et sensibilités'),
    ('etic-review','ETIC et annexes'),
    ('analytic-budget','Budget analytique'),
    ('accounting-center','Poste comptable'),
    ('management-center','Contrôle de gestion'),
)
REGISTERS = (
    ('strategy.business_model','Business Model Canvas'),
    ('strategy.assessment','Diagnostic stratégique'),
    ('planning.scenario','Scénarios'),
    ('planning.assumption','Hypothèses'),
    ('planning.revenue_driver','Drivers de ventes'),
    ('planning.cost_driver','Drivers de charges'),
    ('planning.working_capital_driver','Drivers de BFR'),
    ('planning.capex_plan','Investissements'),
    ('planning.financing_plan','Financements'),
    ('planning.cash_flow_plan','Plans de trésorerie'),
    ('valuation.model','Modèles de valorisation'),
    ('valuation.cash_flow','Flux de valorisation'),
)
FLAGS = dict(normalized_v5_connected=False, physical_postgresql_verified=False,
             production_authorized=False, financial_statements_certified=False)


def scoped(rec, code, cid):
    return [r for t,r in rec.values() if t==code and r.get('company')==cid and not r.get('deleted')]


def options(state,cid):
    rec=c.record_map(state)
    receipts=[]
    for r in scoped(rec,sb.BATCH,cid):
        if (m:=sb.receipt(r)):
            p=m['proof']; period=rec.get(p['period_id'])
            v=period[1]['values'] if period and period[0]=='core.period' and period[1].get('company')==cid and not period[1].get('deleted') else {}
            receipts.append({'id':r['id'],'period_id':p['period_id'],'year_id':r.get('year'),
                             'start_date':v.get('start_date'),'end_date':v.get('end_date'),
                             'label':v.get('label'),'mapping_version':p['mapping_version']})
    def items(code,keys):
        return [{'id':r['id'],'status':r['status'],**{k:r['values'].get(k) for k in keys}} for r in scoped(rec,code,cid)]
    return {'receipts':sorted(receipts,key=lambda r:(r['end_date'] or '',r['id']),reverse=True),
            'scenarios':items('planning.scenario',('code','label','revision','start_date','end_date')),
            'periods':items('core.period',('label','start_date','end_date','period_type')),
            'years':items('core.fiscal_year',('label','start_date','end_date')),
            'models':[r for r in items('valuation.model',('code','version_no','valuation_date','terminal_method','method')) if r['method']=='dcf'],
            'registers':[{'form':code,'label':label,'count':len(rows),'statuses':dict(Counter(r['status'] for r in rows))}
                         for code,label in REGISTERS for rows in [scoped(rec,code,cid)]],
            'windows':[{'path':p,'label':label} for p,label in WINDOWS]}


def guard_revision(space,revision):
    if revision!=space['revision']:
        raise HTTPException(409,'Révision modifiée : actualiser le dossier.')


def base(space,role,response):
    response.headers['Cache-Control']='no-store'
    return {'scope':'authenticated_pilot_finance','label':space['label'],'role':role,
            'revision':space['revision'],**FLAGS}


@router.get('/workspaces/{wid}/finance-center')
def center(wid:str,response:Response,receipt_id:str=Query('',max_length=128),
           previous_id:str=Query('',max_length=128),revision:int|None=Query(None,ge=0,le=2147483646),
           user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        space,role=c.indexed_read(conn,wid,user)
        if previous_id and not receipt_id:raise HTTPException(422,'Choisir le reçu courant.')
        if receipt_id and revision is None:raise HTTPException(422,'Révision obligatoire.')
        if revision is not None:guard_revision(space,revision)
        state=json.loads(space['state']);cid=space['company_id'];o=options(state,cid)
        actual=None
        if receipt_id:
            ids={r['id'] for r in o['receipts']}
            if receipt_id not in ids or (previous_id and previous_id not in ids):fa.fail('Reçu hors société ou absent.',404)
            d=fa.report(state,receipt_id,previous_id or None)
            if d['source']['company_id']!=cid or (d['previous_source'] and d['previous_source']['company_id']!=cid):fa.fail('Source hors société.',404)
            actual={k:d[k] for k in ('engine','source','previous_source','comparison','quality','unavailable','note')}
            # Preserve the authoritative values, exact inputs, quality and nulls.
            actual['rows']=[r for r in d['rows'] if r['group'] not in ('Verticale bilan','Verticale CPC') and not r['group'].startswith('Verticale')]
            actual['digest']=sb.digest({**d,'revision':space['revision'],'label':space['label']})
        return {**base(space,role,response),**o,'actual':actual}


@router.post('/workspaces/{wid}/finance-center/forecast',dependencies=[Depends(c.write_guard)])
def forecast(wid:str,q:fp.Request,response:Response,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        space,role=c.indexed_read(conn,wid,user);guard_revision(space,q.revision)
        d=fp.report(json.loads(space['state']),space['company_id'],q)
        digest=sb.digest({**d,'revision':space['revision'],'label':space['label']})
        return {**base(space,role,response),'forecast':{**{k:d[k] for k in ('engine','currency','scenario','request','note')},
                'cases':[{'case':x['case'],'sales_pct':x['sales_pct'],'cost_pct':x['cost_pct'],'summary':x['summary']} for x in d['cases']],
                'digest':digest}}


@router.post('/workspaces/{wid}/finance-center/valuation',dependencies=[Depends(c.write_guard)])
def valuation(wid:str,q:vr.Request,response:Response,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        space,role=c.indexed_read(conn,wid,user);guard_revision(space,q.revision)
        d=vr.report(json.loads(space['state']),space['company_id'],q)
        digest=sb.digest({**d,'label':space['label']})
        return {**base(space,role,response),'valuation':{**{k:d[k] for k in ('engine','currency','model_id','model_code','model_version','model_status','valuation_date','source_digest','rate_pct','growth_pct','terminal_method','base','sensitivity','parameters','published','evidence_independently_verified','note')},'digest':digest}}
