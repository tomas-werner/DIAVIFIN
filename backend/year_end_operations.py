"""RC31.8. Limited, documented CGNC proposals. Never statutory approval or Sage posting."""
from collections import Counter
from typing import Annotated, Literal
import json
from fastapi import APIRouter, Depends, Request as HttpRequest
from pydantic import Field, StrictInt, StrictBool, TypeAdapter
from . import collaboration as c, accounting_ledger as l, annual_close as ac, closing_operations as co, statement_builder as s, asset_register as ar
from .accounting_reference import require_general_model

router=APIRouter(prefix='/api/collab',tags=['year-end-operations'])
MARK='rc318_year_end_proposal'; ENGINE='diavifin.year-end.rc318.v1'
PROFIT=('1140','1151','1152','1161','4465'); LOSS=('1169',)
class Common(l.StrictModel):
    revision:StrictInt=Field(ge=0,le=2147483646)
    year_id:str=Field(min_length=1,max_length=128)
    period_id:str=Field(min_length=1,max_length=128)
    journal_id:str=Field(min_length=1,max_length=128)
    accounting_date:str=Field(pattern=r'^\d{4}-\d{2}-\d{2}$')
    entry_number:str=Field(min_length=1,max_length=80)
    piece_reference:str=Field(min_length=1,max_length=120)
    evidence_reference:str=Field(min_length=1,max_length=500)
    confirm_validated:StrictBool=False
    confirm_no_duplicate:StrictBool=False
class Destination(l.StrictModel):
    account_id:str=Field(min_length=1,max_length=128)
    amount:str=Field(max_length=32)
class Allocation(Common):
    kind:Literal['allocation']
    opening_entry_id:str=Field(min_length=1,max_length=128)
    result_account_id:str=Field(min_length=1,max_length=128)
    destinations:list[Destination]=Field(min_length=1,max_length=30)
class Disposal(Common):
    kind:Literal['disposal']
    movement_id:str=Field(min_length=1,max_length=128)
    acquisition_entry_id:str=Field(min_length=1,max_length=128)
    accumulated_account_id:str=Field(min_length=1,max_length=128)
    nbv_account_id:str=Field(min_length=1,max_length=128)
    confirm_exclusive_accounts:StrictBool=False
    confirm_full_month:StrictBool=False
    confirm_proceeds_ex_tax:StrictBool=False
class PartialDisposal(Disposal):
    kind:Literal['partial_disposal']
    disposed_depreciation:str=Field(min_length=1,max_length=32)
    allocation_reference:str=Field(min_length=1,max_length=500)
    confirm_remaining_register_review:StrictBool=False
Request=Annotated[Allocation|Disposal|PartialDisposal,Field(discriminator='kind')]

def operation_family(kind):
    return 'disposal' if kind in ('disposal','partial_disposal') else kind
ADAPTER=TypeAdapter(Request)
class Create(l.StrictModel):
    request:Request
    preview_sha256:str=Field(pattern=r'^[a-f0-9]{64}$')

def account(rec,cid,aid):return l.row(l.ACCOUNT,rec,aid,cid)
def net(rows,aid):return sum((l.amount(l.val(x,'debit'))-l.amount(l.val(x,'credit')) for x in rows if l.val(x,'account_id')==aid),l.ZERO)
def reversed_ids(entries):return {e['ledger_reversal_of'] for e in entries.values() if e.get('ledger_reversal_of')}
def posted(rec,cid,eid,year,entries,lines):
    e=entries.get(eid)
    if not e or e['company']!=cid or e['year']!=year or e['status']!='approved' or e.get('ledger_reversal_of') or eid in reversed_ids(entries):l.fail('Ecriture source approuvee, non contrepassée, du meme exercice requise.')
    l.validate_entry(rec,e,lines[eid]);return e

def exclusive(rec,cid,year,account_ids,allowed):
    allowed={x for x in allowed if x is not None}
    # Check every active line, including historical or orphan lines and pending entries.
    for code,r in rec.values():
        if code==l.LINE and l.active(r) and r.get('company')==cid and r.get('year')==year and l.val(r,'account_id') in account_ids and l.val(r,'entry_id') not in allowed:
            l.fail('Autre mouvement actif sur un compte source : rapprochement manuel requis.',409)

