"""RC27.4: pre-closing reconciliation, frozen journal balance and RAN review.
No closing entries, automatic Sage posting, fiscal certification or period locks.
"""
from collections import defaultdict
from datetime import timedelta
from decimal import Decimal
import json
from fastapi import APIRouter, Depends, Request as HttpRequest
from pydantic import Field, StrictInt
from . import collaboration as c, accounting_ledger as l, statement_builder as s
from .accounting_review import KEYS, LIMIT
from .sage_intake import new_row
from .write_access import enforce_special

router=APIRouter(prefix='/api/collab',tags=['closing-review'])
SNAP='accounting.balance_snapshot'; LINE='accounting.balance_line'; BATCH='imports.batch'
ENGINE='diavifin.closing-review.rc274.v1'; TARGET='RC274_LEDGER_BALANCE'
Z=Decimal(0)
CHECKS={'inventory':'Inventaire et stocks','assets':'Immobilisations, dotations et cessions','adjustments':'Provisions et régularisations','bank':'Banque, caisse et rapprochements','tax':'TVA, impôts et obligations','parties':'Clients, fournisseurs et lettrage','cutoff':'Cut-off et exhaustivité','result':'Balance avant clôture des comptes de résultat'}

class Preview(l.StrictModel):
    revision:StrictInt=Field(ge=0,le=2147483646)
    year_id:str=Field(min_length=1,max_length=128)
    period_id:str=Field(min_length=1,max_length=128)
    reference_id:str|None=Field(default=None,max_length=128)
    previous_id:str|None=Field(default=None,max_length=128)
    external_reference:str=Field(default='',max_length=500)
    checklist:dict[str,str]=Field(default_factory=dict,max_length=8)
    confirm_independent:bool=False
class Commit(Preview):
    preview_id:str=Field(pattern=r'^[a-f0-9]{64}$')

def receipt(r):
    if l.val(r,'target_code')!=TARGET:return None
    try:m=json.loads(l.val(r,'mapping'))
    except (ValueError,TypeError):l.fail('Reçu RC27.4 invalide.')
    if not isinstance(m,dict) or m.get('engine')!=ENGINE:l.fail('Reçu RC27.4 invalide.')
    return m

def verify_receipts(rec):
    children=defaultdict(set);protected={};seen=set()
    for rid,(code,r) in rec.items():
        if code==LINE and isinstance(l.val(r,'snapshot_id'),str):children[l.val(r,'snapshot_id')].add(rid)
    for rid,(code,r) in rec.items():
        if code!=BATCH or l.val(r,'target_code')!=TARGET:continue
        m=receipt(r)
        try:
            h=m['sha256'];sid=m['snapshot_id'];proof=m['proof'];hashes=m['output_hashes'];ids=set(hashes)
            if h!=s.digest({k:v for k,v in m.items() if k!='sha256'}) or r.get('deleted') or r['status']!='draft' or sid not in ids or not 1<=len(ids)-1<=s.MAX_ACCOUNTS or children[sid]!=ids-{sid} or set(protected)&(ids|{rid}) or type(proof['source_revision']) is not int or proof['source_revision']<0 or proof['source_digest'] in seen or proof['request']['year_id']!=r['year']:raise ValueError()
            for i,h in hashes.items():
                k,x=rec[i]
                if k!=(SNAP if i==sid else LINE) or x.get('deleted') or x['status']!='draft' or x.get('company')!=r.get('company') or x.get('year')!=r.get('year') or s.digest(x)!=h:raise ValueError()
            seen.add(proof['source_digest']);protected.update({x:rid for x in ids|{rid}})
        except (ValueError,TypeError,KeyError):raise ValueError('Reçu RC27.4 ou balance figée incohérents.')
    return protected

def validate_receipts(previous,rec,authorized=None):
    for rid,(code,r) in rec.items():
        if code!=BATCH:continue
        old=previous.get(rid);prior=old and l.val(old[1],'target_code')==TARGET;now=l.val(r,'target_code')==TARGET
        if prior and old!=(code,r):l.fail('Reçu RC27.4 immuable.')
        if now and not prior and rid!=authorized:l.fail('Reçu RC27.4 réservé au serveur.',403)
    try:verify_receipts(rec)
    except ValueError as e:l.fail(str(e))

