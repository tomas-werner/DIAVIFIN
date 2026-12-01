"""RC15: explicit mapping, draft analytical statements, exact arithmetic.
No automatic CGNC classification, no posting, no published figures.
The only persisted output is a frozen draft with a server-origin receipt.
"""
from collections import defaultdict, Counter
from datetime import timedelta
from decimal import Decimal
from hashlib import sha256
import json, re
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, StrictInt
from . import collaboration as c
from .accounting_review import KEYS, money, iso, LIMIT
from .sage_intake import new_row
from .write_access import enforce_special

router=APIRouter(prefix='/api/collab')
MARKER='diavifin.statement-builder.v1'
BATCH='imports.batch'; SNAP='accounting.statement_snapshot'; LINE='accounting.statement_line'; RULE='accounting.mapping_rule'
MAX_ACCOUNTS=2000
# code: (label, statement, side, normal sign for debit-credit, allow signed aggregate)
BUCKETS={
 'FIXED':('Actif immobilisé net','balance_sheet','asset',1,False),
 'STOCK':('Stocks nets','balance_sheet','asset',1,False),
 'CLIENT':('Créances clients nettes TTC','balance_sheet','asset',1,False),
 'OCA':('Autres actifs circulants exploitation','balance_sheet','asset',1,False),
 'NOCA':('Actifs circulants hors exploitation','balance_sheet','asset',1,False),
 'CASH_A':('Trésorerie-actif','balance_sheet','asset',1,False),
 'EQUITY_BASE':('Capitaux propres hors résultat de la période','balance_sheet','equity',-1,True),
 'DEBT':('Dettes de financement','balance_sheet','liability',-1,False),
 'STABLE_OTHER':('Autres financements permanents','balance_sheet','liability',-1,False),
 'SUPPLIER':('Dettes fournisseurs TTC','balance_sheet','liability',-1,False),
 'OCL':('Autres passifs circulants exploitation','balance_sheet','liability',-1,False),
 'NOCL':('Passifs circulants hors exploitation','balance_sheet','liability',-1,False),
 'CASH_L':('Trésorerie-passif','balance_sheet','liability',-1,False),
 'MERCH_SALES':('Ventes de marchandises HT','income_statement','income',-1,True),
 'MERCH_COST':('Achats revendus de marchandises','income_statement','expense',1,True),
 'PROD_SALES':('Ventes de biens et services produits HT','income_statement','income',-1,True),
 'PROD_STOCK':('Variation des stocks de produits','income_statement','income',-1,True),
 'PROD_CAP':('Production immobilisée','income_statement','income',-1,True),
 'CONSUMPTION':('Consommation de l’exercice hors marchandises revendues','esg','other',1,True),
 'OP_SUBSIDIES':('Subventions d’exploitation','income_statement','income',-1,False),
 'OP_TAX':('Impôts et taxes d’exploitation','income_statement','expense',1,False),
 'PERSONNEL':('Charges de personnel','income_statement','expense',1,False),
 'OP_OTHER_IN':('Autres produits d’exploitation','income_statement','income',-1,False),
 'OP_OTHER_OUT':('Autres charges d’exploitation','income_statement','expense',1,False),
 'OP_REVERSALS':('Reprises et transferts d’exploitation','income_statement','income',-1,False),
 'OP_DEPR':('Dotations d’exploitation','income_statement','expense',1,False),
 'FIN_IN':('Produits financiers','income_statement','income',-1,False),
 'FIN_OUT':('Charges financières','income_statement','expense',1,False),
 'NC_IN':('Produits non courants','income_statement','income',-1,False),
 'NC_OUT':('Charges non courantes','income_statement','expense',1,False),
 'TAX':('Impôts sur les résultats','income_statement','expense',1,True),
}
ASSET=('FIXED','STOCK','CLIENT','OCA','NOCA','CASH_A')
LIAB=('DEBT','STABLE_OTHER','SUPPLIER','OCL','NOCL','CASH_L')
# Only buckets consumed by existing FI are emitted with DF codes; calculated totals
# must never impersonate official/published amounts (DF_ASSETS, DF_NET_PUB, etc.).
DF_DIRECT=set(ASSET+LIAB+('CONSUMPTION','OP_SUBSIDIES','OP_TAX','PERSONNEL','OP_OTHER_IN','OP_OTHER_OUT','OP_REVERSALS','OP_DEPR','FIN_IN','FIN_OUT','NC_IN','NC_OUT','TAX'))