def plan(rec,cid,b,exclude=None):
    if not b.confirm_validated or not b.confirm_no_duplicate or not l.text(b.evidence_reference,500) or not l.text(b.piece_reference,120) or not l.text(b.entry_number,80):l.fail('Decision/justificatifs valides et controle des doublons requis.')
    dt=l.iso(b.accounting_date)
    if not dt:l.fail('Date invalide.')
    j=l.row(l.JOURNAL,rec,b.journal_id,cid)
    if l.val(j,'journal_type')!='general':l.fail('Journal OD requis.')
    profile,pm=require_general_model(rec,cid,b.year_id,dt,dt,required=True)
    es,ls=l.group(rec);rows=[];deps=[]
    def line(aid,n,label):
        if n:rows.append(l.EntryLine(account_id=aid,label=label,debit=l.fmt(max(n,l.ZERO)),credit=l.fmt(max(-n,l.ZERO))))
    if b.kind=='allocation':
        opening=posted(rec,cid,b.opening_entry_id,b.year_id,es,ls);m=opening.get(co.MARK)
        if not isinstance(m,dict) or m.get('kind')!='opening' or dt<l.iso(l.val(opening,'accounting_date')):l.fail('RAN serveur approuve requis avant affectation.')
        snap=l.row(co.SNAP,rec,m['source_id'],cid);prior=snap['year'];ac.verify_receipts(rec)
        locks=ac.locks(rec,cid,prior)
        if len(locks)!=1 or locks[0]['snapshot_id']!=snap['id']:l.fail('Balance annuelle source attestee RC31.3 requise.')
        src=account(rec,cid,b.result_account_id);code=l.val(src,'code');ref=[r for k,r in rec.values() if k==co.BAL and l.active(r) and l.val(r,'snapshot_id')==snap['id']];amounts,issues=s.check_balance(ref)
        result_ids=[aid for aid,ns in amounts.items() if str(l.val(account(rec,cid,aid),'code') or '').startswith(('1191','1199')) and ns[4]!=ns[5]]
        if issues or result_ids!=[src['id']] or not isinstance(code,str) or not code.startswith(('1191','1199')):l.fail('Un seul resultat net non nul de exercice precedent requis.')
        n=amounts[src['id']][4]-amounts[src['id']][5]
        if n!=net(ls[opening['id']],src['id']) or (n<0)!=code.startswith('1191'):l.fail('Solde RAN du resultat incompatible avec la balance attestee.')
        exclusive(rec,cid,b.year_id,{src['id']},{opening['id'],exclude})
        key=prior;label='Affectation du resultat - '+str(prior)[:80];line(src['id'],-n,label)
        seen=set();total=l.ZERO;allowed=PROFIT if n<0 else LOSS
        for x in b.destinations:
            a=account(rec,cid,x.account_id);v=l.amount(x.amount)
            if x.account_id in seen or not str(l.val(a,'code') or '').startswith(allowed) or v<=0:l.fail('Compte destination ou montant invalide/duplique.')
            seen.add(x.account_id);total+=v;line(a['id'],-v if n<0 else v,label)
        if total!=abs(n):l.fail('La repartition doit solder exactement le resultat reporte.')
        deps=[opening['id']];source={'annual_lock':locks[0],'opening':opening,'lines':sorted(ls[opening['id']],key=lambda r:r['id'])};summary={'result':l.fmt(-n),'allocated':l.fmt(total),'source_year':prior,'dividends_gross_only':True}
    else:
        if not (b.confirm_exclusive_accounts and b.confirm_full_month and b.confirm_proceeds_ex_tax):l.fail('Confirmer comptes exclusifs, amortissements mensuels et prix HT documente.')
        mov=l.row(ar.MOVEMENT,rec,b.movement_id,cid,b.year_id);asset=l.row(ar.ASSET,rec,l.val(mov,'asset_id'),cid)
        ms=ar.movements(rec,cid)[asset['id']]
        if mov['status']!='approved' or l.val(mov,'movement_type')!='disposal' or l.val(mov,'movement_date')!=b.accounting_date or l.val(mov,'period_id')!=b.period_id or len(ms)!=1 or not l.text(l.val(mov,'reason'),2000):l.fail('Une seule cession approuvee, date/periode et justificatif concordants requis.')
        duplicates=sum(k==ar.ASSET and l.active(r) and r['company']==cid and (l.val(r,'asset_code')==l.val(asset,'asset_code') or l.val(r,'account_id')==l.val(asset,'account_id')) for k,r in rec.values())!=1
        info,sched=ar.inspect_asset(rec,cid,asset,[],duplicates)
        if not info['proposal_eligible']:l.fail('Immobilisation non eligible : '+ '; '.join(info['issues']+info['proposal_blockers']))
        gross=l.amount(info['cost']);proceeds=l.amount(l.val(mov,'sale_proceeds'))
        partial=b.kind=='partial_disposal'
        removed_gross=l.amount(l.val(mov,'amount'))
        if partial:
            if not (0<removed_gross<gross):l.fail('La cession partielle exige un brut sorti strictement compris entre zero et le brut total.')
            if not b.confirm_remaining_register_review or not l.text(b.allocation_reference,500):l.fail('Ventilation documentee des amortissements et revue manuelle du registre restant requises.')
            if l.amount(info['residual'])!=0:l.fail('Valeur residuelle non nulle : ventilation manuelle requise.')
        elif removed_gross!=gross:l.fail('Le montant du mouvement doit representer la valeur brute totale.')
        fy=l.row(l.FY,rec,b.year_id,cid);start=l.iso(l.val(fy,'start_date'));end=l.iso(l.val(fy,'end_date'));ad=l.iso(info['acquisition_date']);commission=l.iso(info['commissioning_date'])
        from calendar import monthrange
        if not all((start,end,ad,commission)) or not start<=ad<=commission<=dt<=end or dt.day!=monthrange(dt.year,dt.month)[1]:l.fail('Cas limite : acquisition et sortie dans le meme exercice, en fin de mois.')
        aid=l.val(asset,'account_id');acc=account(rec,cid,b.accumulated_account_id);nb=account(rec,cid,b.nbv_account_id);suffix=info['account_code'][1]
        if not str(l.val(acc,'code') or '').startswith('28'+suffix) or not str(l.val(nb,'code') or '').startswith('651'+suffix):l.fail('Comptes amortissements et VNA incompatibles.')
        orig=posted(rec,cid,b.acquisition_entry_id,b.year_id,es,ls)
        if l.iso(l.val(orig,'accounting_date'))!=ad or l.context(rec,orig)[1] or net(ls[orig['id']],aid)!=gross or len([r for r in ls[orig['id']] if l.val(r,'account_id')==aid])!=1 or any(l.val(r,'account_id')==acc['id'] for r in ls[orig['id']]):l.fail('Acquisition approuvee a la date et valeur brute exactes requise.')
        deps=[orig['id']];required={x['month']:x for x in sched if l.iso(x['end'])<=dt and l.amount(x['amount'])>0};seen=set();accum=l.ZERO
        for e in es.values():
            m=e.get(ar.MARK)
            if e['company']!=cid or not isinstance(m,dict) or m.get('asset_id')!=asset['id']:continue
            month=m.get('month');expected=required.get(month)
            if not expected or month in seen:l.fail('Dotation hors perimetre ou dupliquee.')
            posted(rec,cid,e['id'],b.year_id,es,ls);v=l.amount(expected['amount'])
            if l.val(e,'accounting_date')!=expected['end'] or net(ls[e['id']],acc['id'])!=-v or len([x for x in ls[e['id']] if l.val(x,'account_id')==acc['id']])!=1:l.fail('Dotation incompatible avec la convention et le compte cumule.')
            seen.add(month);accum+=v;deps.append(e['id'])
        if seen!=set(required):l.fail('Dotations mensuelles manquantes : rapprocher avant la cession.')
        exclusive(rec,cid,b.year_id,{aid,acc['id']},set(deps)|{exclude})
        if accum>gross:l.fail('Amortissement superieur au brut.')
        removed_accum=accum
        if partial:
            # Do not infer a pro-rata allocation: use the documented component.
            removed_accum=l.amount(b.disposed_depreciation)
            if removed_accum>min(accum,removed_gross) or accum-removed_accum>gross-removed_gross:
                l.fail('Ventilation impossible : amortissements sortis ou restants superieurs au brut correspondant.')
            if any(l.val(r,axis) for i in deps for r in ls[i] for axis in l.AXES):
                l.fail('Sources avec axes analytiques : ventilation manuelle requise pour la sortie partielle.')
        key=asset['id'];label=('Sortie partielle immobilisation - ' if partial else 'Sortie immobilisation - ')+info['code'][:80];vna=removed_gross-removed_accum
        line(acc['id'],removed_accum,label);line(nb['id'],vna,label);line(aid,-removed_gross,label)
        source={'asset':asset,'movement':mov,'entries':[(es[i],sorted(ls[i],key=lambda r:r['id'])) for i in sorted(deps)]};summary={'gross':l.fmt(removed_gross),'depreciation':l.fmt(removed_accum),'nbv':l.fmt(vna),'documentary_proceeds_ex_tax':l.fmt(proceeds),'documentary_difference_before_cost_tax':l.fmt(proceeds-vna),'sale_entry_included':False}
        if partial:
            summary.update({'original_gross':l.fmt(gross),'original_accumulated':l.fmt(accum),'remaining_gross':l.fmt(gross-removed_gross),'remaining_depreciation':l.fmt(accum-removed_accum),'remaining_nbv':l.fmt(gross-removed_gross-accum+removed_accum),'allocation_reference':b.allocation_reference,'remaining_schedule_requires_manual_review':True})
    if any(e['id']!=exclude and e['company']==cid and isinstance(e.get(MARK),dict) and (operation_family(e[MARK].get('kind')),e[MARK].get('source_key'))==(operation_family(b.kind),key) for e in es.values()):l.fail('Une proposition active existe deja pour cette source.',409)
    body=l.EntryInput(revision=b.revision,year_id=b.year_id,period_id=b.period_id,journal_id=b.journal_id,accounting_date=b.accounting_date,entry_number=b.entry_number,piece_reference=b.piece_reference,label=label,lines=rows)
    fake={'rows':{}};e=l.build_entry(fake,rec,cid,body);l.validate_entry({**rec,**c.record_map(fake)},e,fake['rows'][l.LINE],True)
    proof={'schema':ENGINE,'kind':b.kind,'source_key':key,'dependencies':sorted(deps),'source_sha256':s.digest(source),'profile_id':profile['id'],'profile_sha256':pm['sha256'],'configuration':b.model_dump(exclude={'revision'}),'summary':summary};proof['sha256']=s.digest(proof)
    return body,proof

