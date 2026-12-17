"""RC27.1: deterministic proposals from approved saved business records.
No fiscal-rate inference, no Sage writes, no automatic approval.
"""
from datetime import date
from collections import Counter, defaultdict
from hashlib import sha256
import json
from typing import Literal
from fastapi import APIRouter, Depends, Request as HttpRequest
from pydantic import Field
from . import collaboration as c, accounting_ledger as l, business_cycle as b

router=APIRouter(prefix='/api/collab',tags=['accounting-proposals'])
MARK='rc27_proposal'
VERSION='rc27.1'

class Request(l.StrictModel):
    revision:l.StrictInt=Field(ge=0,le=2147483646)
    source_id:str=Field(min_length=1,max_length=128)
    source_kind:Literal['invoice','payment']
    journal_id:str=Field(min_length=1,max_length=128)
    period_id:str=Field(min_length=1,max_length=128)
    entry_number:str=Field(min_length=1,max_length=80)
    party_account_id:str=Field(min_length=1,max_length=128)
    base_account_id:str=Field(default='',max_length=128)
    tax_account_id:str=Field(default='',max_length=128)
    payment_purpose:Literal['settlement','advance']='settlement'
    confirm_single_base:bool=False
    confirm_no_duplicate:bool=False

class Create(Request):
    preview_sha256:str=Field(pattern='^[0-9a-f]{64}$')

def canonical(x):return json.dumps(x,ensure_ascii=False,sort_keys=True,separators=(',',':'))
def digest(x):return sha256(canonical(x).encode()).hexdigest()

def sources(rec,cid):
    result,_,_=b.analyze(rec,date.max)
    return {('invoice',r['id']):r for r in result['invoices'] if r['eligible'] and r['currency']=='MAD' and rec[r['id']][1].get('company')==cid}|{('payment',r['id']):r for r in result['payments'] if r['eligible'] and r['currency']=='MAD' and rec[r['id']][1].get('company')==cid}

