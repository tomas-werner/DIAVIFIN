"""RC05.5: one revision, one company, explicit annual review of the pilot.
Never invoke the normalized SQLite rehearsal or PostgreSQL recipe from HTTP.
"""
import json
from collections import Counter
from decimal import Decimal
from fastapi import APIRouter, Depends, HTTPException, Query, Response
from . import collaboration as c, accounting_ledger as l, business_cycle as bc
from . import commercial_center as cc, management_center as mc, analytic_budget as ab
from . import finance_center as fc, financial_analysis as fa, statement_builder as sb, cycle_trace as ct

router=APIRouter(prefix='/api/collab',tags=['integration-center'])
FLAGS={'normalized_v5_connected':False,'physical_postgresql_verified':False,'production_authorized':False,'accounting_completeness_verified':False}
BLOCKERS=(
    ('Coûts de revient et prévision projet','Moteurs V5 en recette isolée ; aucun coût normalisé calculé par cette fenêtre.'),
    ('Stocks et marges','Valorisation normalisée non raccordée au registre pilote.'),
    ('Lettrage et banque','Liens documentaires actuels ; aucune certification du rapprochement physique.'),
    ('FP&A et financement','Fenêtres historiques accessibles ; aucune reprise automatique des hypothèses de clôture.'),
    ('PostgreSQL / Neon','Adaptateur RC05.4 non validé physiquement ; aucune migration autorisée.'),
)
WINDOWS=(('accounting-center','Poste comptable'),('commercial-center','Commerce et trésorerie'),('management-center','Contrôle de gestion'),('finance-center','Finance et FP&A'),('cycle-trace','Traçabilité des cycles'),('analytic-budget','Budget analytique'),('financial-analysis','Ratios sur reçu RC15'),('matching','Rapprochements proposés'),('real-estate','Registre immobilier'),('fpa-review','Scénarios FP&A'))

def options(state,cid):
    rec=c.record_map(state);o=fc.options(state,cid)
    years=[{k:r['values'].get(k) for k in ('label','start_date','end_date')}|{'id':r['id']} for r in ab.live(rec,l.FY,cid)]
    periods=[ab.brief(r)|{'year_id':r.get('year')} for r in ab.live(rec,l.PERIOD,cid)]
    scenarios=[ab.brief(r)|{'year_id':r.get('year')} for r in ab.live(rec,'planning.scenario',cid)]
    return {'years':sorted(years,key=lambda x:(x['start_date'] or '',x['id']),reverse=True),'periods':periods,'scenarios':scenarios,'receipts':o['receipts']}

def balance_bridge(pilot,source_lines):
    """Exact account ID comparison. Unknown on either side remains unknown.
    Opening/closing net; gross movements compared separately. No certification.
    """
    a={r['account_id']:r for r in pilot};b={r['values']['account_id']:r['values'] for r in source_lines}
    def vals(r):
        if r is None:return None
        d=lambda k:Decimal(str(r[k]))
        return {'opening_net':d('opening_debit')-d('opening_credit'),'movement_debit':d('movement_debit'),'movement_credit':d('movement_credit'),'closing_net':d('closing_debit')-d('closing_credit')}
    fmt=lambda x:{k:format(v,'f') for k,v in x.items()} if x is not None else None
    rows=[]
    for aid in sorted(a.keys()|b.keys()):
        p,s=vals(a.get(aid)),vals(b.get(aid));diff={k:p[k]-s[k] for k in p} if p is not None and s is not None else None
        status=('equal' if not any(diff.values()) else 'difference') if diff is not None else 'pilot_only' if s is None else 'source_only'
        rows.append({'account_id':aid,'account_code':a.get(aid,{}).get('code'),'pilot':fmt(p),'source':fmt(s),'difference':fmt(diff),'status':status})
    counts=Counter(r['status'] for r in rows)
    return {'rows':rows,'counts':{k:counts[k] for k in ('equal','difference','pilot_only','source_only')},'all_observed_equal':bool(rows) and all(r['status']=='equal' for r in rows),'certified':False,'note':'Écarts = journal contrôlé − balance source. Comptes absents non assimilés à zéro. Périmètres potentiellement différents ; aucune correction ni certification.'}

