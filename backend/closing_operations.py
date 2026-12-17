"""RC27.5: documented accounting adjustments and post-close opening drafts.
No automatic result allocation, period closure, tax calculation or Sage posting.
"""
from collections import Counter
from datetime import timedelta
from decimal import Decimal
from typing import Literal
import json,re
from fastapi import APIRouter,Depends, Request as HttpRequest
from pydantic import Field,StrictInt
from . import collaboration as c, accounting_ledger as l, statement_builder as s
from .closing_review import receipt as closing_receipt

router=APIRouter(prefix='/api/collab',tags=['closing-operations'])
MARK='rc275_closing_proposal'; ENGINE='diavifin.closing-operations.rc275.v1'
ADJ='accounting.adjustment'; SNAP='accounting.balance_snapshot'; BAL='accounting.balance_line'
KINDS={'accrual':'Charges / produits a rattacher','deferral':'Charges / produits constates avance','provision':'Dotation / provision','release':'Reprise / regularisation','other':'Autre regularisation documentee'}

class Request(l.StrictModel):
    revision:StrictInt=Field(ge=0,le=2147483646)
    kind:Literal['adjustment','opening']
    source_id:str=Field(min_length=1,max_length=128)
    year_id:str=Field(min_length=1,max_length=128)
    period_id:str=Field(min_length=1,max_length=128)
    journal_id:str=Field(min_length=1,max_length=128)
    accounting_date:str=Field(pattern=r'^\d{4}-\d{2}-\d{2}$')
    entry_number:str=Field(min_length=1,max_length=80)
    piece_reference:str=Field(min_length=1,max_length=120)
    convention_reference:str=Field(min_length=1,max_length=500)
    adjustment_type:Literal['accrual','deferral','provision','release','other']|None=None
    counterpart_account_id:str|None=Field(default=None,max_length=128)
    confirm_documented:bool=False
    confirm_no_sage_duplicate:bool=False
    confirm_postclosing:bool=False
class Create(Request):preview_sha256:str=Field(pattern=r'^[0-9a-f]{64}$')

def signed(v):
    n=l.d(v)
    if n is None:l.fail('Montant signe non documente.')
    l.amount(str(abs(n)))
    return n

def state_from(rec):
    rows={}
    for code,r in rec.values():rows.setdefault(code,[]).append(r)
    return {'rows':rows}

def active_proposals(rec,cid):
    return [e for e in l.group(rec)[0].values() if e.get('company')==cid and isinstance(e.get(MARK),dict)]