def plan(rec,cid,req):
    if not req.confirm_no_duplicate:l.fail('Confirmer la vérification des doublons avec Sage et DIAVIFIN.')
    x=sources(rec,cid).get((req.source_kind,req.source_id))
    if not x:l.fail('Pièce absente, incomplète, non approuvée ou hors MAD.')
    source=rec[req.source_id][1];v=source['values'];year=source['year'];party=l.row(b.PARTY,rec,x['party_id'],cid)
    if not l.text(party['values'].get('code'),120):l.fail('Code auxiliaire du tiers requis.')
    from .party_account_links import allowed_ids
    party_accounts=allowed_ids(rec,cid,party)
    account_codes={};evidence={'source':source,'party':party,'children':[]}
    def ac(aid,prefixes):
        a=l.row(l.ACCOUNT,rec,aid,cid);code=l.val(a,'code')
        if not isinstance(code,str) or not code.startswith(prefixes):l.fail('Compte incompatible avec le rôle comptable indicatif ; vérifier le plan applicable.')
        account_codes[aid]=code;return aid
    def line(aid,amt,debit,aux=''):
        return l.EntryLine(account_id=aid,label=label,debit=l.fmt(amt if debit else l.ZERO),credit=l.fmt(l.ZERO if debit else amt),auxiliary_code=aux)
    j=l.row(l.JOURNAL,rec,req.journal_id,cid);rows=[];aux=party['values']['code']
    if req.source_kind=='invoice':
        if not req.confirm_single_base:l.fail('Confirmer que le HT peut être imputé sur un seul compte ; sinon utiliser la saisie multiligne.')
        if req.payment_purpose!='settlement':l.fail('Le choix avance est réservé aux règlements.')
        sale=x['direction']=='sale';credit_note=x['kind']=='credit_note';base=l.amount(x['net']);tax=l.amount(x['tax']);total=l.amount(x['gross'])
        if base<=0 or base+tax!=total:l.fail('Montants de facture non compatibles avec la saisie au centime.')
        pa=ac(req.party_account_id,('3421',) if sale else ('4411',))
        if party['values'].get('account_id') and pa not in party_accounts:l.fail('Compte différent du compte auxiliaire paramétré sur le tiers.')
        ba=ac(req.base_account_id,('7',) if sale else ('2','3','6'))
        if req.period_id!=v.get('period_id'):l.fail('La période doit correspondre à la facture.')
        if l.val(j,'journal_type')!=('sale' if sale else 'purchase'):l.fail('Journal incompatible avec la facture.')
        when=x['date'];piece=x['number'];label=('Avoir ' if credit_note else 'Facture ')+piece
        rows=[line(pa,total,sale!=credit_note,aux),line(ba,base,sale==credit_note)]
        if tax>0:rows.append(line(ac(req.tax_account_id,('4455',) if sale else ('3455',)),tax,sale==credit_note))
        elif req.tax_account_id:l.fail('Aucune ligne TVA pour un montant TVA nul.')
        evidence['children']=sorted([r for code,r in rec.values() if code in (b.LINE,b.DUE) and l.active(r) and l.val(r,'invoice_id')==source['id']],key=lambda r:r['id'])
    else:
        if req.base_account_id or req.tax_account_id or req.confirm_single_base:l.fail('Un règlement effectif utilise uniquement ses deux comptes.')
        incoming=x['direction']=='incoming';advance=req.payment_purpose=='advance'
        if not b.truth(party['values'].get('is_customer' if incoming else 'is_supplier')):l.fail('Rôle du tiers incompatible avec le modèle de règlement.')
        prefix=('4421',) if incoming and advance else ('3421',) if incoming else ('3411',) if advance else ('4411',)
        pa=ac(req.party_account_id,prefix)
        if not advance and party['values'].get('account_id') and pa not in party_accounts:l.fail('Compte différent du compte auxiliaire paramétré sur le tiers.')
        cash=v.get('method')=='cash';bank=l.row('treasury.cash_account' if cash else 'treasury.bank_account',rec,v.get('cash_account_id' if cash else 'bank_account_id'),cid)
        if not bank['values'].get('account_id'):l.fail('Renseigner le compte CGNC du compte bancaire ou de caisse avant la proposition.')
        tr=ac(bank['values']['account_id'],('5161',) if cash else ('5141','5541'))
        if l.val(j,'journal_type')!=('cash' if cash else 'bank'):l.fail('Journal incompatible avec le moyen de paiement.')
        when=x['cleared_on'];piece=x['reference'];label=('Avance ' if advance else 'Règlement ')+piece
        total=l.amount(x['amount']);base=total;tax=l.ZERO
        rows=[line(tr,total,incoming),line(pa,total,not incoming,aux)]
        evidence['treasury']=bank
    if not l.text(piece,120) or not l.text(label):l.fail('Référence source invalide.')
    if len(account_codes)!=len(rows):l.fail('Les rôles comptables doivent utiliser des comptes distincts.')
    body=l.EntryInput(revision=req.revision,year_id=year,period_id=req.period_id,journal_id=req.journal_id,accounting_date=when,piece_date=x['date'],piece_reference=piece,entry_number=req.entry_number,label=label,lines=rows)
    # Validate exactly the same way as the existing controlled journal, with no writes.
    fake={'rows':{}};e=l.build_entry(fake,rec,cid,body);new={**rec,**c.record_map(fake)}
    l.validate_entry(new,e,fake['rows'][l.LINE],True)
    from .account_code_policy import current as code_policy,assert_compatible
    policy=code_policy(rec,cid)
    if policy:
        v=policy['values'];assert_compatible(new,cid,v['general_length'],v['party_length'])
    config=req.model_dump(exclude={'revision','preview_sha256'})
    proof={'schema':VERSION,'source_kind':req.source_kind,'source_id':req.source_id,'source_sha256':digest(evidence),'configuration':config,'account_codes':account_codes,'total':l.fmt(total),'net':l.fmt(base),'tax':l.fmt(tax)}
    proof['sha256']=digest(proof)
    return body,proof

def used(rec,kind,source_id):
    return [r for code,r in rec.values() if code==l.ENTRY and l.active(r) and isinstance(r.get(MARK),dict) and (r[MARK].get('source_kind'),r[MARK].get('source_id'))==(kind,source_id)]

