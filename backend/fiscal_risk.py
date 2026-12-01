"""Documentary risk dashboard, recomputing submitted workpapers on one pilot revision.
No statutory assessment, persistence, inferred coverage, posting or aggregate debt.
"""
from collections import Counter
from typing import Literal
import csv, io, json
from fastapi import APIRouter, Depends
from fastapi.responses import Response
from pydantic import Field
from . import collaboration as c, accounting_reference as ar, financial_analysis as fa
from . import tax_calendar as tc, vat_declaration_review as vd, income_tax_review as it, withholding_review as wr
from .bi_portfolio import csv_cell
from .vat_declaration_review import Digest

router=APIRouter(prefix='/api/collab',tags=['fiscal-risk'])
NOTE=('Synthese documentaire des controles recalcules sur une meme revision. Un seul papier par type TVA, IS, RAS ; '
      'aucune exhaustivite ni conformite legale presumee. La date de suivi concerne seulement le calendrier ; '
      'les papiers de travail ne reconstituent pas les evenements a cette date. Priorites operationnelles, '
      'non evaluation juridique ni estimation de dette. Aucun cumul des montants fiscaux. '
      'Actions suggerees non enregistrees ; aucune declaration, ecriture ni notification.')

class VAT(ar.Strict):
    module:Literal['TVA']
    workspace_id:str=Field(min_length=1,max_length=128)
    request:vd.Request
    expected_digest:Digest
class IS(ar.Strict):
    module:Literal['IS']
    workspace_id:str=Field(min_length=1,max_length=128)
    request:it.Request
    expected_digest:Digest
class RAS(ar.Strict):
    module:Literal['RAS']
    workspace_id:str=Field(min_length=1,max_length=128)
    request:wr.Request
    expected_digest:Digest
class Request(tc.Request):
    vat:VAT|None=None
    income_tax:IS|None=None
    withholding:RAS|None=None
class Export(Request):
    expected_digest:Digest
    dataset:Literal['issues','coverage','json']='json'

# Conservative default: unknown/new issues remain review, never silently discarded.
GAPS={'CANDIDATE_GAP','BALANCE_GAP','CONFLICTING_BALANCES','GROSS_GAP','GROSS_BELOW_DOCUMENTED_MINIMUM','BOOK_TAX_GAP','GROSS_NET_GAP','RATE_GAP','BOOK_GAP','REMITTANCE_GAP'}
HIGH_CAL={'DUPLICATE_PAYMENT','DUPLICATE_RETURN','PAYMENT_REFERENCE_INVALID','OVERPAYMENT','RETURN_LINK_INVALID'}
DONE={'completed','completed_late','no_amount_due'}