def plan(rec,cid,req,exclude_entry=None):
    if not req.confirm_documented or not req.confirm_no_sage_duplicate or not l.text(req.convention_reference,500):l.fail('Justifier la convention et confirmer le controle des doublons Sage.')
    if not l.text(req.piece_reference,120) or not l.text(req.entry_number,80):l.fail('Numero et piece justificative obligatoires.')
    fy=l.row(l.FY,rec,req.year_id,cid);period=l.row(l.PERIOD,rec,req.period_id,cid,req.year_id);journal=l.row(l.JOURNAL,rec,req.journal_id,cid)
    proposals=[e for e in active_proposals(rec,cid) if e['id']!=exclude_entry]
    lines=[]
    def line(aid,net,label):
        n=l.amount(str(abs(net)))
        if n:lines.append(l.EntryLine(account_id=aid,label=label,debit=l.fmt(n if net>0 else l.ZERO),credit=l.fmt(n if net<0 else l.ZERO)))
    if req.kind=='adjustment':
        if req.confirm_postclosing or req.adjustment_type not in KINDS or not req.counterpart_account_id:l.fail('Selectionner la nature et la contrepartie de regularisation.')
        src=l.row(ADJ,rec,req.source_id,cid,req.year_id)
        if src['status']!='approved' or l.val(src,'period_id')!=req.period_id:l.fail('Ajustement approuve de la meme periode requis.')
        # Financial/valuation adjustments are NOT automatically accounting entries.
        if l.val(src,'method')!='comptable_debit_positif' or not l.text(l.val(src,'reason'),1000):l.fail('Identifier explicitement le retraitement comptable par la methode comptable_debit_positif et motiver le calcul.')
        if l.val(journal,'journal_type')!='general':l.fail('Journal OD requis.')
        orig=signed(l.val(src,'original_amount'));target=signed(l.val(src,'adjusted_amount'));delta=target-orig
        if not delta:l.fail('Ajustement nul.')
        l.amount(str(abs(delta)))
        if l.val(src,'delta') not in (None,'') and signed(l.val(src,'delta'))!=delta:l.fail('Delta source incompatible avec les montants documentes.')
        account=l.row(l.ACCOUNT,rec,l.val(src,'account_id'),cid);other=l.row(l.ACCOUNT,rec,req.counterpart_account_id,cid)
        if account['id']==other['id']:l.fail('Contrepartie distincte obligatoire.')
        if any(e[MARK]['kind']=='adjustment' and e[MARK]['source_id']==src['id'] for e in proposals):l.fail('Une proposition active existe deja pour cet ajustement.',409)
        label='Regularisation : '+KINDS[req.adjustment_type]
        line(account['id'],delta,label);line(other['id'],-delta,label)
        evidence={'adjustment':src,'accounts':[account,other]}
    else:
        if req.adjustment_type is not None or req.counterpart_account_id is not None or not req.confirm_postclosing:l.fail('Confirmer une balance annuelle APRES cloture, apres affectations eventuelles documentees.')
        if l.val(journal,'journal_type')!='opening' or l.val(journal,'code')!='AN':l.fail('Journal AN requis.')
        # Require an independent source: never use the RC27.4 pre-closing frozen balance.
        st=state_from(rec);snap,co,prior,p,start,end,ys,ye,cur,rows,accounts=s.context(st,req.source_id)
        from .annual_close import locks
        locked_year=locks(rec,cid,prior['id'])
        if locked_year and locked_year[0]['snapshot_id']!=snap['id']:l.fail('Utiliser la balance attestee par le verrou annuel RC31.3.')
        if co['id']!=cid or cur!='MAD' or prior['id']==fy['id'] or start!=ys or end!=ye or (not locked_year and (not l.truth(l.val(prior,'closed')) or not l.truth(l.val(p,'closed')))) or end+timedelta(days=1)!=l.iso(l.val(fy,'start_date')) or req.accounting_date!=str(l.iso(l.val(fy,'start_date'))):l.fail('Balance annuelle de exercice precedent ferme, periode fermee et premier jour du nouvel exercice requis.')
        if snap['status']!='approved' or any(r['status']!='approved' for r in rows):l.fail('Balance postcloture et lignes a faire approuver.')
        if any(code=='imports.batch' and (m:=closing_receipt(r)) and m['snapshot_id']==snap['id'] for code,r in rec.values()):l.fail('Une balance RC27.4 avant cloture ne peut servir aux RAN.')
        amounts,issues=s.check_balance(rows)
        if issues:l.fail('Balance source incoherente ou desequilibree.')
        if any(e[MARK]['kind']=='opening' and e['year']==fy['id'] for e in proposals):l.fail('Une proposition RAN active existe deja pour cet exercice.',409)
        for rid,(code,e) in rec.items():
            if code==l.LINE and l.active(e) and e.get('company')==cid and e.get('year')==fy['id']:
                parent=rec.get(l.val(e,'entry_id'))
                if not parent or parent[0]!=l.ENTRY or not l.active(parent[1]):l.fail('Ligne historique orpheline : rapprochement manuel requis.',409)
            if code!=l.ENTRY or not l.active(e) or e.get('company')!=cid or e.get('year')!=fy['id'] or rid==exclude_entry:continue
            j=rec.get(l.val(e,'journal_id'));dt=l.iso(l.val(e,'accounting_date'))
            if not j or j[0]!=l.JOURNAL or not dt or l.val(j[1],'journal_type')=='opening' or l.val(j[1],'code') in ('AN','RAN'):
                l.fail('Ecriture ouverture ou historique non identifiable deja present : rapprochement manuel requis.',409)
        label='A-nouveaux proposes - '+str(l.val(prior,'label') or prior['id'])[:80]
        for aid,ns in sorted(amounts.items(),key=lambda x:l.val(accounts[x[0]],'code')):
            code=l.val(accounts[aid],'code');net=ns[4]-ns[5]
            if not re.fullmatch('[1-8][0-9]{3,15}',code):l.fail('Compte source hors perimetre du journal controle.')
            if code[0] in '678' and net:l.fail('Comptes de resultat non soldes : cloture et affectation a documenter.')
            if code[0] in '12345':line(aid,net,label)
        if not 2<=len(lines)<=200:l.fail('RAN vide ou trop volumineux (200 lignes maximum ; reprise manuelle controlee).')
        evidence={'snapshot':snap,'prior':prior,'period':p,'balance':rows,'accounts':sorted(accounts.values(),key=lambda x:x['id'])}
    body=l.EntryInput(revision=req.revision,year_id=req.year_id,period_id=req.period_id,journal_id=req.journal_id,accounting_date=req.accounting_date,entry_number=req.entry_number,piece_reference=req.piece_reference,label=label,lines=lines)
    fake={'rows':{}};e=l.build_entry(fake,rec,cid,body);l.validate_entry({**rec,**c.record_map(fake)},e,fake['rows'][l.LINE],True)
    proof={'schema':ENGINE,'kind':req.kind,'source_id':req.source_id,'source_sha256':s.digest(evidence),'configuration':req.model_dump(exclude={'revision','preview_sha256'})};proof['sha256']=s.digest(proof)
    return body,proof