def verify_mark(previous,records,operation=None):
    """Guard metadata against generic API and edits; revalidate before approval."""
    keys=set(previous)|set(records);target,act=operation or (None,None)
    marked=[r for code,r in records.values() if code==l.ENTRY and l.active(r) and isinstance(r.get(MARK),dict)]
    # Count once, so an unrelated write does not scan the workspace per proposal.
    counts=Counter((str(r[MARK].get('source_kind')),str(r[MARK].get('source_id'))) for r in marked)
    # An approved source invoice cannot acquire new lines or lose its original
    # children after its proposal is approved. Master-data edits remain possible;
    # the historical proof itself is not recalculated or overwritten.
    frozen={r[MARK].get('source_id') for r in marked if r.get('status')=='approved' and r[MARK].get('source_kind')=='invoice' and isinstance(r[MARK].get('source_id'),str)}
    if frozen:
        def children(rows):
            found=defaultdict(list)
            for code,r in rows.values():
                iid=l.val(r,'invoice_id')
                if code in (b.LINE,b.DUE) and l.active(r) and isinstance(iid,str) and iid in frozen:found[iid].append((code,r))
            return {k:sorted(v,key=lambda x:x[1]['id']) for k,v in found.items()}
        if children(previous)!=children(records):l.fail('Pièce liée à une proposition approuvée : ses lignes et échéances sont verrouillées.')
    for rid in keys:
        old=previous.get(rid);new=records.get(rid);om=old[1].get(MARK) if old else None;nm=new[1].get(MARK) if new else None
        if old and MARK in old[1] and nm!=om:l.fail('Provenance de proposition immuable.')
        if new and MARK in new[1] and (new[0]!=l.ENTRY or not isinstance(nm,dict) or not l.managed(new[1])):l.fail('Marqueur de proposition invalide.')
        if nm is None:continue
        if (not old or MARK not in old[1]) and (rid!=target or act!='create_proposal'):l.fail('Utiliser le moteur de propositions serveur.')
        if nm.get('schema')!=VERSION or nm.get('sha256')!=digest({k:v for k,v in nm.items() if k!='sha256'}) or nm.get('source_kind') not in ('invoice','payment') or not isinstance(nm.get('source_id'),str):l.fail('Empreinte de proposition incohérente.')
        if old and old[1]!=new[1] and act=='edit':l.fail('Retirer puis régénérer une proposition ; pas de modification de ses lignes.')
        if l.active(new[1]) and counts[(nm['source_kind'],nm['source_id'])]!=1:l.fail('Source déjà liée à une proposition active.')
        if rid==target and act in ('create_proposal','submit','review','approve'):
            request=Request(revision=0,**nm['configuration']);body,proof=plan(records,new[1]['company'],request)
            if proof!=nm:l.fail('Source ou référentiel modifié : retirer et régénérer.')
            entry=new[1];ls=sorted(l.group(records)[1][rid],key=lambda r:l.val(r,'line_number'))
            for k in ('period_id','journal_id','accounting_date','piece_reference','entry_number','label','piece_date'):
                if l.val(entry,k)!=getattr(body,k):l.fail('En-tête de proposition incohérent.')
            expected=[x.model_dump() for x in body.lines]
            for x in expected:x['debit']=l.fmt(l.amount(x['debit']));x['credit']=l.fmt(l.amount(x['credit']))
            actual=[{k:(l.val(r,k) or "") if k in l.AXES else l.val(r,k) for k in expected[0]} for r in ls]
            if actual!=expected:l.fail('Lignes de proposition incohérentes.')

@router.get('/workspaces/{wid}/accounting-proposals')
def list_sources(wid:str,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        space,role=c.indexed_read(conn,wid,user);rec=c.record_map(json.loads(space['state']));cid=space['company_id'];items=[]
        for (kind,rid),x in sources(rec,cid).items():
            src=rec[rid][1];u=used(rec,kind,rid);items.append({**x,'source_kind':kind,'year_id':src['year'],'period_id':l.val(src,'period_id'),'proposal_id':u[0]['id'] if u else None,'proposal_status':u[0]['status'] if u else None})
        refs=l.report(rec,cid,limit=1);periods=[dict(id=r['id'],year_id=r['year'],**{k:l.val(r,k) for k in ('label','start_date','end_date','closed')}) for code,r in rec.values() if code==l.PERIOD and l.active(r) and r['company']==cid]
        return {'revision':space['revision'],'role':role,'sources':items,'accounts':refs['accounts'],'journals':refs['journals'],'periods':periods}

def preview_or_create(wid,req,user,request,create=False):
    with c.engine().begin() as conn:
        space,role,state,rec=l.locked(conn,wid,user,req.revision,request=request);cid=space['company_id']
        if used(rec,req.source_kind,req.source_id):l.fail('Cette pièce a déjà une proposition active.',409)
        body,proof=plan(rec,cid,req)
        if not create:return {'proof':proof,'entry':body.model_dump(),'official_posting':False}
        if req.preview_sha256!=proof['sha256']:l.fail('Prévisualisation obsolète ou modifiée.',409)
        entry=l.build_entry(state,rec,cid,body);entry[MARK]=proof
        return {'id':entry['id'],'revision':l.commit(conn,space,role,user,state,entry['id'],'create_proposal'),'status':'draft','official_posting':False}

@router.post('/workspaces/{wid}/accounting-proposals/preview',dependencies=[Depends(c.write_guard)])
def preview(wid:str,req:Request,request: HttpRequest, user=Depends(c.require_user)):return preview_or_create(wid,req,user,request)
@router.post('/workspaces/{wid}/accounting-proposals',dependencies=[Depends(c.write_guard)])
def create(wid:str,req:Create,request: HttpRequest, user=Depends(c.require_user)):return preview_or_create(wid,req,user,request,True)