def report(state,rec,cid,wid,q):
    cal=tc.report(rec,cid,q)
    coverage=[];risks=[];sources={};occurrences=Counter()
    def risk(module,code,message,record_id='',scope='',priority='review',action='Examiner le justificatif et corriger ou documenter la source.',responsible_id=None,due_date=None):
        key=[module,code,record_id,scope];k=tuple(key);occurrences[k]+=1
        risks.append({'risk_id':ar.digest(key+[occurrences[k]]),'module':module,'code':code,'record_id':record_id,'scope':scope,'priority':priority,'message':message,'action':action,'responsible_id':responsible_id,'due_date':due_date})
    def cover(module,source,digest,start=None,end=None,count=0):
        coverage.append({'module':module,'status':'recalculated' if digest else 'missing','source_digest':digest,'period_start':start,'period_end':end,'issue_count':count if digest else None,'legal_verified':False,'complete':False})
        if digest:sources[module]=source
        else:risk(module,'WORKPAPER_MISSING','Aucun papier de travail fourni : controles inconnus.',action='Generer le papier de travail dans le module et importer ses parametres verifies.')
    task_by_record={}
    for t in cal['tasks']:task_by_record.setdefault(t['record_id'],t)
    ob_by_id={o['id']:o for o in cal['obligations']}
    for i in cal['issues']:
        rid=i['record_id'];t=task_by_record.get(rid,{})
        risk('CALENDRIER',i['code'],i['message'],rid,'registre','high' if i['code'] in HIGH_CAL else 'review',responsible_id=t.get('responsible_id') or ob_by_id.get(rid,{}).get('responsible_id'))
    for t in cal['tasks']:
        code=None;priority='review';action='Verifier le depot ou paiement et sa reference.'
        if t['status']=='completed_late':code='COMPLETED_LATE';action='Documenter le retard et verifier ses consequences.'
        elif t['status'] not in DONE and t['timing']=='overdue':code='DEADLINE_OVERDUE';priority='high'
        elif t['status'] not in DONE and t['timing'] in ('due_today','upcoming'):code='DEADLINE_NEAR';priority='high' if t['timing']=='due_today' else 'review'
        if code:risk('CALENDRIER',code,'Echeance documentaire : '+t['kind']+' / '+t['status'],t['record_id'],t['task_id'],priority,action,t['responsible_id'],t['due_date'])
    cover('CALENDRIER',{'digest':cal['digest'],'as_of':q.as_of,'task_count':len(cal['tasks']),'obligation_count':len(cal['obligations'])},cal['digest'],count=sum(x['module']=='CALENDRIER' for x in risks))
    for module,envelope in [('TVA',q.vat),('IS',q.income_tax),('RAS',q.withholding)]:
        if envelope is None:cover(module,None,None);continue
        if envelope.workspace_id!=wid:ar.fail('Parametres de controle issus d un autre dossier.',409)
        rq=envelope.request
        rev=rq.timing.revision if module=='TVA' else rq.revision
        if rev!=q.revision:ar.fail('Parametres fiscaux obsoletes : recalculer le papier source.',409)
        if module=='TVA':
            d=vd.report(rec,cid,rq);start,end=d['start'],d['end'];digest=d['sha256'];year=d['year_id'];company=d['company_id'];currency=d['currency']
        elif module=='IS':
            source=fa.read_source(state,rec,rq.receipt_id);meta=source[0]
            if meta['company_id']!=cid or meta['year_id']!=q.year_id:ar.fail('Source IS hors societe ou exercice.',409)
            d=it.report(rec,source,rq);start,end=meta['period_start'],meta['period_end'];digest=d['digest'];year=meta['year_id'];company=meta['company_id'];currency=meta['currency']
        else:
            d=wr.report(rec,cid,rq);start,end=d['start'],d['end'];digest=d['digest'];year=d['year_id'];company=d['company_id'];currency=d['currency']
        if (company,year,currency)!=(cid,q.year_id,'MAD'):ar.fail('Papier fiscal hors societe, exercice ou devise.',409)
        if digest!=envelope.expected_digest:ar.fail('Empreinte du papier fiscal differente : recalculer et exporter de nouveau.',409)
        for i in d['issues']:
            code=i['code'];rid=i.get('record_id') or i.get('invoice_id') or (rq.receipt_id if module=='IS' else '')
            scope=' / '.join(str(x) for x in (i.get('scope'),i.get('payment_id')) if x)
            risk(module,code,i['message'],rid,scope,'high' if code in GAPS else 'review')
        cover(module,{'digest':digest,'period_start':start,'period_end':end,'issue_count':len(d['issues'])},digest,start,end,len(d['issues']))
    if len(risks)>50000:ar.fail('Trop d alertes ; reduire le perimetre.',413)
    risks.sort(key=lambda x:(x['priority']!='high',x['module'],x['code'],x['record_id'],x['risk_id']))
    result={'engine':'diavifin.fiscal-risk.rc323f.v1','company_id':cid,'year_id':q.year_id,'revision':q.revision,'currency':'MAD','as_of':q.as_of,'horizon_days':q.horizon_days,'coverage':coverage,'sources':sources,'issues':risks,'counts':dict(Counter(i['priority'] for i in risks)),'module_counts':dict(Counter(i['module'] for i in risks)),'legal_verified':False,'coverage_complete':False,'tax_return_eligible':False,'published':False,'note':NOTE}
    result['digest']=ar.digest(result);return result

def current(wid,q,user):
    with c.engine().begin() as conn:
        sp,_=c.indexed_read(conn,wid,user)
        if sp['revision']!=q.revision:ar.fail('Dossier modifie : actualiser et recalculer.',409)
        state=json.loads(sp['state'])
        return report(state,c.record_map(state),sp['company_id'],wid,q)

@router.post('/workspaces/{wid}/fiscal-risk',dependencies=[Depends(c.write_guard)])
def preview(wid:str,q:Request,user=Depends(c.require_user)):
    return Response(json.dumps(current(wid,q,user),ensure_ascii=False),media_type='application/json',headers={'Cache-Control':'no-store'})

@router.post('/workspaces/{wid}/fiscal-risk/export',dependencies=[Depends(c.write_guard)])
def export(wid:str,q:Export,user=Depends(c.require_user)):
    r=current(wid,q,user)
    if r['digest']!=q.expected_digest:ar.fail('Tableau fiscal modifie : recalculer.',409)
    if q.dataset=='json':return Response(json.dumps(r,ensure_ascii=False),media_type='application/json',headers={'Cache-Control':'no-store'})
    meta='company_id year_id revision as_of digest legal_verified coverage_complete'.split()
    keys=('risk_id module code record_id scope priority message action responsible_id due_date' if q.dataset=='issues' else 'module status source_digest period_start period_end issue_count legal_verified complete').split()
    if q.dataset=='coverage':keys=[k for k in keys if k!='legal_verified']
    buf=io.StringIO(newline='');w=csv.writer(buf,delimiter=';',lineterminator='\r\n',quoting=csv.QUOTE_ALL);w.writerow(meta+keys)
    for row in r[q.dataset]:w.writerow([csv_cell(r[k]) for k in meta]+[csv_cell(row.get(k)) for k in keys])
    return Response('\ufeff'+buf.getvalue(),media_type='text/csv; charset=utf-8',headers={'Content-Disposition':f'attachment; filename="DIAVIFIN_FISCAL_RISK_{q.dataset}.csv"','Cache-Control':'no-store'})