def compare_reference(state,req,cid,year,period,balances,issues):
    if not req.reference_id:
        issues.append('Balance indépendante de même période non sélectionnée.');return [],None
    ctx=s.context(state,req.reference_id);snap,co,fy,p,start,end,ys,ye,currency,lines,accounts=ctx
    if co['id']!=cid or fy['id']!=year['id'] or start!=l.iso(l.val(period,'start_date')) or end!=l.iso(l.val(period,'end_date')) or currency!='MAD':l.fail('La référence doit couvrir exactement la même société, devise et période cumulée.')
    if any(code==BATCH and (m:=receipt(r)) and m['snapshot_id']==snap['id'] for code,r in c.record_map(state).values()):l.fail('Une balance issue de RC27.4 ne peut pas servir de référence indépendante.')
    values,errs=s.check_balance(lines)
    if errs:issues.append('Balance de référence invalide ou déséquilibrée.')
    if snap['status']!='approved' or any(x['status']!='approved' for x in lines):issues.append('Balance indépendante et lignes à faire approuver.')
    out=[]
    for aid in sorted(set(balances)|set(accounts),key=lambda a:(balances.get(a,{}).get('code') or l.val(accounts[a],'code'),a)):
        x=balances.get(aid);y=values.get(aid);g=[Decimal(x[k])-n for k,n in zip(KEYS,y)] if x is not None and y is not None else None
        st='missing' if g is None else 'match' if all(n==0 for n in g) else 'gap'
        out.append({'account_id':aid,'code':x['code'] if x else l.val(accounts[aid],'code'),'state':st,'gaps':dict(zip(KEYS,map(s.fmt,g))) if g is not None else None})
    if any(r['state']!='match' for r in out):issues.append('Écarts ou comptes absents : rapprochement indépendant incomplet.')
    return out,{'snapshot':snap,'period':p,'lines':lines,'accounts':sorted(accounts.values(),key=lambda r:r['id'])}

def ran_review(state,req,cid,year,balances):
    if not req.previous_id:return None,None
    ctx=s.context(state,req.previous_id);snap,co,fy,p,start,end,ys,ye,cur,lines,accounts=ctx
    if co['id']!=cid or fy['id']==year['id'] or cur!='MAD' or start!=ys or end!=ye or end+timedelta(days=1)!=l.iso(l.val(year,'start_date')):l.fail('Sélectionner la balance annuelle de l’exercice immédiatement précédent.')
    amounts,errs=s.check_balance(lines);rows=[]
    for aid in sorted(set(balances)|set(accounts)):
        x=balances.get(aid);code=x['code'] if x else l.val(accounts[aid],'code')
        if not code or code[0] not in '12345':continue
        y=amounts.get(aid);op=Decimal(x['opening_debit'])-Decimal(x['opening_credit']) if x else None;cl=y[4]-y[5] if y else None;gap=op-cl if op is not None and cl is not None else None
        rows.append(dict(code=code,opening=s.fmt(op),previous_closing=s.fmt(cl),gap=s.fmt(gap),state='missing' if gap is None else 'match' if gap==0 else 'gap'))
    return {'rows':rows,'reference_approved':snap['status']=='approved' and all(r['status']=='approved' for r in lines),'issues':errs,'note':'Contrôle indicatif des classes 1–5 ; affectation du résultat et reclassements à justifier. Aucun RAN créé.'},{'snapshot':snap,'period':p,'lines':lines,'accounts':sorted(accounts.values(),key=lambda r:r['id'])}

