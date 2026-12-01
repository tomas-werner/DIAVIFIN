"""RC18: explicit portfolio of approved, current server reports, read only.
No aggregation, FX conversion, consolidation, persisted access token or data copy.
"""
import csv, io, json, math, hashlib, unicodedata
from collections import Counter
from typing import Annotated
from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, Field
from . import collaboration as c, financial_server as fs
from .reporting_controls import REPORT, capture, obj

router = APIRouter(prefix='/api/collab/bi', tags=['bi-portfolio'])
VERSION = 'diavifin.bi.portfolio.v1'
MAX_WORKSPACES = 6
Ident = Annotated[str, Field(min_length=1, max_length=128)]

class Selection(BaseModel):
    model_config = ConfigDict(extra='forbid')
    workspace_id: Ident
    report_id: Ident
    snapshot_id: Ident

class Portfolio(BaseModel):
    model_config = ConfigDict(extra='forbid')
    selections: list[Selection] = Field(min_length=1, max_length=MAX_WORKSPACES)

class Export(Portfolio):
    expected_digest: str = Field(pattern=r'^[a-f0-9]{64}$')

def fail(msg, status=422):
    raise HTTPException(status, msg)

def digest(v):
    return hashlib.sha256(fs.canonical(v)).hexdigest()

@router.get('/workspaces')
def workspaces(user=Depends(c.require_user)):
    # Admin status never grants data access; filtered members get no portfolio data.
    return [{'id': x['id'], 'label': x['label']} for x in c.list_workspaces(user) if x['read_mode']=='full']