def guard(previous,records,operation=None):
    target,act=operation or (None,None);counts=Counter();es,ls=l.group(records);rev=reversed_ids(es)
    for rid,(code,r) in records.items():
        old=previous.get(rid,('',{}))[1];m=r.get(MARK)
        if MARK in old and old[MARK]!=m:l.fail('Provenance RC31.8 immuable.')
        if MARK not in r:continue
        if code!=l.ENTRY or not l.managed(r) or not isinstance(m,dict) or m.get('schema')!=ENGINE or m.get('sha256')!=s.digest({k:v for k,v in m.items() if k!='sha256'}):l.fail('Provenance RC31.8 invalide.')
        if MARK not in old and (rid!=target or act!='create_year_end_proposal'):l.fail('Utiliser le moteur de fin exercice.',403)
        try:b=ADAPTER.validate_python({'revision':0,**m['configuration']})
        except (ValueError,TypeError,KeyError):l.fail('Configuration RC31.8 invalide.')
        if l.active(r):
            counts[(r['company'],operation_family(m['kind']),m['source_key'])]+=1
            if not m.get('dependencies') or any(x not in es or es[x]['company']!=r['company'] or es[x]['status']!='approved' or x in rev for x in m['dependencies']):l.fail('Source RC31.8 non disponible ou contrepassée.',409)
        if rid==target and act=='edit':l.fail('Retirer et regenerer la proposition.')
        if rid==target and act in ('create_year_end_proposal','submit','review','approve'):
            body,expected=plan(records,r['company'],b,rid)
            if expected!=m:l.fail('Source modifiee : recalculer la proposition.',409)
            if any(l.val(r,k)!=getattr(body,k) for k in ('period_id','journal_id','accounting_date','entry_number','piece_reference','label','piece_date')):l.fail('En-tete RC31.8 incoherent.')
            want=[x.model_dump() for x in body.lines]
            for x in want:x['debit']=l.fmt(l.amount(x['debit']));x['credit']=l.fmt(l.amount(x['credit']))
            if [{k:(l.val(x,k) or "") if k in l.AXES else l.val(x,k) for k in want[0]} for x in sorted(ls[rid],key=lambda x:l.val(x,'line_number'))]!=want:l.fail('Lignes RC31.8 incoherentes.')
    if any(v>1 for v in counts.values()):l.fail('Doublon RC31.8.')
    if any(MARK in r and rid not in records for rid,(code,r) in previous.items()):l.fail('Suppression physique RC31.8 interdite.')