def plan(state,cid,req):
    rec=c.record_map(state);co=l.row(l.COMPANY,rec,cid,cid);fy=l.row(l.FY,rec,req.year_id,cid);p=l.row(l.PERIOD,rec,req.period_id,cid,req.year_id)
    ys,ye,ps,pe=map(l.iso,(l.val(fy,'start_date'),l.val(fy,'end_date'),l.val(p,'start_date'),l.val(p,'end_date')))
    if not all((ys,ye,ps,pe)) or not ys==ps<=pe<=ye or l.val(p,'fiscal_year_id')!=fy['id'] or l.val(co,'currency_code')!='MAD':l.fail('Choisir une période cumulative débutant au premier jour de l’exercice (MAD).')
    from .accounting_reference import require_general_model
    require_general_model(rec,cid,fy['id'],ps,pe)
    es,ls=l.group(rec);totals=defaultdict(lambda:[Z]*4);evidence=[];issues=[];pending=[];legacy=[];ref_ids=set();posted=0;opening=0
    for eid,e in sorted(es.items()):
        if e['company']!=cid or e['year']!=fy['id']:continue
        dt=l.iso(l.val(e,'accounting_date'))
        if dt and dt>pe:continue
        j,an,_=l.validate_entry(rec,e,ls[eid]);lines=sorted(ls[eid],key=lambda r:r['id']);evidence.append([e,lines]);ref_ids.update([j['id'],l.val(e,'period_id')]+[l.val(x,'account_id') for x in lines])
        if e['status']!='approved':pending.append(eid);continue
        posted+=1;opening+=int(an)
        for x in lines:
            a=totals[l.val(x,'account_id')];i=0 if an else 2;a[i]+=l.amount(l.val(x,'debit'));a[i+1]+=l.amount(l.val(x,'credit'))
    for rid,(code,r) in rec.items():
        if not l.active(r) or r.get('company')!=cid or r.get('year')!=fy['id']:continue
        if code==l.ENTRY and not l.managed(r):
            dt=l.iso(l.val(r,'accounting_date'))
            if dt is None or dt<=pe:legacy.append(rid)
        if code==l.LINE and l.sid(l.val(r,'entry_id')) not in es:
            parent=rec.get(l.sid(l.val(r,'entry_id')));dt=l.iso(l.val(parent[1],'accounting_date')) if parent and parent[0]==l.ENTRY else None
            if dt is None or dt<=pe:legacy.append(rid)
    if len(totals)>s.MAX_ACCOUNTS:l.fail('Balance supérieure à 2 000 comptes.',413)
    if not posted:issues.append('Aucune écriture contrôlée approuvée sur le périmètre.')
    if pending:issues.append('Écritures contrôlées non approuvées à traiter.')
    if legacy:issues.append('Écritures ou lignes historiques non contrôlées à rapprocher séparément.')
    if l.truth(l.val(fy,'closed')) or l.truth(l.val(p,'closed')):issues.append('Période ou exercice fermé : pas de nouvelle balance.')
    balances={};codes=set()
    for aid,(od,oc,md,mc) in totals.items():
        a=rec[aid][1];code=l.val(a,'code');op=od-oc;net=op+md-mc;ns=[max(op,Z),max(-op,Z),md,mc,max(net,Z),max(-net,Z)]
        if code in codes:issues.append('Code de compte ambigu.')
        codes.add(code)
        if any(n>LIMIT for n in ns):issues.append('Montant hors précision du pilote.')
        if code[0] in '678' and op:issues.append('Compte de résultat avec à-nouveau : revoir la balance.')
        if code[0]=='8' and (md or mc):issues.append('Compte de résultat classe 8 mouvementé : vérifier le périmètre avant clôture.')
        balances[aid]={'account_id':aid,'code':code,'name':l.val(a,'name'),**dict(zip(KEYS,map(s.fmt,ns)))}
    sums=[sum((Decimal(x[k]) for x in balances.values()),Z) for k in KEYS]
    if any(sums[i]!=sums[i+1] for i in (0,2,4)):issues.append('Balance non équilibrée.')
    if not req.confirm_independent or not l.text(req.external_reference,500):issues.append('Confirmer une référence indépendante et son justificatif.')
    if set(req.checklist)!=set(CHECKS) or any(not l.text(v,500) for v in req.checklist.values()):issues.append('Documenter les huit contrôles de préparation.')
    comparison,reference=compare_reference(state,req,cid,fy,p,balances,issues)
    ran,previous=ran_review(state,req,cid,fy,balances)
    rows=sorted(balances.values(),key=lambda x:(x['code'],x['account_id']))
    # The source digest excludes the newly generated balance and unrelated rows, but includes all
    # scoped controlled entries (including pending), legacy IDs, used references and both comparisons.
    source=s.digest({'company':co,'year':fy,'period':p,'entries':evidence,'references':[(rid,rec[rid]) for rid in sorted(ref_ids)],'legacy':sorted(legacy),'reference':reference,'previous':previous,'request':req.model_dump(exclude={'revision','preview_id'})})
    proof={'source_revision':req.revision,'source_digest':source,'request':req.model_dump(exclude={'revision','preview_id'})}
    result={'eligible':not issues,'issues':issues,'start':str(ps),'end':str(pe),'annual':pe==ye,'posted':posted,'opening_entries':opening,'pending':len(pending),'legacy':len(legacy),'balance':rows,'totals':dict(zip(KEYS,map(s.fmt,sums))),'comparison':comparison,'ran':ran,'proof':proof,'note':'Balance avant clôture du pilote, jamais fusionnée avec Sage. Les attestations ne certifient pas les comptes ; aucun verrouillage ni RAN automatique.'}
    result['preview_id']=s.digest(result);return result

