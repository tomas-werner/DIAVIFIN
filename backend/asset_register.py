"""RC27.3: documented fixed-asset register and conservative monthly proposals.
No legal depreciation convention inferred, no Sage writes, no automatic posting.
"""
from calendar import monthrange
from collections import Counter, defaultdict
from datetime import date
from decimal import Decimal
import json, re
from fastapi import APIRouter, Depends, Request as HttpRequest
from pydantic import Field
from . import collaboration as c, accounting_ledger as l
from .accounting_proposals import digest

router=APIRouter(prefix='/api/collab',tags=['asset-register'])
ASSET='operations.fixed_asset'; MOVEMENT='operations.asset_movement'; MARK='rc273_asset_proposal'; ENGINE='rc27.3.asset.monthly.v1'
METHODS={'linear_monthly','linear','lineaire','linéaire','straight_line'}
MAX_MONTHS=600

def month_at(start,offset):
    n=start.year*12+start.month-1+offset
    y,m=divmod(n,12);m+=1
    return date(y,m,1),date(y,m,monthrange(y,m)[1])

def schedule(cost,residual,commissioning,months):
    """Amounts in exact integer cents; cumulative rounding guarantees exact total."""
    if type(months) is not int or not 1<=months<=MAX_MONTHS or not isinstance(commissioning,date) or commissioning.year>=9950:raise ValueError('Durée ou date hors limites.')
    if not isinstance(cost,Decimal) or not isinstance(residual,Decimal) or not cost.is_finite() or not residual.is_finite() or not 0<=residual<=cost or any(x!=x.quantize(Decimal('.01')) for x in (cost,residual)):raise ValueError('Valeurs monétaires incohérentes.')
    base=int((cost-residual)*100);previous=0;rows=[]
    for i in range(months):
        start,end=month_at(commissioning,i)
        cumulative=(2*base*(i+1)+months)//(2*months) # ROUND_HALF_UP (positive)
        rows.append({'month':start.isoformat()[:7],'start':start.isoformat(),'end':end.isoformat(),'amount':l.fmt(Decimal(cumulative-previous)/100),'accumulated':l.fmt(Decimal(cumulative)/100),'theoretical_nbv':l.fmt(cost-Decimal(cumulative)/100)})
        previous=cumulative
    return rows

def movements(rec,cid):
    out=defaultdict(list)
    for code,r in rec.values():
        if code==MOVEMENT and l.active(r) and r.get('company')==cid and isinstance(l.val(r,'asset_id'),str):out[l.val(r,'asset_id')].append(r)
    return out

def proposal_map(rec,cid):
    out=defaultdict(list)
    es,_=l.group(rec)
    reversed_ids={e.get('ledger_reversal_of') for e in es.values() if e.get('company')==cid and e.get('ledger_reversal_of')}
    for e in es.values():
        m=e.get(MARK)
        if e.get('company')==cid and isinstance(m,dict) and isinstance(m.get('asset_id'),str):
            out[m['asset_id']].append({'id':e['id'],'month':m.get('month'),'status':e['status'],'amount':m.get('amount'),'reversal_active':e['id'] in reversed_ids})
    return out