@router.get('/workspaces/{wid}/reports')
def reports(wid: str, offset: int=Query(0, ge=0, le=150000), limit: int=Query(30, ge=1, le=50), user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        space,_ = c.indexed_read(conn,wid,user)
        records=c.record_map(json.loads(space['state']))
        eligible=sorted((rid,r) for rid,(code,r) in records.items() if code==REPORT and not r.get('deleted') and r.get('status')=='approved' and capture(r) and fs.marker(r) is not None)
        items=[]
        for rid,r in eligible[offset:offset+limit]:
            # Only metadata. A candidate is not an assertion of freshness.
            p=obj(r['values'].get('frozen_payload'))
            periods=p.get('periods',[]) if isinstance(p,dict) else []
            items.append({'report_id':rid,'title':r['values'].get('label','Rapport'), 'revision':r['values'].get('revision'), 'periods':[{'snapshot_id':q['snapshot_id'],'start':q['start'],'end':q['end'],'currency':q['currency'],'full':q['full']} for q in periods if isinstance(q,dict) and all(k in q for k in ('snapshot_id','start','end','currency','full'))]})
        return {'workspace_id':wid,'label':space['label'],'revision':space['revision'],'total':len(eligible),'offset':offset,'limit':limit,'reports':items}

FIELDS=['dataset_digest','workspace_id','workspace_label','company_id','company_label','workspace_revision','report_id','report_revision','report_title','report_created_at','snapshot_id','snapshot_revision','year_id','period_id','period_start','period_end','coverage','currency','fact_id','original_fact_id','kpi_code','kpi_label','unit','value','state','reason','formula','kind','candidate_comparison_key','source_count','source_digest','payload_sha256','engine_sha256','report_partial','has_reserves']

def facts_for(conn, space, selection):
    records=c.record_map(json.loads(space['state']))
    pair=records.get(selection.report_id)
    if not pair or pair[0]!=REPORT or pair[1].get('deleted'):
        fail('Rapport introuvable dans le dossier sélectionné.',404)
    row=pair[1]
    if row.get('status')!='approved' or not capture(row) or not fs.receipt(conn,space['id'],row):
        fail('Le rapport doit être approuvé et muni d’une preuve serveur valide.',409)
    dep=fs.report_dependency(records,row,True)
    p=obj(row['values'].get('frozen_payload'))
    if dep.get('state')!='current' or not dep.get('source_approved') or dep.get('blocking_checks') or not dep.get('computed_metrics'):
        fail('Rapport obsolète ou sources non approuvées : sélectionner une nouvelle capture validée.',409)
    if row['company']!=space['company_id'] or p.get('company_id')!=space['company_id'] or p.get('capture_id')!=row['id']:
        fail('Périmètre du rapport incohérent.',409)
    partial=bool(dep.get('unavailable_checks') or dep.get('missing_metrics'))
    reserves=bool(p.get('notes','').strip())
    if partial and not reserves:fail('Rapport partiel sans réserves.',409)
    periods=[q for q in p['periods'] if q['snapshot_id']==selection.snapshot_id]
    if len(periods)!=1:fail('Version financière absente du rapport.',422)
    period=periods[0]
    trace=Counter(t['fact_id'] for t in p['lineage'])
    result=[]; seen=set()
    proof=p['server_calculation']
    for f in p['facts']:
        if f['snapshot_id']!=selection.snapshot_id:continue
        value=f['value'];state=f['state']
        if f['id'] in seen or (state=='ok' and (isinstance(value,bool) or not isinstance(value,(float,int)) or not math.isfinite(value))) or (state!='ok' and value is not None):fail('Fait financier incohérent.',409)
        seen.add(f['id'])
        # A matching key is only a technical comparability candidate, not a
        # business assertion of equivalent accounting policies or scope.
        comparison=digest([f['key'],f['unit'],period['currency'],period['start'],period['end'],period['full'],f['formula'],proof['engine_sha256']]) if f['kind']=='standard' else None
        result.append(dict(workspace_id=space['id'],workspace_label=space['label'],company_id=space['company_id'],company_label=p['company_label'],workspace_revision=space['revision'],report_id=row['id'],report_revision=int(row['values']['revision']),report_title=p['title'],report_created_at=p['created_at'],snapshot_id=period['snapshot_id'],snapshot_revision=period['snapshot_revision'],year_id=period['year_id'],period_id=period['period_id'],period_start=period['start'],period_end=period['end'],coverage='full' if period['full'] else 'interim',currency=period['currency'],fact_id=digest([space['id'],row['id'],f['id']]),original_fact_id=f['id'],kpi_code=f['key'],kpi_label=f['label'],unit=f['unit'],value=value,state=state,reason=f['reason'],formula=f['formula'],kind=f['kind'],candidate_comparison_key=comparison,source_count=trace[f['id']],source_digest=proof['source_digest'],payload_sha256=fs.payload_digest(row),engine_sha256=proof['engine_sha256'],report_partial=partial,has_reserves=reserves))
    if not result:fail('Aucun indicateur pour cette version.',409)
    return result

def dataset(body, user):
    selected=sorted(body.selections,key=lambda s:s.workspace_id)
    if len({s.workspace_id for s in selected})!=len(selected):fail('Une seule capture et période par dossier.')
    # Lock in deterministic order and recheck membership/policy after the lock,
    # exactly as the single-workspace routes do. All-or-nothing response.
    with c.engine().begin() as conn:
        locked=[c.indexed_read(conn,s.workspace_id,user)[0] for s in selected]
        facts=[]
        for space,s in zip(locked,selected):facts.extend(facts_for(conn,space,s))
        facts.sort(key=lambda x:(x['workspace_id'],x['kpi_code']))
        fingerprint=digest({'version':VERSION,'facts':facts})
        groups=Counter(f['candidate_comparison_key'] for f in facts if f['candidate_comparison_key'] and f['state']=='ok')
        return {'version':VERSION,'dataset_digest':fingerprint,'workspace_count':len(locked),'fact_count':len(facts),'comparable_candidates':sum(n>=2 for n in groups.values()),'facts':[{'dataset_digest':fingerprint,**f} for f in facts],'note':'Rapports approuvés et sources vérifiées au moment de la lecture. Une version et période par dossier, sans agrégation, conversion ou consolidation. Clé de comparaison indicative : vérifier les méthodes et périmètres comptables.'}

@router.post('/compare', dependencies=[Depends(c.write_guard)])
def compare(body:Portfolio,user=Depends(c.require_user)):
    return dataset(body,user)

def csv_cell(v):
    if v is None:return ''
    if isinstance(v,bool):return 'true' if v else 'false'
    if isinstance(v,(float,int)):return str(v)
    # Only text is protected; legitimate negative numeric values stay numeric.
    s=str(v)
    i=0
    while i<len(s) and (s[i].isspace() or unicodedata.category(s[i]) in ('Cc','Cf')):i+=1
    if s[i:].startswith(('=','+','-','@')) or s.startswith(('\t','\r','\n')):return "'"+s
    return s

@router.post('/export', dependencies=[Depends(c.write_guard)])
def export(body:Export,user=Depends(c.require_user)):
    data=dataset(body,user)
    if data['dataset_digest']!=body.expected_digest:fail('Sélection ou dossier modifié : recalculer le portefeuille avant export.',409)
    buf=io.StringIO(newline='');writer=csv.writer(buf,delimiter=';',lineterminator='\r\n',quoting=csv.QUOTE_ALL)
    writer.writerow(FIELDS)
    for f in data['facts']:writer.writerow([csv_cell(f[k]) for k in FIELDS])
    return Response('\ufeff'+buf.getvalue(),media_type='text/csv; charset=utf-8',headers={'Content-Disposition':'attachment; filename="DIAVIFIN_Portefeuille_KPI.csv"'})