def guard(previous,records,operation=None):
    target,act=operation or (None,None);counts=Counter();groups=None
    for rid,(code,r) in records.items():
        prior=previous.get(rid,('',{}))[1];m=r.get(MARK)
        if MARK in prior and prior[MARK]!=m:l.fail('Provenance de regularisation/RAN immuable.')
        if MARK not in r:continue
        if code!=l.ENTRY or not l.managed(r) or not isinstance(m,dict) or m.get('schema')!=ENGINE or m.get('kind') not in ('adjustment','opening') or not isinstance(m.get('source_id'),str) or m.get('sha256')!=s.digest({k:v for k,v in m.items() if k!='sha256'}):l.fail('Provenance RC27.5 invalide.')
        if MARK not in prior and (rid!=target or act!='create_closing_proposal'):l.fail('Utiliser le moteur de regularisation serveur.')
        if l.active(r):counts[(r['company'],m['kind'],m['source_id'] if m['kind']=='adjustment' else r['year'])]+=1
        if rid==target and act=='edit':l.fail('Retirer puis regenerer le brouillon.')
        if rid==target and act in ('create_closing_proposal','submit','review','approve'):
            try:req=Request(revision=0,**m['configuration'])
            except (ValueError,TypeError,KeyError):l.fail('Configuration RC27.5 invalide.')
            body,expected=plan(records,r['company'],req,rid)
            if expected!=m:l.fail('Source modifiee : retirer et regenerer.')
            if any(l.val(r,k)!=getattr(body,k) for k in ('period_id','journal_id','accounting_date','entry_number','piece_reference','label','piece_date')):l.fail('En-tete RC27.5 incoherent.')
            if groups is None:groups=l.group(records)[1]
            ls=sorted(groups[rid],key=lambda x:l.val(x,'line_number'));want=[x.model_dump() for x in body.lines]
            for x in want:x['debit']=l.fmt(l.amount(x['debit']));x['credit']=l.fmt(l.amount(x['credit']))
            if [{k:(l.val(x,k) or "") if k in l.AXES else l.val(x,k) for k in want[0]} for x in ls]!=want:l.fail('Lignes RC27.5 incoherentes.')
    if any(n>1 for n in counts.values()):l.fail('Doublon de proposition RC27.5.')
    # A full RAN proposal reserves the opening scope, including against later manual entries.
    openings={(e['company'],e['year']):e['id'] for e in l.group(records)[0].values() if isinstance(e.get(MARK),dict) and e[MARK].get('kind')=='opening'}
    for rid,(code,e) in records.items():
        owner=openings.get((e.get('company'),e.get('year')))
        if code!=l.ENTRY or not owner or not l.active(e) or rid==owner:continue
        j=records.get(l.val(e,'journal_id'));dt=l.iso(l.val(e,'accounting_date'))
        if not j or j[0]!=l.JOURNAL or not dt or l.val(j[1],'journal_type')=='opening' or l.val(j[1],'code') in ('AN','RAN'):
            l.fail('Une proposition RAN complete reserve deja le perimetre des ouvertures.')
    for rid,(code,r) in previous.items():
        if MARK in r and rid not in records:l.fail('Suppression physique de la provenance interdite.')