def inspect_asset(rec,cid,r,ms,duplicates=False,with_schedule=True):
    v=r['values'];issues=[];schedule_rows=[];code=str(v.get('asset_code') or '')
    if not l.text(code,80) or not l.text(v.get('name'),160) or not l.text(v.get('category'),160):issues.append('Identification ou catégorie incomplète')
    if duplicates:issues.append('Code immobilisation en double')
    acquisition=l.iso(v.get('acquisition_date'));commission=l.iso(v.get('commissioning_date'))
    if not acquisition or not commission or commission<acquisition:issues.append('Dates acquisition / mise en service incohérentes')
    try:
        cost=l.amount(v.get('acquisition_cost'));residual=l.amount(v.get('residual_value'))
        opening=l.amount(v.get('opening_accumulated_depreciation'));impair=l.amount(v.get('opening_impairment'))
        if cost<=0 or residual>cost or opening+impair>cost:raise ValueError()
    except (ValueError,TypeError,l.HTTPException):
        cost=residual=opening=impair=None;issues.append('Montants de base ou soldes d’ouverture non documentés / incohérents')
    months=v.get('useful_life_months');method=str(v.get('depreciation_method') or '').strip().casefold()
    if type(months) is not int:
        # The generic input may store an integer as a string, never truncate fractions.
        months=int(months) if isinstance(months,str) and re.fullmatch(r'[0-9]{1,3}',months) else None
    if type(months) is not int or not 1<=months<=MAX_MONTHS or method not in METHODS:issues.append('Méthode linéaire et durée de 1 à 600 mois à documenter')
    asset_account=None
    try:
        ac=l.row(l.ACCOUNT,rec,v.get('account_id'),cid);asset_account=l.val(ac,'code')
        # Limit the automated case to tangible / intangible depreciable classes;
        # land, financial assets, assets under construction are excluded.
        if not isinstance(asset_account,str) or not asset_account.startswith(('22','23')) or asset_account.startswith(('231','239')) or l.val(ac,'active') is False or str(l.val(ac,'active')).lower() in ('false','0'):
            raise ValueError()
        if sum(code==l.ACCOUNT and l.active(a) and a.get('company')==cid and l.val(a,'code')==asset_account for code,a in rec.values())!=1 or any(code==l.ACCOUNT and l.active(a) and a.get('company')==cid and a['id']!=ac['id'] and (l.val(a,'parent_id')==ac['id'] or (isinstance(l.val(a,'code'),str) and l.val(a,'code').startswith(asset_account) and len(l.val(a,'code'))>len(asset_account))) for code,a in rec.values()):raise ValueError()
    except (ValueError,l.HTTPException):issues.append('Compte d’immobilisation amortissable à vérifier (hors terrains, en-cours et non-valeurs)')
    if not issues and commission and cost is not None:
        if commission.year>=9950:issues.append('Échéancier hors limites')
        elif with_schedule:
            try:schedule_rows=schedule(cost,residual,commission,months)
            except (ValueError,OverflowError):issues.append('Échéancier hors limites')
    blockers=[]
    if r['status']!='approved':blockers.append('Immobilisation non approuvée')
    if opening is None or opening!=0 or impair!=0:blockers.append('Reprise d’ouverture / dépréciation à rapprocher manuellement')
    if ms:blockers.append('Mouvements existants : rapprochement nécessaire avant proposition automatique')
    if cost is not None and cost==residual:blockers.append('Base amortissable nulle')
    return {'id':r['id'],'code':code,'name':v.get('name'),'category':v.get('category'),'status':r['status'],'account_code':asset_account,'acquisition_date':v.get('acquisition_date'),'commissioning_date':v.get('commissioning_date'),'cost':l.fmt(cost) if cost is not None else None,'residual':l.fmt(residual) if residual is not None else None,'opening_depreciation':l.fmt(opening) if opening is not None else None,'opening_impairment':l.fmt(impair) if impair is not None else None,'months':months,'method':method,'issues':issues,'proposal_blockers':blockers,'schedule_available':not issues,'proposal_eligible':not issues and not blockers,'movement_count':len(ms)},schedule_rows

def exit_proposals(rec,cid):
    """Historical evidence only. Not a refreshed carrying value or official posting."""
    from .year_end_operations import MARK as EXIT_MARK
    es,_=l.group(rec);reversed_ids={e.get('ledger_reversal_of') for e in es.values() if e.get('company')==cid and e.get('ledger_reversal_of')};out=defaultdict(list)
    for e in es.values():
        m=e.get(EXIT_MARK)
        if e.get('company')==cid and isinstance(m,dict) and m.get('kind') in ('disposal','partial_disposal'):
            out[m['source_key']].append({'id':e['id'],'number':l.val(e,'entry_number'),'date':l.val(e,'accounting_date'),'kind':m['kind'],'status':e['status'],'reversal_active':e['id'] in reversed_ids,'proof_sha256':m['sha256'],'summary':m['summary']})
    return out

def inventory(rec,cid):
    assets=[r for code,r in rec.values() if code==ASSET and l.active(r) and r.get('company')==cid];ms=movements(rec,cid);pm=proposal_map(rec,cid);exits=exit_proposals(rec,cid);counts=Counter(str(l.val(r,'asset_code') or '').strip().casefold() for r in assets);items=[]
    for r in assets:
        a,_=inspect_asset(rec,cid,r,ms[r['id']],counts[str(l.val(r,'asset_code') or '').strip().casefold()]>1,False);a['proposals']=pm[r['id']];a['exit_proposals']=exits[r['id']];items.append(a)
    return sorted(items,key=lambda a:(a['code'],a['id']))

