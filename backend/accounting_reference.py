"""RC27.2: versioned company accounting profiles and documentary VAT controls.
No legal rate database, tax filing, deductibility determination, or automatic posting.
Profiles are immutable server-created configuration receipts in the existing pilot.
"""
from collections import Counter, defaultdict
from datetime import date
from decimal import Decimal, ROUND_HALF_UP, localcontext
from hashlib import sha256
import json, re
from typing import Literal
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, StrictInt
from . import collaboration as c, business_cycle as b, statement_builder as s
from .sage_intake import new_row
from .write_access import enforce_special
from .accounting_frameworks import BY_CODE, catalogue, compatible, DEFAULT
from .fiscal_reference import FiscalRule, TaxType

router=APIRouter(prefix='/api/collab',tags=['accounting-reference'])
MARK='diavifin.accounting-reference.rc272.v1'
BATCH='imports.batch'; TARGET='accounting.reference_profile.rc272'
HANDOFF='diavifin.accounting-reference-handoff.rc272.v1'; HANDOFF_TARGET='accounting.reference_mapping.rc272'
CLASSES={'1':'Financement permanent','2':'Actif immobilisé','3':'Actif circulant hors trésorerie','4':'Passif circulant hors trésorerie','5':'Trésorerie','6':'Charges','7':'Produits','8':'Résultats','9':'Analytique','0':'Comptes spéciaux'}
REFS=[{'label':'Normes adoptées par le CNC','url':'https://www.finances.gov.ma/fr/Nos-metiers/Pages/cnc-normes.aspx'},{'label':'Avis CNC n° 21 — PCSI actualisé applicable à partir du 01/01/2025','url':'https://www.finances.gov.ma/fr/Pages/detail-actualite.aspx?fiche=6310'},{'label':'CGI 2026 — édition de référence, à compléter par les textes applicables','url':'https://www.finances.gov.ma/Publication/dgi/2025/CGI-2026-FR.pdf'}]