def annex(state,cid,current_id,previous_id=None):
    # Working paper only: compare closing net account balances, not cash flow classification.
    a=s.context(state,current_id);b=s.context(state,previous_id) if previous_id else None
    if a[1]['id']!=cid or (b and (b[1]['id']!=cid or b[8]!=a[8] or b[5]+timedelta(days=1)!=a[4] or b[4]!=b[6] or b[5]!=b[7] or a[4]!=a[6] or a[5]!=a[7])):l.fail('Comparaison : deux exercices annuels consecutifs, meme societe et devise.')
    x,errs=s.check_balance(a[9]);y,prev_err=s.check_balance(b[9]) if b else ({},[])
    rows=[]
    for aid in sorted(set(a[10])|(set(b[10]) if b else set()),key=lambda i:l.val((a[10].get(i) or b[10][i]),'code')):
        ac=a[10].get(aid) or b[10][aid];code=l.val(ac,'code')
        if code[0] not in '12345':continue
        curr=x[aid][4]-x[aid][5] if aid in x else None;prev=y[aid][4]-y[aid][5] if aid in y else None
        rows.append({'account':code,'current':s.fmt(curr),'previous':s.fmt(prev),'variation':s.fmt(curr-prev) if curr is not None and prev is not None and not errs and not prev_err else None})
    def source(ctx):
        if not ctx:return None
        return {'snapshot_id':ctx[0]['id'],'period_id':ctx[3]['id'],'start':str(ctx[4]),'end':str(ctx[5]),'approved':ctx[0]['status']=='approved' and all(r['status']=='approved' for r in ctx[9]),'sha256':s.digest([ctx[0],ctx[1],ctx[2],ctx[3],ctx[9],sorted(ctx[10].values(),key=lambda r:r['id'])])}
    current,previous=source(a),source(b)
    return {'current':current_id,'previous':previous_id,'currency':a[8],'current_source':current,'previous_source':previous,'rows':rows,'issues':errs+prev_err,'approved':current['approved'] and (not previous or previous['approved']), 'note':'Papier de travail : variations nettes par compte, signe debit positif. Pas un tableau de financement, pas de flux de tresorerie. Reclassements, mouvements non monetaires et ETIC a documenter.'}

@router.get('/workspaces/{wid}/closing-operations')
def options(wid:str,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        sp,role=c.indexed_read(conn,wid,user);rec=c.record_map(json.loads(sp['state']));cid=sp['company_id'];refs=l.report(rec,cid,limit=1)
        items=lambda typ,ks:[{'id':r['id'],'year_id':r.get('year'),'status':r['status'],**{k:l.val(r,k) for k in ks}} for code,r in rec.values() if code==typ and l.active(r) and r.get('company')==cid]
        return {'revision':sp['revision'],'role':role,'adjustments':items(ADJ,['period_id','account_id','original_amount','adjusted_amount','reason','method']),'balances':items(SNAP,['period_id','label']),'years':items(l.FY,['label','start_date','end_date','closed']),'periods':items(l.PERIOD,['label','start_date','end_date','closed']),'accounts':refs['accounts'],'journals':refs['journals'],'proposals':[{'id':e['id'],'status':e['status'],'kind':e[MARK]['kind'],'source_id':e[MARK]['source_id'],'entry_number':l.val(e,'entry_number')} for e in active_proposals(rec,cid)]}

@router.get('/workspaces/{wid}/closing-operations/annex')
def annex_api(wid:str,current_id:str,previous_id:str|None=None,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        sp,_=c.indexed_read(conn,wid,user);return annex(json.loads(sp['state']),sp['company_id'],current_id,previous_id)

def preview_or_create(wid,req,user,request,create=False):
    with c.engine().begin() as conn:
        sp,role,state,rec=l.locked(conn,wid,user,req.revision,request=request);cid=sp['company_id'];body,proof=plan(rec,cid,req)
        if not create:return {'entry':body.model_dump(),'proof':proof,'official_posting':False}
        if req.preview_sha256!=proof['sha256']:l.fail('Previsualisation obsolete ou modifiee.',409)
        e=l.build_entry(state,rec,cid,body);e[MARK]=proof
        return {'id':e['id'],'revision':l.commit(conn,sp,role,user,state,e['id'],'create_closing_proposal'),'status':'draft','official_posting':False}

@router.post('/workspaces/{wid}/closing-operations/preview',dependencies=[Depends(c.write_guard)])
def preview(wid:str,req:Request,request: HttpRequest, user=Depends(c.require_user)):return preview_or_create(wid,req,user,request)
@router.post('/workspaces/{wid}/closing-operations/proposals',dependencies=[Depends(c.write_guard)])
def create(wid:str,req:Create,request: HttpRequest, user=Depends(c.require_user)):return preview_or_create(wid,req,user,request,True)
