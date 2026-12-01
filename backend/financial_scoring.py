"""RC32.4C: transparent internal risk scoring of verified annual analytical receipts."""
from fractions import Fraction
from typing import Annotated, Literal
import csv, io, json
from fastapi import APIRouter, Depends
from fastapi.responses import Response
from pydantic import Field
from . import collaboration as c, financial_analysis as fa, statement_builder as sb
from .accounting_reference import Strict
from .bi_portfolio import csv_cell
from .vat_declaration_review import Digest

router=APIRouter(prefix='/api/collab',tags=['financial-scoring'])
CATALOG={
 'LIQ_GENERALE':('Liquidite generale','x','Liquidite'), 'LIQ_REDUITE':('Liquidite reduite','x','Liquidite'),
 'LIQ_IMMEDIATE':('Liquidite immediate','x','Liquidite'), 'TN':('Tresorerie nette','currency','Liquidite'),
 'AUTONOMIE':('Autonomie financiere','pct','Solvabilite'), 'ENDETTEMENT':('Dette brute / capitaux propres','x','Endettement'),
 'GEARING':('Dette nette / capitaux propres','x','Endettement'), 'CP':('Capitaux propres','currency','Solvabilite'),
 'MARGE_EBE':('Marge EBE','pct','Rentabilite'), 'MARGE_REX':('Marge exploitation','pct','Rentabilite'),
 'MARGE_NETTE':('Marge nette','pct','Rentabilite'), 'ROA_FIN':('ROA de cloture','pct','Rentabilite'),
 'ROE_FIN':('ROE de cloture','pct','Rentabilite'), 'FRNG':('Fonds de roulement','currency','Equilibre financier')}
Number=Annotated[str,Field(strict=True,pattern=r'^-?[0-9]{1,16}(\.[0-9]{1,4})?$',max_length=22)]
Text=Annotated[str,Field(strict=True,min_length=1,max_length=500)]
Id=Annotated[str,Field(strict=True,min_length=1,max_length=128)]
NOTE=('Score interne indicatif, sans calibration empirique ni probabilite de defaillance. Seuils, ponderations et reference choisis par le declarant, non valides independamment. '
      '0/50/100 points de risque par critere; score global pondere uniquement si tous les criteres sont calculables. Aucun seuil sectoriel precharge. '
      'Source RC15 analytique, zeros attestes non verifies independamment. Aucun avis de credit, classement reglementaire, decision automatique ni ecriture. Les criteres peuvent etre correles.')
class Criterion(Strict):
    code:Id
    direction:Literal['higher_better','lower_better']
    favorable:Number
    adverse:Number
    weight_pct:Number
    justification:Text
class Policy(Strict):
    name:Text
    sector:Text
    version:Id
    reference:Text
    criteria:list[Criterion]=Field(min_length=1,max_length=len(CATALOG))
class Request(Strict):
    revision:int=Field(ge=0,le=2147483646,strict=True)
    receipt_id:Id
    policy:Policy
class Export(Request):
    expected_digest:Digest
    dataset:Literal['csv','json']='csv'

def validate_policy(policy):
    seen=set();weights=Fraction(0)
    for r in policy.criteria:
        if r.code not in CATALOG or r.code in seen:fa.fail('Critere inconnu ou duplique : '+r.code)
        seen.add(r.code);w=Fraction(r.weight_pct);f=Fraction(r.favorable);a=Fraction(r.adverse)
        if not 0<w<=100:fa.fail('Ponderation strictement positive requise : '+r.code)
        if (r.direction=='higher_better' and f<=a) or (r.direction=='lower_better' and f>=a):fa.fail('Seuils incompatibles avec le sens : '+r.code)
        weights+=w
    if weights!=100:fa.fail('Somme exacte des ponderations : 100 % requis.')