def require_current(state,snapshot_id):
    rec=c.record_map(state)
    for code,r in rec.values():
        if code!=BATCH:continue
        m=receipt(r)
        if not m or m['snapshot_id']!=snapshot_id:continue
        try:p=plan(state,r['company'],Preview(revision=0,**m['proof']['request']))
        except l.HTTPException:
            l.fail('Balance RC27.4 obsolète : refaire le rapprochement.',409)
        if not p['eligible'] or p['proof']['source_digest']!=m['proof']['source_digest']:l.fail('Balance RC27.4 obsolète : refaire le rapprochement.',409)
        return m['sha256']
    return None

@router.get('/workspaces/{wid}/closing-review')
def options(wid:str,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        space,role=c.indexed_read(conn,wid,user);state=json.loads(space['state']);rec=c.record_map(state);cid=space['company_id']
        def refs(k,fields):return [dict(id=r['id'],year=r.get('year'),status=r['status'],**{x:l.val(r,x) for x in fields}) for code,r in rec.values() if code==k and l.active(r) and r.get('company')==cid]
        receipts=[{'id':r['id'],'snapshot_id':m['snapshot_id'],'year':r['year']} for code,r in rec.values() if code==BATCH and (m:=receipt(r))]
        return {'label':space['label'],'revision':space['revision'],'role':role,'years':refs(l.FY,['label','start_date','end_date','closed']),'periods':refs(l.PERIOD,['label','start_date','end_date','closed']),'snapshots':refs(SNAP,['label','period_id','revision']),'checks':CHECKS,'receipts':receipts}

@router.post('/workspaces/{wid}/closing-review/preview',dependencies=[Depends(c.write_guard)])
def preview(wid:str,b:Preview,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        space,_=c.indexed_read(conn,wid,user);s.ensure_revision(space,b);return plan(json.loads(space['state']),space['company_id'],b)

@router.post('/workspaces/{wid}/closing-review/commit',dependencies=[Depends(c.write_guard)])
def commit(wid:str,b:Commit,request: HttpRequest, user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        space,role,state,rec=l.locked(conn,wid,user,b.revision,request=request)
        if role!='reviewer':l.fail('Figer une balance est réservé au contrôleur.',403)
        enforce_special(conn,wid,user,'imports');cid=space['company_id'];p=plan(state,cid,b)
        if b.preview_id!=p['preview_id']:l.fail('Prévisualisation modifiée : recalculer.',409)
        if not p['eligible']:l.fail('Contrôles de préparation incomplets.')
        if any(code==BATCH and (m:=receipt(r)) and m['proof']['source_digest']==p['proof']['source_digest'] for code,r in rec.values()):l.fail('Cette balance source est déjà figée.',409)
        v=s.next_version(state,SNAP,'revision',lambda r:l.val(r,'period_id')==b.period_id)
        snap=new_row(cid,b.year_id,{'period_id':b.period_id,'revision':v,'label':f'RC27.4 · Balance journal rapprochée · {p["end"]}','source_type':'calculated'})
        state['rows'].setdefault(SNAP,[]).append(snap);hashes={snap['id']:s.digest(snap)}
        for x in p['balance']:
            row=new_row(cid,b.year_id,{'snapshot_id':snap['id'],'account_id':x['account_id'],**{k:x[k] for k in KEYS},'source_type':'calculated','comment':'RC27.4 · Journal contrôlé rapproché · non officiel'})
            state['rows'].setdefault(LINE,[]).append(row);hashes[row['id']]=s.digest(row)
        m={'engine':ENGINE,'snapshot_id':snap['id'],'proof':p['proof'],'output_hashes':hashes,'actor_id':user['id']};m['sha256']=s.digest(m)
        batch=new_row(cid,b.year_id,{'period_id':b.period_id,'format':'other','target_code':TARGET,'row_count':len(p['balance']),'error_count':0,'state':'completed','mapping':c.dumps(m),'source_type':'calculated'});state['rows'].setdefault(BATCH,[]).append(batch)
        result=c.commit_workspace(conn,space,role,user,state,server_closing_batch_id=batch['id']);return {'snapshot_id':snap['id'],'receipt_id':batch['id'],'revision':result['revision'],'rows':len(p['balance'])}