def movement_review(rec,cid):
    """Documentary diagnostics; deliberately does not infer a posted amount or VNC."""
    out=[]
    for code,r in rec.values():
        if code!=MOVEMENT or not l.active(r) or r.get('company')!=cid:continue
        v=r['values'];issues=[];asset=None;period=None
        try:asset=l.row(ASSET,rec,v.get('asset_id'),cid)
        except l.HTTPException:issues.append('Immobilisation absente ou hors société')
        try:period=l.row(l.PERIOD,rec,v.get('period_id'),cid,r.get('year'))
        except l.HTTPException:issues.append('Période absente ou hors exercice')
        dt=l.iso(v.get('movement_date'))
        if not dt:issues.append('Date de mouvement invalide')
        if dt and asset and (not l.iso(l.val(asset,'acquisition_date')) or dt<l.iso(l.val(asset,'acquisition_date'))):issues.append('Mouvement antérieur à acquisition ou date acquisition absente')
        if period:
            ps,pe=l.iso(l.val(period,'start_date')),l.iso(l.val(period,'end_date'))
            if not (ps and pe and dt and ps<=dt<=pe):issues.append('Mouvement hors dates de période')
        kind=v.get('movement_type')
        if kind not in ('addition','depreciation','impairment','reversal','disposal'):issues.append('Type de mouvement inconnu')
        try:
            if l.amount(v.get('amount'))<=0:raise ValueError()
        except (l.HTTPException,ValueError):issues.append('Montant du mouvement non documenté ou invalide')
        proceeds=v.get('sale_proceeds')
        if kind=='disposal':
            try:l.amount(proceeds)
            except l.HTTPException:issues.append('Prix de cession non documenté')
        elif proceeds not in (None,''):
            try:
                if l.amount(proceeds)!=0:issues.append('Prix de cession sur mouvement autre que cession')
            except l.HTTPException:issues.append('Prix de cession invalide')
        if not l.text(v.get('reason'),2000):issues.append('Motif / référence à documenter')
        if r['status']!='approved':issues.append('Mouvement non approuvé')
        out.append({'id':r['id'],'asset_id':v.get('asset_id'),'asset_code':l.val(asset,'asset_code') if asset else None,'date':v.get('movement_date'),'type':kind,'amount':v.get('amount'),'sale_proceeds':proceeds,'status':r['status'],'reason':v.get('reason'),'issues':issues})
    return sorted(out,key=lambda x:(str(x['date'] or ''),x['id']))

class Request(l.StrictModel):
    revision:l.StrictInt=Field(ge=0,le=2147483646)
    asset_id:str=Field(min_length=1,max_length=128)
    month:str=Field(pattern=r'^\d{4}-(0[1-9]|1[0-2])$')
    year_id:str=Field(min_length=1,max_length=128)
    period_id:str=Field(min_length=1,max_length=128)
    journal_id:str=Field(min_length=1,max_length=128)
    expense_account_id:str=Field(min_length=1,max_length=128)
    accumulated_account_id:str=Field(min_length=1,max_length=128)
    entry_number:str=Field(min_length=1,max_length=80)
    piece_reference:str=Field(min_length=1,max_length=120)
    convention_reference:str=Field(min_length=1,max_length=500)
    confirm_full_month:bool=False
    confirm_no_duplicate:bool=False
    confirm_previous_months:bool=False
class Create(Request):preview_sha256:str=Field(pattern=r'^[0-9a-f]{64}$')