def evaluate(meta,statements,accounts,policy):
    validate_policy(policy)
    rows=fa.metrics(statements);quality=fa.enrich(rows,statements,accounts);metrics={x['code']:x for x in rows}
    criteria=[];total=Fraction(0);available=Fraction(0)
    for r in policy.criteria:
        m=metrics[r.code];v=fa.exact_value(m);w=Fraction(r.weight_pct);f=Fraction(r.favorable);a=Fraction(r.adverse)
        if v is None:points=None;band='unavailable';action='Verifier le denominateur et les comptes sources; aucun score substitue.'
        else:
            favorable=v>=f if r.direction=='higher_better' else v<=f
            adverse=v<=a if r.direction=='higher_better' else v>=a
            points=0 if favorable else 100 if adverse else 50
            band={0:'favorable',50:'watch',100:'adverse'}[points]
            action={'favorable':'Maintenir la surveillance; ne prouve pas une absence de risque.','watch':'Examiner les composantes et documenter le contexte.','adverse':'Examiner en priorite les comptes et les hypotheses; proposer une action corrective.'}[band]
            available+=w;total+=w*points/100
        criteria.append({**r.model_dump(),**{k:m[k] for k in ('label','unit','formula','value','numerator','denominator','multiplier','calculation_status','source_line_values','zero_confirmed_buckets','mapped_account_count')},'dimension':CATALOG[r.code][2],'band':band,'risk_points':points,'weighted_points':fa.round_exact(w*points/100) if points is not None else None,'suggested_action':action})
    return {'source':meta,'policy':policy.model_dump(),'policy_digest':sb.digest(policy.model_dump()),'quality':quality,'criteria':criteria,'coverage_weight_pct':fa.round_exact(available),'score':fa.round_exact(total) if available==100 else None,'score_status':'indicative' if available==100 else 'incomplete','source_approved':meta['source_approved'],'note':NOTE,'legal_verified':False,'calibrated':False,'decision_eligible':False}

def report(state,cid,q):
    meta,lines,accounts=fa.read_source(state,c.record_map(state),q.receipt_id)
    if meta['company_id']!=cid:fa.fail('Source hors societe du dossier.',404)
    if not meta['full_year']:fa.fail('Selectionner un exercice annuel complet.')
    d=evaluate(meta,lines,accounts,q.policy);d.update(engine='diavifin.financial-scoring.rc324c.v1',revision=q.revision);return d

def snapshot(wid,q,user):
    with c.engine().begin() as conn:
        sp,_=c.indexed_read(conn,wid,user)
        if sp['revision']!=q.revision:fa.fail('Revision modifiee : actualiser les sources.',409)
        d=report(json.loads(sp['state']),sp['company_id'],q);d['label']=sp['label'];d['digest']=sb.digest(d);return d

@router.post('/workspaces/{wid}/financial-scoring/report',dependencies=[Depends(c.write_guard)])
def get_report(wid:str,q:Request,user=Depends(c.require_user)):
    return snapshot(wid,q,user)

@router.post('/workspaces/{wid}/financial-scoring/export',dependencies=[Depends(c.write_guard)])
def export_report(wid:str,q:Export,user=Depends(c.require_user)):
    d=snapshot(wid,q,user)
    if d['digest']!=q.expected_digest:fa.fail('Sources ou politique modifiees : recalculer.',409)
    if q.dataset=='json':return Response(json.dumps(d,ensure_ascii=False,indent=2),media_type='application/json',headers={'Content-Disposition':'attachment; filename="DIAVIFIN_scoring.json"','Cache-Control':'no-store'})
    buf=io.StringIO(newline='');w=csv.writer(buf,delimiter=';');s=d['source'];p=d['policy']
    cols=['code','label','dimension','unit','direction','favorable','adverse','weight_pct','value','numerator','denominator','multiplier','calculation_status','band','risk_points','weighted_points','justification','suggested_action','formula']
    w.writerow(['revision','digest','receipt_id','source_sha256','period_start','period_end','currency','source_approved','policy_sha256','policy_name','sector','policy_version','policy_reference','score_status','global_score','coverage_weight_pct']+cols+['zero_confirmed_buckets'])
    common=[d['revision'],d['digest'],s['receipt_id'],s['source_digest'],s['period_start'],s['period_end'],s['currency'],s['source_approved'],d['policy_digest'],p['name'],p['sector'],p['version'],p['reference'],d['score_status'],d['score'],d['coverage_weight_pct']]
    # csv_cell escapes formula injection; validated numeric strings remain numeric.
    numeric={'favorable','adverse','weight_pct','value','numerator','denominator','multiplier','risk_points','weighted_points'}
    for r in d['criteria']:w.writerow([csv_cell(x) for x in common[:14]]+common[14:]+[r[k] if k in numeric else csv_cell(r[k]) for k in cols]+[csv_cell(','.join(r['zero_confirmed_buckets']))])
    return Response('\ufeff'+buf.getvalue(),media_type='text/csv; charset=utf-8',headers={'Content-Disposition':'attachment; filename="DIAVIFIN_scoring.csv"','Cache-Control':'no-store'})