@router.get('/workspaces/{wid}/year-end-operations')
def options(wid:str,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        sp,role=c.indexed_read(conn,wid,user);rec=c.record_map(json.loads(sp['state']));cid=sp['company_id'];es,ls=l.group(rec);refs=l.report(rec,cid,limit=1)
        items=lambda typ,ks:[{'id':r['id'],'year_id':r['year'],'status':r['status'],**{k:l.val(r,k) for k in ks}} for code,r in rec.values() if code==typ and l.active(r) and r['company']==cid]
        entries=[{'id':e['id'],'year_id':e['year'],'number':l.val(e,'entry_number'),'date':l.val(e,'accounting_date'),'opening':isinstance(e.get(co.MARK),dict) and e[co.MARK].get('kind')=='opening'} for e in es.values() if e['company']==cid and e['status']=='approved' and e['id'] not in reversed_ids(es) and not e.get('ledger_reversal_of')]
        return {'revision':sp['revision'],'role':role,'years':items(l.FY,['label','start_date','end_date','closed']),'periods':items(l.PERIOD,['label','start_date','end_date','closed']),'accounts':refs['accounts'],'journals':refs['journals'],'entries':entries,'movements':[x for x in items(ar.MOVEMENT,['asset_id','movement_type','movement_date','period_id','amount','sale_proceeds']) if x['status']=='approved' and x['movement_type']=='disposal'],'proposals':[{'id':e['id'],'number':l.val(e,'entry_number'),'status':e['status'],'kind':e[MARK]['kind'],'summary':e[MARK]['summary']} for e in es.values() if e['company']==cid and MARK in e]}

def execute(wid,b,user,request,preview_hash=None):
    with c.engine().begin() as conn:
        sp,role,state,rec=l.locked(conn,wid,user,b.revision,request=request);c.indexed_read(conn,wid,user);body,proof=plan(rec,sp['company_id'],b);h=s.digest({'revision':b.revision,'proof':proof})
        if preview_hash is None:return {'entry':body.model_dump(),'proof':proof,'preview_sha256':h,'official_posting':False}
        if preview_hash!=h:l.fail('Previsualisation obsolete ou modifiee.',409)
        e=l.build_entry(state,rec,sp['company_id'],body);e[MARK]=proof
        return {'id':e['id'],'revision':l.commit(conn,sp,role,user,state,e['id'],'create_year_end_proposal'),'status':'draft','official_posting':False}
@router.post('/workspaces/{wid}/year-end-operations/preview',dependencies=[Depends(c.write_guard)])
def preview(wid:str,b:Request,request: HttpRequest, user=Depends(c.require_user)):return execute(wid,b,user,request)
@router.post('/workspaces/{wid}/year-end-operations/proposals',dependencies=[Depends(c.write_guard)])
def create(wid:str,b:Create,request: HttpRequest, user=Depends(c.require_user)):return execute(wid,b.request,user,request,b.preview_sha256)