def fail(msg,status=422):raise HTTPException(status,msg)
def digest(x):return sha256(json.dumps(x,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()
def active(state,code):return [r for r in state['rows'].get(code,[]) if not r.get('deleted')]
def integer(v):
    if isinstance(v,bool) or not re.fullmatch(r'[1-9][0-9]{0,9}',str(v)) or int(v)>2147483646:return None
    return int(v)
def fmt(v):return format(v.quantize(Decimal('0.0001')),'f') if v is not None else None

def context(state,snapshot):
    rec=c.record_map(state)
    def ref(rid,code):
        x=rec.get(rid) if isinstance(rid,str) else None
        if not x or x[0]!=code or x[1].get('deleted'):fail('Référence comptable absente ou supprimée.')
        return x[1]
    s=ref(snapshot,'accounting.balance_snapshot');co=ref(s.get('company'),'core.company');fy=ref(s.get('year'),'core.fiscal_year');p=ref(s['values'].get('period_id'),'core.period')
    cid,yid=co['id'],fy['id'];pv=p['values'];yv=fy['values'];start,end,ys,ye=map(iso,(pv.get('start_date'),pv.get('end_date'),yv.get('start_date'),yv.get('end_date')))
    if p.get('company')!=cid or fy.get('company')!=cid or p.get('year')!=yid or pv.get('fiscal_year_id')!=yid or not all((start,end,ys,ye)) or not ys<=start<=end<=ye:fail('Période ou exercice incompatible.')
    currency=co['values'].get('currency_code')
    if not isinstance(currency,str) or not re.fullmatch('[A-Z]{3}',currency):fail('Devise de la société obligatoire.')
    lines=sorted([r for r in active(state,'accounting.balance_line') if r['values'].get('snapshot_id')==snapshot],key=lambda r:r['id'])
    if not lines or len(lines)>MAX_ACCOUNTS:fail('Balance vide ou supérieure à 2 000 comptes.')
    accounts={};seen=set();codes=set()
    for r in lines:
        v=r['values'];aid=v.get('account_id');a=ref(aid,'accounting.account');av=a['values'];ac=av.get('code')
        if r.get('company')!=cid or r.get('year')!=yid or a.get('company')!=cid or a.get('year') not in ('',None) or not isinstance(ac,str) or not ac.strip() or aid in seen or ac in codes or av.get('active') in (False,'false','0',0):fail('Compte ou ligne de balance invalide, inactif ou en double.')
        seen.add(aid);codes.add(ac);accounts[aid]=a
    return s,co,fy,p,start,end,ys,ye,currency,lines,accounts

class StrictBody(BaseModel):model_config=ConfigDict(extra='forbid')
class Assignment(StrictBody):
    account_id:str=Field(min_length=1,max_length=128)
    bucket:str=Field(min_length=1,max_length=40)
class MappingCreate(StrictBody):
    revision:StrictInt=Field(ge=0,le=2147483646)
    snapshot_id:str=Field(min_length=1,max_length=128)
    assignments:list[Assignment]=Field(min_length=1,max_length=MAX_ACCOUNTS)
class Preview(StrictBody):
    revision:StrictInt=Field(ge=0,le=2147483646)
    snapshot_id:str=Field(min_length=1,max_length=128)
    mapping_version:StrictInt=Field(ge=1,le=2147483646)
    confirm_complete:bool=False
    confirm_preclosing:bool=False
    previous_snapshot_id:str|None=Field(default=None,max_length=128)
class Commit(Preview):
    preview_id:str=Field(pattern=r'^[a-f0-9]{64}$')


def version_rules(state,co,version):
    # Deleted rules of the selected version are not silently ignored.
    candidates=[r for r in state['rows'].get(RULE,[]) if r.get('company')==co and integer(r['values'].get('mapping_version'))==version]
    if len(candidates)>MAX_ACCOUNTS:fail('Version de mapping trop volumineuse.')
    return sorted(candidates,key=lambda r:r['id'])

def check_balance(lines):
    sums=[Decimal(0)]*6;amounts={};issues=[]
    for r in lines:
        v=r['values'];ns=[money(v.get(k)) for k in KEYS];rid=r['id']
        if any(n is None for n in ns):issues.append({'code':'BALANCE_AMOUNT','record_id':rid,'detail':'Montant absent ou invalide.'});continue
        amounts[v['account_id']]=ns
        if ns[0]-ns[1]+ns[2]-ns[3]!=ns[4]-ns[5]:issues.append({'code':'BALANCE_CLOSING','record_id':rid,'detail':'Clôture différente du solde recalculé.'})
        if (ns[0] and ns[1]) or (ns[4] and ns[5]):issues.append({'code':'BALANCE_SIDE','record_id':rid,'detail':'Solde débiteur et créditeur simultanés.'})
        sums=[a+b for a,b in zip(sums,ns)]
    if len(amounts)==len(lines):
        for i,k in ((0,'OPENING'),(2,'MOVEMENT'),(4,'CLOSING')):
            if sums[i]!=sums[i+1]:issues.append({'code':'BALANCE_'+k,'record_id':None,'detail':'Total débit/crédit non équilibré.'})
    return amounts,issues

def continuity(state,current,previous_id):
    if not previous_id:return None
    prev=context(state,previous_id);s,co,fy,p,start,end,ys,ye,currency,lines,accounts=current
    if prev[1]['id']!=co['id'] or prev[8]!=currency or prev[5]+timedelta(days=1)!=start:fail('Continuité : sélectionner la balance immédiatement précédente, même société et devise.')
    a,ai=check_balance(lines);b,bi=check_balance(prev[9]);rows=[]
    for aid in sorted(set(accounts)|set(prev[10])):
        x=a.get(aid);y=b.get(aid);op=x[0]-x[1] if x is not None else None;cl=y[4]-y[5] if y is not None else None;gap=op-cl if op is not None and cl is not None else None
        rows.append({'account_id':aid,'account_code':(accounts.get(aid) or prev[10][aid])['values']['code'],'opening':fmt(op),'previous_closing':fmt(cl),'gap':fmt(gap),'state':'non_comparable' if gap is None else 'concordant' if gap==0 else 'ecart'})
    return {'previous_snapshot_id':previous_id,'rows':rows,'issues':ai+bi,'note':'Contrôle indicatif par identifiant de compte ; les écritures de clôture et reports à nouveau peuvent expliquer les écarts. Aucun zéro supposé pour un compte absent.'}

def plan(state,body):
    ctx=context(state,body.snapshot_id);s,co,fy,p,start,end,ys,ye,currency,lines,accounts=ctx
    from .accounting_reference import require_current_handoff, require_general_model
    require_general_model(c.record_map(state),co['id'],fy['id'],start,end)
    reference_handoff=require_current_handoff(state,co['id'],body.mapping_version,body.snapshot_id)
    from .closing_review import require_current
    closing_handoff=require_current(state,body.snapshot_id)
    amounts,issues=check_balance(lines); rules=version_rules(state,co['id'],body.mapping_version);by=defaultdict(list);mapped=[];sums={k:Decimal(0) for k in BUCKETS};counts=Counter();used=[]
    def issue(code,rid,text):issues.append({'code':code,'record_id':rid,'detail':text})
    if start!=ys:issue('NOT_YTD',p['id'],'Le CPC/ESG exige une période commençant au début de l’exercice.')
    for r in rules:
        v=r['values'];aid=v.get('account_id');key=v.get('line_code')
        # This pilot mapping version is for the exact account set of the selected balance.
        spec=BUCKETS.get(key) if isinstance(key,str) else None;vf=iso(v.get('valid_from'));vu=iso(v.get('valid_until')) if v.get('valid_until') not in (None,'') else end
        if r.get('deleted') or r.get('year') not in ('',None) or not isinstance(aid,str) or aid not in accounts or not spec or v.get('statement_type')!=spec[1] or str(v.get('sign_multiplier'))!=str(spec[3]) or str(v.get('allocation_ratio')) not in ('1','1.0','1.00','1.0000') or not vf or not vu or not vf<=start<=end<=vu:
            issue('MAPPING_RULE',r['id'],'Règle supprimée, invalide ou non valable sur toute la période ; une affectation à 100 % et signe normal exigés.');continue
        by[aid].append(r)
    for aid,rs in by.items():
        if len(rs)!=1:issue('MAPPING_DUPLICATE',aid,'Plusieurs affectations pour ce compte dans la version.')
    for r in lines:
        aid=r['values']['account_id'];a=accounts[aid];rs=by.get(aid,[]);ns=amounts.get(aid);key=None;val=None
        if len(rs)!=1:issue('UNMAPPED',r['id'],'Compte sans affectation unique.')
        elif ns is not None:
            rule=rs[0];key=rule['values']['line_code'];spec=BUCKETS[key];used.append(rule)
            if spec[1]=='balance_sheet':net=ns[4]-ns[5]
            else:
                net=ns[2]-ns[3]
                if ns[0] or ns[1]:issue('RESULT_OPENING',r['id'],'Compte de résultat avec solde d’ouverture : retraitement requis.')
            val=net*spec[3];sums[key]+=val;counts[key]+=1
        mapped.append({'record_id':r['id'],'account_id':aid,'account_code':a['values']['code'],'account_name':a['values'].get('name'),'bucket':key,'amount':fmt(val),'rule_id':rs[0]['id'] if len(rs)==1 else None})
    for k,v in sums.items():
        if not BUCKETS[k][4] and v<0:issue('NEGATIVE_BUCKET',k,'Rubrique nette négative : vérifier le classement et les contreparties.')
        if abs(v)>LIMIT:issue('AMOUNT_LIMIT',k,'Rubrique hors limite de précision du pilote.')
    if not body.confirm_complete:issue('ATTEST_COMPLETE',None,'Confirmer la couverture de la balance et les rubriques sans comptes comme nulles dans ce périmètre.')
    if not body.confirm_preclosing:issue('ATTEST_PRECLOSING',None,'Confirmer une balance avant clôture des comptes de résultat, sans double comptage du résultat.')
    if p['values'].get('closed') in (True,'true','1') or fy['values'].get('closed') in (True,'true','1'):issue('PERIOD_LOCKED',p['id'],'Période ou exercice fermé : aucune création de version.')
    # Calculations are withheld, not made from partial sums, when any blocker exists.
    output=[];summary={};eligible=not issues
    if eligible:
        v=sums
        sales=v['MERCH_SALES']+v['PROD_SALES'];margin=v['MERCH_SALES']-v['MERCH_COST'];production=v['PROD_SALES']+v['PROD_STOCK']+v['PROD_CAP'];va=margin+production-v['CONSUMPTION'];ebe=va+v['OP_SUBSIDIES']-v['OP_TAX']-v['PERSONNEL'];op=ebe+v['OP_OTHER_IN']-v['OP_OTHER_OUT']+v['OP_REVERSALS']-v['OP_DEPR'];fin=v['FIN_IN']-v['FIN_OUT'];nc=v['NC_IN']-v['NC_OUT'];net=op+fin+nc-v['TAX'];equity=v['EQUITY_BASE']+net;assets=sum(v[k] for k in ASSET);liabs=sum(v[k] for k in LIAB)+equity
        def add(key,typ,side,label,amount,origin):output.append({'line_code':key,'statement_type':typ,'side':side,'line_label':label,'unit':currency,'amount':fmt(amount),'origin':origin})
        for k,spec in BUCKETS.items():add(('DF_' if k in DF_DIRECT else 'RC15_')+k,spec[1],spec[2],spec[0],v[k],'mapped' if counts[k] else 'zero_confirmed')
        for k,t,side,label,n in [('DF_SALES','income_statement','income','Chiffre d’affaires HT reconstitué',sales),('DF_TRADE_MARGIN','esg','other','Marge sur ventes en l’état',margin),('DF_PRODUCTION','esg','other','Production de l’exercice',production),('DF_EQUITY','balance_sheet','equity','Capitaux propres résultat inclus (reconstitués)',equity),('RC15_VA','esg','other','Valeur ajoutée reconstituée',va),('RC15_EBE','esg','other','Excédent brut d’exploitation reconstitué',ebe),('RC15_OP_RESULT','income_statement','other','Résultat exploitation reconstitué',op),('RC15_FIN_RESULT','income_statement','other','Résultat financier reconstitué',fin),('RC15_NC_RESULT','income_statement','other','Résultat non courant reconstitué',nc),('RC15_NET_RESULT','income_statement','other','Résultat net reconstitué',net),('RC15_TOTAL_ASSETS','balance_sheet','asset','Total actif reconstitué',assets),('RC15_TOTAL_LIABS','balance_sheet','liability','Total passif reconstitué',liabs)]:add(k,t,side,label,n,'calculated')
        if assets!=liabs:issue('STATEMENT_GAP',s['id'],'Bilan reconstitué déséquilibré ; revoir les affectations et les mouvements.')
        if assets<0 or liabs<0 or any(abs(Decimal(x['amount']))>LIMIT for x in output):issue('AMOUNT_LIMIT',None,'Total invalide ou hors précision.')
        summary={k:fmt(x) for k,x in [('assets',assets),('liabilities',liabs),('balance_gap',assets-liabs),('sales',sales),('va',va),('ebe',ebe),('net',net)]}
    source_digest=digest({'snapshot':s,'company':co,'fiscal_year':fy,'period':p,'balance':lines,'accounts':sorted(accounts.values(),key=lambda x:x['id']),'mapping':rules})
    eligible=not issues
    prior=continuity(state,ctx,body.previous_snapshot_id)
    proof={'previous_snapshot_id':body.previous_snapshot_id,'continuity_digest':digest(prior),'source_digest':source_digest,'source_revision':body.revision,'balance_snapshot_id':s['id'],'mapping_version':body.mapping_version,'period_id':p['id'],'currency':currency,'confirm_complete':body.confirm_complete,'confirm_preclosing':body.confirm_preclosing}
    if reference_handoff:proof['reference_handoff_sha256']=reference_handoff
    if closing_handoff:proof['closing_handoff_sha256']=closing_handoff
    preview_id=digest({'proof':proof,'output':output,'issues':issues,'previous_snapshot_id':body.previous_snapshot_id})
    return {'eligible':eligible,'issues':issues,'proof':proof,'preview_id':preview_id,'accounts':mapped,'summary':summary if eligible else {},'statements':output if eligible else [],'source_approved':s['status']=='approved' and all(r['status']=='approved' for r in lines+used),'continuity':prior,'note':'États analytiques brouillons, mapping manuel non certifié CGNC. Aucune valeur publiée ni écriture de clôture créée.'}


def receipt(row):
    raw=row['values'].get('mapping')
    try:m=json.loads(raw) if isinstance(raw,str) else raw
    except (ValueError,TypeError):return None
    return m if isinstance(m,dict) and m.get('engine')==MARKER else None

def verify_receipts(records):
    """Verify exact frozen rows and no added rows; used at commit and restore."""
    protected={};children=defaultdict(set)
    for rid,(code,r) in records.items():
        if code==LINE and isinstance(r['values'].get('snapshot_id'),str):children[r['values']['snapshot_id']].add(rid)
    for rid,(code,r) in records.items():
        m=receipt(r) if code==BATCH else None
        if not m:continue
        try:
            sid=m['statement_snapshot_id'];hashes=m['output_hashes'];ids=set(hashes);ls=ids-{sid}
            if not isinstance(m.get('proof'),dict) or type(m['proof'].get('source_revision')) is not int or not 0<=m['proof']['source_revision']<=2147483646 or not isinstance(hashes,dict) or not ls or len(ls)>100 or sid not in ids or children[sid]!=ls or any(x in protected for x in ids|{rid}) or r.get('deleted') or r['status']!='draft':raise ValueError()
            for i,h in hashes.items():
                k,row=records[i]
                if k!=(SNAP if i==sid else LINE) or row.get('deleted') or row['status']!='draft' or row.get('company')!=r.get('company') or row.get('year')!=r.get('year') or digest(row)!=h:raise ValueError()
            protected.update({i:rid for i in ids|{rid}})
        except (ValueError,TypeError,KeyError):raise ValueError('Reçu RC15 ou états brouillons incohérents.')
    return protected

def validate_receipts(previous,records,server_batch_id=None):
    for rid,(code,r) in records.items():
        if code!=BATCH:continue
        old=previous.get(rid);prior=receipt(old[1]) if old else None;now=receipt(r)
        if prior and old!=(code,r):fail('Reçu de génération RC15 immuable.')
        if now and not prior and rid!=server_batch_id:fail('Reçu de génération réservé au serveur.',403)
    try:verify_receipts(records)
    except ValueError as e:fail(str(e))

def ensure_revision(space,body):
    if space['revision']!=body.revision:fail('Dossier modifié : actualiser et recalculer.',409)

def next_version(state,code,field,predicate):
    vs=[]
    for r in state['rows'].get(code,[]):
        if predicate(r):
            i=integer(r['values'].get(field))
            if i is None or i>=2147483646:fail('Historique des versions invalide ou saturé.')
            vs.append(i)
    return max(vs,default=0)+1

@router.get('/workspaces/{wid}/statement-builder')
def options(wid:str,snapshot_id:str|None=Query(default=None,max_length=128),user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        space,role=c.indexed_read(conn,wid,user);state=json.loads(space['state']);result={'label':space['label'],'revision':space['revision'],'role':role,'snapshots':[{'id':r['id'],'label':r['values'].get('label'),'year':r.get('year')} for r in active(state,'accounting.balance_snapshot')],'buckets':[{'code':k,'label':v[0],'statement_type':v[1]} for k,v in BUCKETS.items()],'receipts':[{'id':r['id'],'snapshot_id':m['statement_snapshot_id'],'source_snapshot_id':m['proof']['balance_snapshot_id'],'mapping_version':m['proof']['mapping_version']} for r in active(state,BATCH) if (m:=receipt(r))]}
        if snapshot_id:
            s,co,fy,p,start,end,ys,ye,currency,lines,accounts=context(state,snapshot_id)
            result.update(period_start=str(start),period_end=str(end),currency=currency,accounts=[{'id':a['id'],'code':a['values']['code'],'name':a['values'].get('name')} for a in sorted(accounts.values(),key=lambda a:a['values']['code'])],mapping_versions=sorted({i for r in active(state,RULE) if r.get('company')==co['id'] and (i:=integer(r['values'].get('mapping_version'))) is not None}))
        return result

@router.post('/workspaces/{wid}/statement-builder/mapping',dependencies=[Depends(c.write_guard)])
def create_mapping(wid:str,body:MappingCreate,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        space,role=c.lock_workspace(conn,wid,user);ensure_revision(space,body)
        if role!='reviewer':fail('Création de mapping réservée au contrôleur.',403)
        enforce_special(conn,wid,user,'configuration');state=json.loads(space['state']);s,co,fy,p,start,end,ys,ye,currency,lines,accounts=context(state,body.snapshot_id)
        from .accounting_reference import require_general_model
        if require_general_model(c.record_map(state),co['id'],fy['id'],start,end):fail('Un profil existe : creer le mapping depuis le referentiel comptable.',409)
        ids=[a.account_id for a in body.assignments]
        if len(set(ids))!=len(ids) or set(ids)!=set(accounts) or any(a.bucket not in BUCKETS for a in body.assignments):fail('Affecter chacun des comptes exactement une fois à une rubrique proposée.')
        version=next_version(state,RULE,'mapping_version',lambda r:r.get('company')==co['id'])
        for a in body.assignments:
            spec=BUCKETS[a.bucket];state['rows'].setdefault(RULE,[]).append(new_row(co['id'],'',{'account_id':a.account_id,'statement_type':spec[1],'line_code':a.bucket,'sign_multiplier':spec[3],'allocation_ratio':'1','mapping_version':version,'valid_from':str(start),'valid_until':str(end),'source_type':'manual'}))
        result=c.commit_workspace(conn,space,role,user,state);return {'mapping_version':version,'revision':result['revision'],'rules':len(ids)}

@router.post('/workspaces/{wid}/statement-builder/preview',dependencies=[Depends(c.write_guard)])
def preview(wid:str,body:Preview,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        space,_=c.indexed_read(conn,wid,user);ensure_revision(space,body);return plan(json.loads(space['state']),body)

@router.post('/workspaces/{wid}/statement-builder/commit',dependencies=[Depends(c.write_guard)])
def commit(wid:str,body:Commit,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        space,role=c.lock_workspace(conn,wid,user);ensure_revision(space,body)
        if role not in ('editor','reviewer'):fail('Lecture seule.',403)
        enforce_special(conn,wid,user,'imports');state=json.loads(space['state']);result=plan(state,body)
        if body.preview_id!=result['preview_id']:fail('Prévisualisation modifiée : recalculer.',409)
        if not result['eligible']:fail('Génération bloquée par les contrôles.')
        sid,batch_id=materialize(state,result)
        saved=c.commit_workspace(conn,space,role,user,state,server_statement_batch_id=batch_id)
        return {'snapshot_id':sid,'batch_id':batch_id,'revision':saved['revision'],'lines':len(result['statements'])}


def materialize(state,result):
    """Persist the same checked draft rows for manual and automatic generation."""
    proof=result['proof'];s,co,fy,p,*_=context(state,proof['balance_snapshot_id']);cid,yid=co['id'],fy['id']
    if not result['eligible']:fail('Génération bloquée par les contrôles.')
    if any(m and m['proof']['source_digest']==proof['source_digest'] for r in active(state,BATCH) if (m:=receipt(r))):fail('Cette source et version de mapping ont déjà généré un état.',409)
    rev=next_version(state,SNAP,'revision',lambda r:r['values'].get('period_id')==p['id'])
    snapshot=new_row(cid,yid,{'period_id':p['id'],'revision':rev,'label':f'RC15 · Brouillon reconstitué · mapping {proof["mapping_version"]}','source_type':'calculated'})
    state['rows'].setdefault(SNAP,[]).append(snapshot);sid=snapshot['id'];hashes={sid:digest(snapshot)}
    for x in result['statements']:
        v={k:v for k,v in x.items() if k!='origin'};r=new_row(cid,yid,{**v,'snapshot_id':sid,'source_type':'calculated','comment':'RC15 · '+x['origin']+' · état analytique non publié'})
        state['rows'].setdefault(LINE,[]).append(r);hashes[r['id']]=digest(r)
    m={'engine':MARKER,'statement_snapshot_id':sid,'proof':proof,'output_hashes':hashes,'summary':result['summary'],'accounts':result['accounts'],'statements':result['statements'],'continuity':result['continuity'],'note':result['note']}
    batch=new_row(cid,yid,{'period_id':p['id'],'format':'other','target_code':SNAP,'row_count':len(result['statements']),'error_count':0,'state':'completed','mapping':c.dumps(m),'source_type':'calculated'})
    state['rows'].setdefault(BATCH,[]).append(batch)
    return sid,batch['id']


def auto_materialize(state,snapshot_id,revision):
    """Reuse the newest fully approved compatible mapping; never guess a mapping.
    A missing mapping or a business blocker is returned visibly, not as invented data.
    """
    s,co,fy,p,start,end,ys,ye,currency,lines,accounts=context(state,snapshot_id)
    for r in active(state,BATCH):
        m=receipt(r)
        if m and m['proof']['balance_snapshot_id']==snapshot_id:
            if source_current(state,m):return {'status':'already_generated','snapshot_id':m['statement_snapshot_id'],'receipt_id':r['id']},None
            return {'status':'blocked','reason':'Etat analytique existant obsolete : recalculer via le constructeur.'},None
    versions=sorted({i for r in active(state,RULE) if r.get('company')==co['id'] and (i:=integer(r['values'].get('mapping_version'))) is not None},reverse=True)
    reason='Aucune version de mapping intégralement approuvée pour les comptes et la période.'
    for version in versions:
        rules=version_rules(state,co['id'],version)
        if not rules or any(r.get('status')!='approved' for r in rules):continue
        try:
            result=plan(state,Preview(revision=revision,snapshot_id=snapshot_id,mapping_version=version,confirm_complete=True,confirm_preclosing=True))
        except HTTPException as e:
            if e.status_code not in (409,422):raise
            reason=str(e.detail);continue
        if not result['eligible']:
            reason='; '.join(str(x['code']) for x in result['issues'][:8]);continue
        sid,bid=materialize(state,result)
        return {'status':'created','snapshot_id':sid,'receipt_id':bid,'lines':len(result['statements']),'mapping_version':version},bid
    return {'status':'blocked','reason':reason},None

@router.get('/workspaces/{wid}/statement-builder/receipts/{rid}')
def get_receipt(wid:str,rid:str,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        space,_=c.indexed_read(conn,wid,user);state=json.loads(space['state']);rec=c.record_map(state);pair=rec.get(rid);m=receipt(pair[1]) if pair and pair[0]==BATCH else None
        if not m:fail('Reçu introuvable.',404)
        proof=m['proof'];fresh=source_current(state,m);continuity_current=None
        if proof.get('previous_snapshot_id'):
            try:
                current=continuity(state,context(state,proof['balance_snapshot_id']),proof['previous_snapshot_id']);continuity_current=digest(current)==proof['continuity_digest']
            except HTTPException:continuity_current=False
        return {'receipt':m,'state':'current' if fresh else 'stale','continuity_current':continuity_current,'revision':space['revision']}


def source_current(state,m):
    proof=m['proof']
    try:
        d=plan(state,Preview(revision=0,snapshot_id=proof['balance_snapshot_id'],mapping_version=proof['mapping_version'],confirm_complete=True,confirm_preclosing=True))
        return d['eligible'] and d['proof']['source_digest']==proof['source_digest']
    except HTTPException:return False


def require_current_sources(records,snapshot_ids):
    # Block financial recalculation on stale generated drafts; old manual states unchanged.
    targets=set(snapshot_ids);found=[];state={'rows':defaultdict(list)}
    for code,r in records.values():
        state['rows'][code].append(r)
        m=receipt(r) if code==BATCH else None
        if m and m['statement_snapshot_id'] in targets:found.append(m)
    for m in found:
        if not source_current(state,m):fail('État généré RC15 obsolète : recalculer la balance et créer une nouvelle version.',409)