def fail(msg,status=422):raise HTTPException(status,msg)
def digest(x):return sha256(json.dumps(x,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()
def val(row,key):return row['values'].get(key)
def active(row):return not row.get('deleted')
def nonblank(v):return isinstance(v,str) and bool(v.strip())
def record(rec,rid,code,cid):
    p=rec.get(rid)
    if not p or p[0]!=code or not active(p[1]) or p[1].get('company')!=cid:fail('Référence absente ou hors société.')
    return p[1]

def inventory(rec,cid):
    accounts=[r for code,r in rec.values() if code=='accounting.account' and active(r) and r.get('company')==cid]
    if len(accounts)>3000:fail('Plan supérieur à 3 000 comptes.',413)
    counts=Counter(str(val(r,'code')) for r in accounts)
    codes={str(val(r,'code')) for r in accounts};parents={x[:i] for x in codes for i in range(1,len(x)) if x[:i] in codes}
    result=[]
    for r in accounts:
        code=val(r,'code');name=val(r,'name');cls=val(r,'account_class');issues=[]
        syntax=isinstance(code,str) and bool(re.fullmatch(r'[0-9]{1,16}',code)) and (len(code)>=4 or code in parents)
        if not syntax:issues.append('CODE_FORMAT')
        if counts[str(code)]>1:issues.append('DUPLICATE_CODE')
        if not nonblank(name):issues.append('NAME_MISSING')
        if syntax and str(cls)!=code[0]:issues.append('CLASS_MISMATCH')
        if val(r,'parent_id'):
            p=rec.get(val(r,'parent_id')) if isinstance(val(r,'parent_id'),str) else None
            if not p or p[0]!='accounting.account' or not active(p[1]) or p[1].get('company')!=cid or not syntax or not isinstance(val(p[1],'code'),str) or not code.startswith(val(p[1],'code')) or code==val(p[1],'code'):issues.append('PARENT_INCONSISTENT')
        enabled=val(r,'active') not in (False,'false','0',0)
        result.append({'id':r['id'],'code':str(code or ''),'name':str(name or ''),'class':str(cls or ''),'class_label':CLASSES.get(code[0],'') if syntax else '', 'active':enabled,'leaf':str(code) not in parents,'nature':val(r,'nature'),'expected_side':val(r,'expected_side'),'parent_id':val(r,'parent_id'),'source_type':val(r,'source_type'),'issues':issues})
    return sorted(result,key=lambda a:(a['code'],a['id']))

class Strict(BaseModel):model_config=ConfigDict(extra='forbid',str_strip_whitespace=True)
class Mapping(Strict):
    account_id:str=Field(min_length=1,max_length=128)
    bucket:str=Field(min_length=1,max_length=40)
    justification:str=Field(min_length=1,max_length=500)
class Rule(Strict):
    code:str=Field(pattern=r'^[A-Za-z0-9_-]{1,40}$')
    direction:Literal['sale','purchase','both']
    category:Literal['taxable','exempt_with_deduction','exempt_without_deduction','out_of_scope']
    rate:str=Field(pattern=r'^(0(?:\.[0-9]{1,4})?|1(?:\.0{1,4})?)$')
    valid_from:str=Field(min_length=10,max_length=10)
    valid_until:str=Field(min_length=10,max_length=10)
    scope:str=Field(min_length=1,max_length=500)
    legal_reference:str=Field(min_length=1,max_length=500)
class Profile(Strict):
    revision:StrictInt=Field(ge=0,le=2147483646)
    year_id:str=Field(min_length=1,max_length=128)
    standard:Literal['CGNC','CGNC_SIMPLIFIED','PCSI_LEGACY','PCSI_2025','PCEC','PCA','OPCI','OPCVM','OPCC','FPCT','COOPERATIVE','ASSOCIATION','AGRICULTURE','MICROCREDIT','FOOTBALL','COPROPRIETE','OTHER']
    valid_from:str=Field(min_length=10,max_length=10)
    valid_until:str=Field(min_length=10,max_length=10)
    source_reference:str=Field(min_length=1,max_length=500)
    notes:str=Field(default='',max_length=1000)
    mappings:list[Mapping]=Field(default_factory=list,max_length=3000)
    rules:list[Rule]=Field(default_factory=list,max_length=200)
    fiscal_rules:list[FiscalRule]=Field(default_factory=list,max_length=200)
    confirm_documented:bool
class Assignment(Strict):
    line_id:str=Field(min_length=1,max_length=128)
    rule_code:str=Field(min_length=1,max_length=40)
class Handoff(Strict):
    revision:StrictInt=Field(ge=0,le=2147483646)
    profile_id:str=Field(min_length=1,max_length=128)
    snapshot_id:str=Field(min_length=1,max_length=128)
    confirm_mapping:bool
class Review(Strict):
    revision:StrictInt=Field(ge=0,le=2147483646)
    profile_id:str=Field(min_length=1,max_length=128)
    assignments:list[Assignment]=Field(default_factory=list,max_length=5000)


def marker(row):
    if val(row,'target_code') in (TARGET,HANDOFF_TARGET):return True
    raw=val(row,'mapping')
    try:m=json.loads(raw) if isinstance(raw,str) else raw
    except (ValueError,TypeError):return False
    return isinstance(m,dict) and m.get('engine') in (MARK,HANDOFF)

def receipt(row):
    raw=val(row,'mapping');m=json.loads(raw) if isinstance(raw,str) else raw
    if not isinstance(m,dict):raise ValueError('Profil invalide')
    return m

def verify_profiles(rec):
    seen=set();handoffs=[];version_members=defaultdict(set)
    for rid,(code,r) in rec.items():
        if code==s.RULE:version_members[(r.get('company'),s.integer(val(r,'mapping_version')))].add(rid)
        if code!=BATCH or not marker(r):continue
        try:
            m=receipt(r);sig=m['sha256'];key=(r['company'],r['year'],m.get('version'))
            if r['status']!='draft' or not active(r) or m['company_id']!=r['company'] or sig!=digest({k:x for k,x in m.items() if k!='sha256'}):raise ValueError()
            if not isinstance(m['actor_id'],str) or type(m['source_revision']) is not int or m['source_revision']<0:raise ValueError()
            if m['engine']==MARK:
                v=m['version'];body=m['profile']
                if val(r,'target_code')!=TARGET or body['year_id']!=r['year'] or type(v) is not int or v<1 or key in seen:raise ValueError()
                seen.add(key)
            elif m['engine']==HANDOFF:
                if val(r,'target_code')!=HANDOFF_TARGET or m['year_id']!=r['year'] or type(m['mapping_version']) is not int or m['mapping_version']<1:raise ValueError()
                handoffs.append((r,m))
            else:raise ValueError()
        except (ValueError,TypeError,KeyError):raise ValueError('Profil comptable RC27.2 incohérent.')
    used=set()
    for r,m in handoffs:
        try:
            pc,pr=rec[m['profile_id']];pm=receipt(pr);k=(r['company'],m['mapping_version'])
            if pc!=BATCH or pm['engine']!=MARK or pm['sha256']!=m['profile_sha256'] or pr['company']!=r['company'] or pr['year']!=r['year'] or k in used:raise ValueError()
            hashes=m['rule_hashes']
            if not isinstance(hashes,dict) or not hashes or set(hashes)!=version_members[k] or any(digest(rec[i][1])!=h for i,h in hashes.items()):raise ValueError()
            used.add(k)
        except (ValueError,TypeError,KeyError):raise ValueError('Lien de mapping RC27.2 ou règles de synthèse altérés.')

def validate_receipts(previous,records,allowed=None):
    for rid,(code,r) in records.items():
        if code!=BATCH:continue
        old=previous.get(rid);prior=old and old[0]==BATCH and marker(old[1]);now=marker(r)
        if prior and old!=(code,r):fail('Profil ou lien de mapping versionné immuable : créer une nouvelle version.')
        if now and not prior and rid!=allowed:fail('Profil réservé au service référentiel.',403)
    try:verify_profiles(records)
    except ValueError as e:fail(str(e))

def profiles(rec,cid):
    return [(r,receipt(r)) for code,r in rec.values() if code==BATCH and marker(r) and val(r,'target_code')==TARGET and r.get('company')==cid]

def handoffs(rec,cid):
    return [(r,receipt(r)) for code,r in rec.values() if code==BATCH and marker(r) and val(r,'target_code')==HANDOFF_TARGET and r.get('company')==cid]


def prior_profile(rec,cid,year,start):
    """Last documented day before the requested period, scoped to this company.

    An old specialised profile must not silently revert to general CGNC merely
    because a new exercise was opened. A later general profile may supersede it.
    No regulatory applicability is inferred from the sector or legal form.
    """
    past=[(r,m) for r,m in profiles(rec,cid) if r['year']!=year and m['profile']['valid_from']<str(start)]
    if not past:return None
    # ISO dates compare lexically; profiles are dated and immutable.
    from datetime import timedelta
    start_date=b.iso(str(start))
    if not start_date:fail('Date de reference invalide.')
    last=(start_date-timedelta(days=1)).isoformat()
    latest=max(min(m['profile']['valid_until'],last) for _,m in past)
    applicable=[(r,m) for r,m in past if m['profile']['valid_from']<=latest<=m['profile']['valid_until']]
    if len({r['year'] for r,_ in applicable})!=1:fail('Exercices anterieurs chevauchants : documenter le referentiel du nouvel exercice.')
    return max(applicable,key=lambda x:x[1]['version'])


def effective_profile(rec,cid,year,start,end):
    """Newest intersecting version; do not silently fall back across regime changes."""
    matches=[(r,m) for r,m in profiles(rec,cid) if r['year']==year and m['profile']['valid_from']<=str(end) and m['profile']['valid_until']>=str(start)]
    if not matches:
        if any(r['year']==year for r,_ in profiles(rec,cid)):
            fail('Profil de exercice sans couverture de la periode : documenter la version applicable.')
        prior=prior_profile(rec,cid,year,start)
        if prior and prior[1]['profile']['standard']!=DEFAULT:
            fail('Referentiel anterieur non CGNC general : documenter le profil du nouvel exercice ; aucun retour implicite au CGNC.')
        return None
    r,m=max(matches,key=lambda x:x[1]['version'])
    if not m['profile']['valid_from']<=str(start)<=str(end)<=m['profile']['valid_until']:fail('Referentiel partiel ou changement de regime dans la periode : documenter une version couvrant la periode.')
    return r,m

def require_general_model(rec,cid,year,start,end,required=False):
    chosen=effective_profile(rec,cid,year,start,end)
    if chosen is None:
        if required or any(r['year']==year for r,_ in profiles(rec,cid)):fail('Creer un profil comptable documente couvrant toute la periode.')
        return None
    if not compatible(chosen[1]['profile']['standard']):fail('Referentiel specialise documente : moteur de synthese et journal sectoriels non valides. Modele CGNC non applicable automatiquement.')
    return chosen

def period_context(rec,cid,p):
    fy=record(rec,p.year_id,'core.fiscal_year',cid);ys,ye=b.iso(val(fy,'start_date')),b.iso(val(fy,'end_date'));start,end=b.iso(p.valid_from),b.iso(p.valid_until)
    if not all((ys,ye,start,end)) or not ys<=start<=end<=ye:fail('Dates du profil hors exercice.')
    # These boundaries are only for the two standard PCSI versions, not a
    # conclusion about any particular company or exceptional transition.
    if p.standard=='PCSI_2025' and start<date(2025,1,1):fail('PCSI actualisé : date de début antérieure au 01/01/2025.')
    if p.standard=='PCSI_LEGACY' and end>=date(2025,1,1):fail('PCSI antérieur : fin à partir du 01/01/2025 ; documenter séparément une situation exceptionnelle.')
    return start,end

def create_profile(rec,cid,p,actor):
    if not p.confirm_documented:fail('Confirmer la documentation et le contrôle humain des règles.')
    start,end=period_context(rec,cid,p)
    if not compatible(p.standard) and p.mappings:fail('Ce referentiel est documentable mais son mapping sectoriel ne fait pas partie du moteur CGNC actuel.')
    ac={x['id']:x for x in inventory(rec,cid)};seen=set();mappings=[]
    for x in p.mappings:
        a=ac.get(x.account_id)
        if not a or x.account_id in seen or not a['active'] or a['issues'] or x.bucket not in s.BUCKETS and x.bucket!='EXCLUDED':fail('Mapping dupliqué, compte invalide/inactif ou rubrique inconnue.')
        if x.bucket!='EXCLUDED' and not a['leaf']:fail('Affecter uniquement des comptes mouvementables aux rubriques ; documenter les comptes de regroupement comme exclus.')
        seen.add(x.account_id);mappings.append({**x.model_dump(),'account':a})
    seen=set()
    for rule in p.rules:
        a,z=b.iso(rule.valid_from),b.iso(rule.valid_until);rate=Decimal(rule.rate)
        if rule.code in seen or not a or not z or not start<=a<=z<=end:fail('Code règle dupliqué ou dates hors profil.')
        if (rule.category=='taxable')!=(rate>0):fail('Taux strictement positif pour taxable ; zéro explicite pour exonéré/hors champ.')
        seen.add(rule.code)
    from .fiscal_reference import validate_rules
    validate_rules(p.fiscal_rules,start,end)
    body=p.model_dump(exclude={'revision','confirm_documented'});body['fiscal_rules']=sorted(body['fiscal_rules'],key=lambda x:(x['tax_type'],x['code']));body['mappings']=sorted(mappings,key=lambda x:x['account_id']);body['rules']=sorted(body['rules'],key=lambda x:x['code'])
    versions=[m['version'] for r,m in profiles(rec,cid) if r.get('year')==p.year_id];version=max(versions,default=0)+1
    if version>2147483646:fail('Limite de versions atteinte.')
    m={'engine':MARK,'company_id':cid,'version':version,'actor_id':actor,'source_revision':p.revision,'profile':body};m['sha256']=digest(m);return m

def candidates(rec,cid,profile):
    """Invoice-date documentary check. Never a recognition-date VAT report."""
    start,end=profile['valid_from'],profile['valid_until'];year_id=profile['year_id'];report,_,_=b.analyze(rec);items=[];omitted=[]
    children=defaultdict(list)
    for code,r in rec.values():
        if code==b.LINE and active(r) and r.get('company')==cid and isinstance(val(r,'invoice_id'),str):children[val(r,'invoice_id')].append(r)
    for x in report['invoices']:
        rr=rec[x['id']][1]
        if rr.get('company')!=cid or rr.get('year')!=year_id:continue
        if not x['date'] or not x['eligible'] or x['currency']!='MAD':
            if not x['date'] or start<=x['date']<=end:omitted.append({'invoice_id':x['id'],'number':x['number'],'date':x['date'],'reason':'Date absente, pièce non éligible/approuvée ou hors MAD'})
            continue
        if not start<=x['date']<=end:continue
        for row in children[x['id']]:
            v=row['values'];qty,price,disc,rate=[b.d(v.get(k)) for k in ('quantity','unit_price','discount_rate','tax_rate')]
            # Eligible business invoice already checked these. Recalculate to the same precision.
            if any(z is None for z in (qty,price,disc,rate)):fail('Incohérence source : recalculer la pièce.')
            with localcontext() as ctx:
                ctx.prec=50;net=(qty*price*(1-disc)).quantize(b.Q,rounding=ROUND_HALF_UP);vat=(net*rate).quantize(b.Q,rounding=ROUND_HALF_UP)
            sign=-1 if x['kind']=='credit_note' else 1
            items.append({'line_id':row['id'],'invoice_id':x['id'],'number':x['number'],'date':x['date'],'direction':x['direction'],'kind':x['kind'],'label':str(v.get('label') or ''),'base':b.fmt(net*sign),'rate':b.fmt(rate),'vat':b.fmt(vat*sign)})
    if len(items)>5000:fail('Plus de 5 000 lignes : créer un profil de dates plus court.',413)
    return sorted(items,key=lambda x:(x['date'],x['invoice_id'],x['line_id'])),omitted

def audit(rec,cid,profile,assignments):
    by={x['code']:x for x in profile['rules']};selected={}
    lines,excluded=candidates(rec,cid,profile);ids={x['line_id'] for x in lines}
    orphan_lines=[]
    for code,r in rec.values():
        if code!=b.LINE or not active(r) or r.get('company')!=cid or r.get('year')!=profile['year_id']:continue
        parent=rec.get(val(r,'invoice_id')) if isinstance(val(r,'invoice_id'),str) else None
        if not parent or parent[0]!=b.INV or not active(parent[1]) or parent[1].get('company')!=cid or parent[1].get('year')!=r.get('year'):orphan_lines.append(r['id'])
    for a in assignments:
        if a.line_id not in ids or a.line_id in selected or a.rule_code not in by:fail('Affectation de règle inconnue, hors période ou dupliquée.')
        selected[a.line_id]=a.rule_code
    totals=defaultdict(lambda:{'net':b.ZERO,'vat':b.ZERO,'matched':0,'unresolved':0});counts=Counter()
    for x in lines:
        rule=by.get(selected.get(x['line_id']));state='UNASSIGNED';expected=None
        if rule:
            if rule['direction'] not in ('both',x['direction']) or not rule['valid_from']<=x['date']<=rule['valid_until']:state='RULE_NOT_APPLICABLE'
            else:
                rate=Decimal(rule['rate']);net=Decimal(x['base']);expected=(net*rate).quantize(b.Q,rounding=ROUND_HALF_UP)
                state='RATE_MATCH' if rate==Decimal(x['rate']) and expected==Decimal(x['vat']) else 'RATE_MISMATCH'
        x.update(rule_code=rule['code'] if rule else None,category=rule['category'] if rule else None,expected_vat=b.fmt(expected),difference=b.fmt(Decimal(x['vat'])-expected) if expected is not None else None,control=state)
        g=totals[x['direction']];g['net']+=Decimal(x['base']);g['vat']+=Decimal(x['vat']);g['matched' if state=='RATE_MATCH' else 'unresolved']+=1;counts[state]+=1
    maps={x['account_id']:x for x in profile['mappings']};accounts=[]
    for a in inventory(rec,cid):
        m=maps.get(a['id']);status='UNMAPPED'
        if not a['active']:status='INACTIVE'
        elif a['issues']:status='ACCOUNT_ISSUE'
        elif m:status='MAPPED' if m['account']==a else 'REFERENCE_CHANGED'
        if a['active'] and not compatible(profile['standard']):status='SECTORAL_MODEL_REQUIRED'
        accounts.append({**a,'bucket':m['bucket'] if m else None,'mapping_control':status})
    gone=sorted(set(maps)-{a['id'] for a in accounts})
    return {'lines':lines,'excluded_invoices':excluded,'orphan_line_ids':sorted(orphan_lines),'counts':dict(counts),'totals':[{'direction':key,'net':b.fmt(g['net']),'vat':b.fmt(g['vat']),'matched':g['matched'],'unresolved':g['unresolved']} for key,g in sorted(totals.items())], 'accounts':accounts,'missing_mapped_accounts':gone,'note':'Contrôle documentaire des factures approuvées à leur date de pièce. Avoirs signés négativement. Taux concordant ne signifie pas TVA exigible, déductible ou légalement applicable. Aucun solde fiscal, aucune déclaration, aucune transmission Sage.'}

@router.get('/workspaces/{wid}/accounting-reference')
def options(wid:str,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        space,role=c.indexed_read(conn,wid,user);rec=c.record_map(json.loads(space['state']));cid=space['company_id'];verify_profiles(rec)
        from .framework_readiness import report
        return {'framework_readiness':report(rec,cid),'role':role,'revision':space['revision'],'company_id':cid,'years':[{'id':r['id'],'label':val(r,'label'),'start':val(r,'start_date'),'end':val(r,'end_date')} for code,r in rec.values() if code=='core.fiscal_year' and active(r) and r.get('company')==cid],'accounts':inventory(rec,cid),'buckets':[{'code':k,'label':v[0]} for k,v in s.BUCKETS.items()]+[{'code':'EXCLUDED','label':'Exclusion documentée'}],'profiles':[{'id':r['id'],**m} for r,m in profiles(rec,cid)],'snapshots':[{'id':r['id'],'label':val(r,'label'),'year_id':r['year']} for code,r in rec.values() if code=='accounting.balance_snapshot' and active(r) and r.get('company')==cid], 'handoffs':[{'id':r['id'],**m} for r,m in handoffs(rec,cid)],'references':REFS,'frameworks':catalogue(),'default_framework':DEFAULT}

class Carryover(Strict):
    revision:StrictInt=Field(ge=0,le=2147483646)
    source_profile_id:str=Field(min_length=1,max_length=128)
    target_year_id:str=Field(min_length=1,max_length=128)

@router.post('/workspaces/{wid}/accounting-reference/carryover-preview',dependencies=[Depends(c.write_guard)])
def carryover_preview(wid:str,p:Carryover,user=Depends(c.require_user)):
    from .framework_readiness import carryover
    with c.engine().begin() as conn:
        space,role=c.indexed_read(conn,wid,user)
        if role!='reviewer':fail('Reprise de referentiel reservee au controleur.',403)
        enforce_special(conn,wid,user,'configuration');enforce_special(conn,wid,user,'imports')
        if p.revision!=space['revision']:fail('Revision obsolete.',409)
        rec=c.record_map(json.loads(space['state']));verify_profiles(rec)
        result=carryover(rec,space['company_id'],p.source_profile_id,p.target_year_id)
        result['revision']=space['revision'];result['sha256']=digest(result);return result

class FiscalLookup(Strict):
    revision:StrictInt=Field(ge=0,le=2147483646)
    year_id:str=Field(min_length=1,max_length=128)
    date:str=Field(min_length=10,max_length=10)
    tax_type:TaxType
    code:str=Field(pattern=r'^[A-Za-z0-9_-]{1,40}$')
    direction:Literal['sale','purchase']|None=None

@router.post('/workspaces/{wid}/accounting-reference/fiscal-lookup',dependencies=[Depends(c.write_guard)])
def fiscal_lookup(wid:str,p:FiscalLookup,user=Depends(c.require_user)):
    from .fiscal_reference import resolve
    with c.engine().begin() as conn:
        space,_=c.indexed_read(conn,wid,user)
        if p.revision!=space['revision']:fail('Revision obsolete.',409)
        rec=c.record_map(json.loads(space['state']))
        result=resolve(rec,space['company_id'],p.year_id,p.date,p.tax_type,p.code,p.direction)
        result['revision']=space['revision'];result['sha256']=digest(result);return result

@router.post('/workspaces/{wid}/accounting-reference/profiles',dependencies=[Depends(c.write_guard)])
def save(wid:str,p:Profile,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        space,role=c.lock_workspace(conn,wid,user)
        if role!='reviewer':fail('Configuration réservée au contrôleur.',403)
        enforce_special(conn,wid,user,'configuration');enforce_special(conn,wid,user,'imports')
        if p.revision!=space['revision']:fail('Révision obsolète : actualiser.',409)
        state=json.loads(space['state']);rec=c.record_map(state);cid=space['company_id']
        from .annual_close import locks
        if locks(rec,cid,p.year_id):fail('Referentiel de exercice verrouille : aucun changement de regime apres verrou annuel.',409)
        m=create_profile(rec,cid,p,user['id']);r=new_row(cid,p.year_id,{'format':'other','target_code':TARGET,'mapping':c.dumps(m),'row_count':len(p.mappings)+len(p.rules)+len(p.fiscal_rules),'error_count':0,'state':'completed','source_type':'manual'})
        state['rows'].setdefault(BATCH,[]).append(r);result=c.commit_workspace(conn,space,role,user,state,server_reference_batch_id=r['id']);return {'id':r['id'],'version':m['version'],'sha256':m['sha256'],'revision':result['revision']}

@router.post('/workspaces/{wid}/accounting-reference/review',dependencies=[Depends(c.write_guard)])
def review(wid:str,p:Review,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        space,_=c.indexed_read(conn,wid,user)
        if p.revision!=space['revision']:fail('Révision obsolète : actualiser.',409)
        rec=c.record_map(json.loads(space['state']));cid=space['company_id'];r=record(rec,p.profile_id,BATCH,cid)
        if val(r,'target_code')!=TARGET:fail('Profil introuvable.',404)
        verify_profiles(rec);m=receipt(r);fy=record(rec,m['profile']['year_id'],'core.fiscal_year',cid)
        ys,ye=b.iso(val(fy,'start_date')),b.iso(val(fy,'end_date'))
        if not ys or not ye or not str(ys)<=m['profile']['valid_from']<=m['profile']['valid_until']<=str(ye):fail('Exercice modifié : profil hors période, créer une nouvelle version.',409)
        result=audit(rec,cid,m['profile'],p.assignments);result.update(profile_id=r['id'],profile_version=m['version'],profile_sha256=m['sha256'],source_revision=space['revision']);result['sha256']=digest(result);return result


def mapping_inputs(state,rec,cid,profile_id,snapshot_id):
    r=record(rec,profile_id,BATCH,cid)
    if val(r,'target_code')!=TARGET:fail('Profil introuvable.',404)
    m=receipt(r);p=m['profile'];ctx=s.context(state,snapshot_id)
    snap,co,fy,period,start,end,ys,ye,currency,lines,accounts=ctx
    if co['id']!=cid or fy['id']!=p['year_id'] or currency!='MAD' or not p['valid_from']<=str(start)<=str(end)<=p['valid_until']:fail('Balance hors société, devise ou période du profil.')
    if b.truth(val(period,'closed')) or b.truth(val(fy,'closed')):fail('Période ou exercice clôturé.')
    inv={x['id']:x for x in inventory(rec,cid)};maps={x['account_id']:x for x in p['mappings']};selected=[];errors=[]
    for aid in sorted(accounts):
        a=inv.get(aid);mapping=maps.get(aid)
        if not a or not mapping or mapping['bucket'] not in s.BUCKETS or mapping['account']!=a or a['issues'] or not a['active'] or not a['leaf']:errors.append(accounts[aid]['values']['code'])
        else:selected.append(mapping)
    if errors:fail('Comptes de la balance sans affectation exploitable ou modifiés : '+', '.join(errors[:25])+('…' if len(errors)>25 else ''))
    return m,ctx,selected

@router.post('/workspaces/{wid}/accounting-reference/mapping',dependencies=[Depends(c.write_guard)])
def apply_mapping(wid:str,p:Handoff,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        space,role=c.lock_workspace(conn,wid,user)
        if role!='reviewer':fail('Création de mapping réservée au contrôleur.',403)
        enforce_special(conn,wid,user,'configuration');enforce_special(conn,wid,user,'imports')
        if p.revision!=space['revision']:fail('Révision obsolète : actualiser.',409)
        if not p.confirm_mapping:fail('Confirmer le rapprochement des affectations et de la balance.')
        state=json.loads(space['state']);rec=c.record_map(state);cid=space['company_id'];verify_profiles(rec)
        m,ctx,selected=mapping_inputs(state,rec,cid,p.profile_id,p.snapshot_id)
        snap,co,fy,period,start,end,*_=ctx
        current=require_general_model(rec,cid,fy['id'],start,end,required=True)
        if current[0]['id']!=p.profile_id:fail('Utiliser la version comptable applicable la plus recente.',409)
        if any(h['profile_id']==p.profile_id and h['balance_snapshot_id']==p.snapshot_id for _,h in handoffs(rec,cid)):fail('Ce profil est déjà associé à cette balance : utiliser la version existante.',409)
        version=s.next_version(state,s.RULE,'mapping_version',lambda r:r.get('company')==cid);hashes={}
        for a in selected:
            spec=s.BUCKETS[a['bucket']];row=new_row(cid,'',{'account_id':a['account_id'],'statement_type':spec[1],'line_code':a['bucket'],'sign_multiplier':spec[3],'allocation_ratio':'1','mapping_version':version,'valid_from':str(start),'valid_until':str(end),'source_type':'manual'})
            state['rows'].setdefault(s.RULE,[]).append(row);hashes[row['id']]=digest(row)
        h={'engine':HANDOFF,'company_id':cid,'year_id':fy['id'],'actor_id':user['id'],'source_revision':space['revision'],'profile_id':p.profile_id,'profile_sha256':m['sha256'],'balance_snapshot_id':p.snapshot_id,'mapping_version':version,'rule_hashes':hashes};h['sha256']=digest(h)
        r=new_row(cid,fy['id'],{'period_id':period['id'],'format':'other','target_code':HANDOFF_TARGET,'mapping':c.dumps(h),'row_count':len(hashes),'error_count':0,'state':'completed','source_type':'manual'});state['rows'].setdefault(BATCH,[]).append(r)
        result=c.commit_workspace(conn,space,role,user,state,server_reference_batch_id=r['id']);return {'id':r['id'],'mapping_version':version,'rules':len(hashes),'revision':result['revision'],'sha256':h['sha256']}

def require_current_handoff(state,cid,version,snapshot_id):
    # The existing RC15 generator consumes the same rows; reference changes
    # must not silently turn a once-reviewed mapping into a different mapping.
    rec=c.record_map(state)
    for _,h in handoffs(rec,cid):
        if h['mapping_version']!=version:continue
        if h['balance_snapshot_id']!=snapshot_id:fail('Version de mapping réservée à sa balance source.',409)
        _,ctx,_=mapping_inputs(state,rec,cid,h['profile_id'],snapshot_id)
        _,_,fy,_,start,end,*_=ctx
        chosen=require_general_model(rec,cid,fy['id'],start,end,required=True)
        if chosen[0]['id']!=h['profile_id']:fail('Mapping issu d une version comptable obsolete : creer un nouveau lien.',409)
        return h['sha256']
    _,_,fy,_,start,end,*_=s.context(state,snapshot_id)
    if require_general_model(rec,cid,fy['id'],start,end):fail('Utiliser le mapping protege du referentiel comptable applicable.',409)
    return None