def plan(rec,cid,req,exclude_entry=None):
    if not all((req.confirm_full_month,req.confirm_no_duplicate,req.confirm_previous_months)) or not l.text(req.convention_reference,500):l.fail('Confirmer la convention mensuelle documentée, le rapprochement des mois antérieurs et l’absence de doublon avec Sage.')
    r=l.row(ASSET,rec,req.asset_id,cid);ms=movements(rec,cid)[r['id']]
    duplicates=sum(code==ASSET and l.active(x) and x.get('company')==cid and str(l.val(x,'asset_code') or '').strip().casefold()==str(l.val(r,'asset_code') or '').strip().casefold() for code,x in rec.values())>1
    a,rows=inspect_asset(rec,cid,r,ms,duplicates)
    if not a['proposal_eligible']:l.fail('Immobilisation non éligible : '+ '; '.join(a['issues']+a['proposal_blockers']))
    month=next((x for x in rows if x['month']==req.month),None)
    if not month or l.amount(month['amount'])<=0:l.fail('Mois hors échéancier ou dotation nulle.')
    existing=[x for x in proposal_map(rec,cid)[r['id']] if x['id']!=exclude_entry and x['month']==req.month]
    if existing:l.fail('Une proposition active existe déjà pour cette immobilisation et ce mois.',409)
    if any(x['id']!=exclude_entry and x['month']<req.month and (x['status']!='approved' or x['reversal_active']) for x in proposal_map(rec,cid)[r['id']]):l.fail('Une dotation antérieure est en attente ou contrepassée : rapprochement manuel requis.')
    # Full month in the selected fiscal period; no split or automatic catch-up.
    p=l.row(l.PERIOD,rec,req.period_id,cid,req.year_id);ps,pe=l.iso(l.val(p,'start_date')),l.iso(l.val(p,'end_date'))
    if not ps or not pe or not ps<=l.iso(month['start'])<=l.iso(month['end'])<=pe:l.fail('Le mois complet doit appartenir à la période choisie.')
    j=l.row(l.JOURNAL,rec,req.journal_id,cid)
    if l.val(j,'journal_type')!='general':l.fail('Journal OD requis pour la dotation.')
    expense=l.row(l.ACCOUNT,rec,req.expense_account_id,cid);acc=l.row(l.ACCOUNT,rec,req.accumulated_account_id,cid);de,cr=l.val(expense,'code'),l.val(acc,'code')
    suffix='2' if a['account_code'].startswith('22') else '3'
    expected='28'+suffix
    if not isinstance(de,str) or not de.startswith('619'+suffix) or not isinstance(cr,str) or not cr.startswith(expected):l.fail('Comptes indicatifs de dotation et d’amortissement incompatibles ; utiliser la saisie manuelle pour un autre référentiel.')
    label='Dotation '+a['code']+' '+req.month
    if not l.text(req.piece_reference,120) or not l.text(req.entry_number,80):l.fail('Numéro et justificatif obligatoires.')
    body=l.EntryInput(revision=req.revision,year_id=req.year_id,period_id=req.period_id,journal_id=req.journal_id,accounting_date=month['end'],entry_number=req.entry_number,piece_reference=req.piece_reference,label=label,lines=[l.EntryLine(account_id=expense['id'],label=label,debit=month['amount'],credit='0'),l.EntryLine(account_id=acc['id'],label=label,debit='0',credit=month['amount'])])
    fake={'rows':{}};e=l.build_entry(fake,rec,cid,body);l.validate_entry({**rec,**c.record_map(fake)},e,fake['rows'][l.LINE],True)
    evidence={'asset':r,'asset_account':rec[l.val(r,'account_id')][1],'expense':expense,'accumulated':acc,'month':month}
    proof={'schema':ENGINE,'asset_id':r['id'],'month':req.month,'amount':month['amount'],'source_sha256':digest(evidence),'configuration':req.model_dump(exclude={'revision','preview_sha256'})};proof['sha256']=digest(proof)
    return body,proof