def review(state,cid,revision,year_id,scenario_id='',period_id='',plan_type='budget',budget_scope='approved',receipt_id=''):
    rec=c.record_map(state)
    # The full workspace is a single company. Reject an inconsistent snapshot.
    if any((rid!=cid if code==l.COMPANY else r.get('company') not in (cid,None,'')) for rid,(code,r) in rec.items()):
        raise HTTPException(409,'Dossier incohérent : société étrangère détectée.')
    y=l.row(l.FY,rec,year_id,cid);start,end=l.iso(l.val(y,'start_date')),l.iso(l.val(y,'end_date'))
    if not start or not end or start>end:raise HTTPException(422,'Dates de l’exercice invalides.')
    if bool(scenario_id)!=bool(period_id):raise HTTPException(422,'Sélectionner ensemble le scénario et la période.')
    if period_id:
        p=l.row(l.PERIOD,rec,period_id,cid,year_id)
        s=l.row('planning.scenario',rec,scenario_id,cid)
        if s.get('year')!=year_id or p.get('year')!=year_id:raise HTTPException(422,'Scénario ou période hors exercice sélectionné.')
    if receipt_id:
        choices={x['id']:x for x in options(state,cid)['receipts']}
        r=choices.get(receipt_id)
        if not r:raise HTTPException(404,'Reçu indisponible.')
        if r['year_id']!=year_id or r['start_date']!=str(start) or r['end_date']!=str(end):raise HTTPException(422,'Le reçu doit couvrir exactement l’exercice sélectionné.')
    ledger=l.report(rec,cid,y=year_id,limit=0,include_balance=True)
    counts=Counter(e['status'] for e in l.group(rec)[0].values() if e.get('company')==cid and e.get('year')==year_id)
    accounting={'posted_count':ledger['posted_count'],'legacy_count':ledger['legacy_count'],'counts':{k:counts[k] for k in ('draft','submitted','reviewed','approved')},'debit':ledger['total_debit'] if ledger['posted_count'] else None,'credit':ledger['total_credit'] if ledger['posted_count'] else None,'accounts':len(ledger['balance_items']),'scope':'Exercice complet, seules écritures contrôlées approuvées.'}
    # The commercial cutoff is cumulative, not an annual turnover measure.
    scoped={rid:(code,r) for rid,(code,r) in rec.items() if (rid==cid if code==l.COMPANY else r.get('company')==cid)}
    trade,_,_=bc.analyze(scoped,end)
    trace=ct.report(scoped,cid,end)
    commercial=cc.summarize(trade)
    evidence={'summary':trace['summary'],'issue_codes':dict(Counter(x['code'] for x in trace['issues'])),'note':trace['note']}
    budget=mc.summarize(ab.report(state,cid,ab.Request(revision=revision,scenario_id=scenario_id,period_id=period_id,plan_type=plan_type,budget_scope=budget_scope))) if scenario_id else None
    finance=None;bridge=None
    if receipt_id:
        f=fa.report(state,receipt_id);meta=f['source']
        if meta['company_id']!=cid or meta['year_id']!=year_id or not meta['full_year']:raise HTTPException(409,'Source financière hors périmètre.')
        finance={'source':meta,'rows':[r for r in f['rows'] if r['code'] in ('CA','EBE','RN','FRNG','BFR','TN')],'unavailable':f['unavailable']}
        if meta['currency']=='MAD':
            lines=sb.context(state,meta['balance_snapshot_id'])[9]
            bridge=balance_bridge(ledger['balance_items'],lines)
            codes={r['id']:r['values'].get('code') for r in ab.live(rec,l.ACCOUNT,cid)}
            for r in bridge['rows']:r['account_code']=codes.get(r['account_id'])
    return {'year_id':year_id,'start_date':str(start),'end_date':str(end),'accounting':accounting,'commercial':commercial,'evidence':evidence,'registers':mc.inventory(rec,cid),'budget':budget,'finance':finance,'balance_bridge':bridge,'scope_note':'Journal : exercice complet. Commerce : encours cumulés à la date de fin choisie sur données actuelles. Liens et registres : état actuel tous exercices. Budget : période explicite. États : reçu annuel choisi. Les périmètres ne sont pas additifs.'}

@router.get('/workspaces/{wid}/integration-center')
def center(wid:str,response:Response,year_id:str=Query('',max_length=128),revision:int|None=Query(None,ge=0,le=2147483646),scenario_id:str=Query('',max_length=128),period_id:str=Query('',max_length=128),plan_type:str=Query('budget',pattern='^(budget|forecast)$'),budget_scope:str=Query('approved',pattern='^(approved|working)$'),receipt_id:str=Query('',max_length=128),user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        sp,role=c.indexed_read(conn,wid,user)
        if revision is not None and revision!=sp['revision']:raise HTTPException(409,'Révision modifiée : actualiser le dossier.')
        if (year_id or scenario_id or period_id or receipt_id) and (not year_id or revision is None):raise HTTPException(422,'Exercice et révision obligatoires pour calculer.')
        state=json.loads(sp['state']);cid=sp['company_id'];o=options(state,cid)
        result=review(state,cid,sp['revision'],year_id,scenario_id,period_id,plan_type,budget_scope,receipt_id) if year_id else None
        response.headers['Cache-Control']='no-store'
        return {'schema':'diavifin.integration-center.rc055.v1','label':sp['label'],'role':role,'revision':sp['revision'],**o,'review':result,'digest':sb.digest({'workspace':wid,'revision':sp['revision'],'review':result}) if result is not None else None,'windows':[{'path':p,'label':t} for p,t in WINDOWS],'blockers':[{'title':t,'detail':d} for t,d in BLOCKERS],**FLAGS}