def guard(previous,records,operation=None):
    target,act=operation or (None,None);counts=Counter()
    for rid,(code,r) in records.items():
        old=previous.get(rid);prior=old[1] if old else {};m=r.get(MARK)
        if MARK in prior and prior[MARK]!=m:l.fail('Provenance immobilisation immuable.')
        if MARK not in r:continue
        if code!=l.ENTRY or not l.managed(r) or not isinstance(m,dict) or m.get('schema')!=ENGINE or m.get('sha256')!=digest({k:v for k,v in m.items() if k!='sha256'}) or not isinstance(m.get('asset_id'),str) or not isinstance(m.get('month'),str):l.fail('Provenance immobilisation invalide.')
        if MARK not in prior and (rid!=target or act!='create_asset_proposal'):l.fail('Utiliser le moteur de dotations serveur.')
        if l.active(r):counts[(r.get('company'),m['asset_id'],m['month'])]+=1
        if rid==target and act=='edit':l.fail('Retirer puis régénérer la proposition de dotation.')
        if rid==target and act in ('create_asset_proposal','submit','review','approve'):
            try:req=Request(revision=0,**m['configuration'])
            except (ValueError,TypeError,KeyError):l.fail('Configuration de dotation invalide.')
            body,expected=plan(records,r['company'],req,rid)
            if expected!=m:l.fail('Source ou référentiel modifié : retirer et régénérer.')
            for k in ('period_id','journal_id','accounting_date','piece_reference','entry_number','label','piece_date'):
                if l.val(r,k)!=getattr(body,k):l.fail('En-tête de dotation incohérent.')
            ls=sorted(l.group(records)[1][rid],key=lambda x:l.val(x,'line_number'));want=[x.model_dump() for x in body.lines]
            for x in want:x['debit']=l.fmt(l.amount(x['debit']));x['credit']=l.fmt(l.amount(x['credit']))
            if [{k:(l.val(x,k) or "") if k in l.AXES else l.val(x,k) for k in want[0]} for x in ls]!=want:l.fail('Lignes de dotation incohérentes.')
    if any(n>1 for n in counts.values()):l.fail('Doublon de dotation active.')
    for rid,(code,r) in previous.items():
        if MARK in r and rid not in records:l.fail('Suppression physique de la provenance interdite.')

@router.get('/workspaces/{wid}/asset-register')
def register(wid:str,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        sp,role=c.indexed_read(conn,wid,user);rec=c.record_map(json.loads(sp['state']));cid=sp['company_id'];refs=l.report(rec,cid,limit=1)
        periods=[{'id':r['id'],'year_id':r['year'],**{k:l.val(r,k) for k in ('label','start_date','end_date','closed')}} for code,r in rec.values() if code==l.PERIOD and l.active(r) and r.get('company')==cid]
        return {'revision':sp['revision'],'role':role,'assets':inventory(rec,cid),'movement_review':movement_review(rec,cid),'accounts':refs['accounts'],'journals':refs['journals'],'periods':periods}

@router.get('/workspaces/{wid}/asset-register/{asset_id}/schedule')
def asset_schedule(wid:str,asset_id:str,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        sp,_=c.indexed_read(conn,wid,user);rec=c.record_map(json.loads(sp['state']));cid=sp['company_id'];r=l.row(ASSET,rec,asset_id,cid);ms=movements(rec,cid)[asset_id]
        a,rows=inspect_asset(rec,cid,r,ms);summary=next(x for x in inventory(rec,cid) if x['id']==asset_id)
        if summary['issues']:rows=[]
        return {'revision':sp['revision'],'asset':summary,'schedule':rows,'movements':[x for x in movement_review(rec,cid) if x['asset_id']==asset_id],'convention':'Mois entier dès le mois de mise en service ; hypothèse de simulation à valider. VNC théorique, hors mouvements réels.'}

def preview_or_create(wid,req,user,request,create=False):
    with c.engine().begin() as conn:
        sp,role,state,rec=l.locked(conn,wid,user,req.revision,request=request);cid=sp['company_id'];body,proof=plan(rec,cid,req)
        if not create:return {'entry':body.model_dump(),'proof':proof,'official_posting':False}
        if req.preview_sha256!=proof['sha256']:l.fail('Prévisualisation obsolète ou modifiée.',409)
        e=l.build_entry(state,rec,cid,body);e[MARK]=proof
        return {'id':e['id'],'revision':l.commit(conn,sp,role,user,state,e['id'],'create_asset_proposal'),'status':'draft','official_posting':False}

@router.post('/workspaces/{wid}/asset-register/preview',dependencies=[Depends(c.write_guard)])
def preview(wid:str,req:Request,request: HttpRequest, user=Depends(c.require_user)):return preview_or_create(wid,req,user,request)
@router.post('/workspaces/{wid}/asset-register/proposals',dependencies=[Depends(c.write_guard)])
def create(wid:str,req:Create,request: HttpRequest, user=Depends(c.require_user)):return preview_or_create(wid,req,user,request,True)
