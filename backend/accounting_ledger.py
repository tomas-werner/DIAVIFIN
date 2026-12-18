"""RC22: controlled double-entry journal on existing pilot records (not a certified ledger).
Uncontrolled historic records remain separate; no inferred opening balances or tax rules.
"""
from collections import defaultdict, Counter
from datetime import datetime, timezone
from decimal import Decimal
from typing import Literal
from uuid import uuid4
import csv, io, json, re
from fastapi import APIRouter, Depends, HTTPException, Query, Request as HttpRequest
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field, StrictInt
from . import collaboration as c
from .business_cycle import iso, truth, d, fmt, sid

router=APIRouter(prefix='/api/collab',tags=['accounting-ledger'])
ENTRY='accounting.journal_entry'; LINE='accounting.journal_line'; ACCOUNT='accounting.account'; JOURNAL='accounting.journal'; FY='core.fiscal_year'; PERIOD='core.period'; COMPANY='core.company'
# Deliberately limited starter, not a complete or company-specific CGNC/PCSI.
STARTER=[('1111','Capital social','equity','credit'),('1481','Emprunts auprès des établissements de crédit','liability','credit'),('2311','Terrains nus','asset','debit'),('2355','Matériel informatique','asset','debit'),('3421','Clients','asset','debit'),('3411','Avances et acomptes versés aux fournisseurs','asset','debit'),('34551','TVA récupérable sur immobilisations','asset','debit'),('34552','TVA récupérable : intitulé selon plan applicable','asset','debit'),('4411','Fournisseurs','liability','credit'),('4421','Avances et acomptes reçus des clients','liability','credit'),('4455','TVA facturée','liability','credit'),('4456','TVA due','liability','credit'),('5111','Chèques à encaisser ou à l’encaissement','asset','debit'),('5141','Banques (soldes débiteurs)','asset','debit'),('5161','Caisses','asset','debit'),('5541','Banques (soldes créditeurs)','liability','credit'),('6111','Achats de marchandises','expense','debit'),('6131','Locations et charges locatives','expense','debit'),('6171','Rémunérations du personnel','expense','debit'),('7111','Ventes de marchandises','income','credit'),('7121','Ventes de biens produits au Maroc','income','credit'),('7124','Ventes de services produits au Maroc','income','credit')]
# PCSI 2022 selected subdivisions; user opts in, existing codes never overwritten.
PCSI=[('34553','TVA récupérable sur dépenses de fonctionnement','asset','debit'),('34581','TVA à régulariser sur avances acquéreurs','asset','debit'),('44581','TVA à régulariser sur acomptes reçus','liability','credit'),('51111','Chèques en portefeuille','asset','debit'),('51112','Chèques à l’encaissement','asset','debit'),('71211','Ventes de logements','income','credit'),('71212','Ventes de terrains lotis','income','credit'),('71213','Ventes de locaux d’activité','income','credit'),('71218','Ventes autres biens produits','income','credit'),('71241','Prestations de services','income','credit'),('71244','Loyers','income','credit')]
JOURNALS=[('AC','Achats','purchase'),('VT','Ventes','sale'),('BQ','Banque','bank'),('CA','Caisse','cash'),('OD','Opérations diverses','general'),('AN','À-nouveaux','opening')]
AXES={'project_id':'core.project','cost_center_id':'core.cost_center','establishment_id':'core.establishment'}
ZERO=Decimal(0)
MANUAL_LINE_LIMIT = 200
SAGE_LINE_LIMIT = 4000
def valid_journal_code(code):
    """Preserve distinct journal codes. Only single internal ASCII spaces."""
    return (isinstance(code, str) and 1 <= len(code) <= 16
            and re.fullmatch(r'[A-Z0-9_-]+(?: [A-Z0-9_-]+)*', code) is not None)


def fail(msg,code=422):raise HTTPException(code,msg)
def managed(r):return r.get('ledger_version')==1 and type(r.get('ledger_version')) is int
def active(r):return r is not None and not r.get('deleted')
def text(v,limit=250):return isinstance(v,str) and 0<len(v.strip())<=limit and len(v)<=limit and not any(ord(ch)<32 for ch in v)
def amount(v):
    n=d(v)
    if n is None or n<0 or n>Decimal('900719925474.09') or n!=n.quantize(Decimal('.01')):fail('Montant positif ou nul, deux décimales au maximum.')
    return n

def row(code,records,rid,cid,year=None):
    p=records.get(sid(rid));r=p[1] if p and p[0]==code else None
    if not active(r) or (r['id']!=cid if code==COMPANY else r.get('company')!=cid) or (year is not None and r.get('year')!=year):fail('Référence comptable absente ou hors société/exercice.')
    return r

def val(r,k):return r['values'].get(k)
def line_axes(records, values, company, new_assignment=False):
    """Explicit assignments only; never infer an axis from a project or invoice."""
    axes={}
    for field,form in AXES.items():
        rid=values.get(field)
        if rid is None or rid=='':continue
        if not isinstance(rid,str) or len(rid)>128:fail('Identifiant analytique invalide.')
        ref=row(form,records,rid,company)
        if ref.get('year') not in (None,'') or not text(val(ref,'code'),200):fail('Référentiel analytique invalide.')
        if new_assignment and form!='core.project' and val(ref,'active') in (False,'false','0',0):fail('Axe analytique inactif pour une nouvelle affectation.')
        axes[field]=rid
    return axes

def group(records):
    entries={rid:r for rid,(code,r) in records.items() if code==ENTRY and managed(r) and active(r)}
    lines=defaultdict(list)
    for rid,(code,r) in records.items():
        if code==LINE and active(r) and sid(val(r,'entry_id')) in entries:lines[val(r,'entry_id')].append(r)
    return entries,lines

def context(records,e,require_open=False):
    cid,y=e.get('company'),e.get('year');v=e['values'];co=row(COMPANY,records,cid,cid);fy=row(FY,records,y,cid);p=row(PERIOD,records,v.get('period_id'),cid,y);j=row(JOURNAL,records,v.get('journal_id'),cid)
    start,end=iso(val(fy,'start_date')),iso(val(fy,'end_date'));ps,pe=iso(val(p,'start_date')),iso(val(p,'end_date'));dt=iso(v.get('accounting_date'))
    if val(co,'currency_code')!='MAD':fail('Saisie contrôlée RC22 disponible en MAD uniquement.')
    if not all((start,end,ps,pe,dt)) or not start<=ps<=dt<=pe<=end or val(p,'fiscal_year_id')!=y:fail('Date hors période ou exercice invalide.')
    if require_open:
        from .annual_close import locks
        from .accounting_reference import require_general_model
        require_general_model(records,cid,y,dt,dt)
        if locks(records,cid,y):fail('Journal annuel verrouille par RC31.3.',409)
        if truth(val(fy,'closed')) or any(code==PERIOD and active(r) and r.get('company')==cid and r.get('year')==y and truth(val(r,'closed')) and iso(val(r,'start_date')) and iso(val(r,'end_date')) and iso(val(r,'start_date'))<=dt<=iso(val(r,'end_date')) for code,r in records.values()):fail('Exercice ou période clôturée.')
    opening=val(j,'code')=='AN' or val(j,'journal_type')=='opening'
    if opening and dt!=start:fail('Les à-nouveaux doivent être datés du premier jour de l’exercice.')
    return j,opening

def validate_entry(records,e,ls,require_open=False):
    j,opening=context(records,e,require_open);v=e['values'];cid,y=e['company'],e['year']
    if not text(v.get('entry_number'),80) or not text(v.get('label')) or not text(v.get('piece_reference'),120):fail('Numéro, pièce justificative et libellé obligatoires.')
    if v.get('piece_date') and (not iso(v['piece_date']) or iso(v['piece_date'])>iso(v['accounting_date'])):fail('Date de pièce invalide ou postérieure à la date comptable.')
    if v.get('posting_state')!=('posted' if e['status']=='approved' else 'draft'):fail('État de comptabilisation incohérent.')
    # Only the dedicated Sage path may create a provenance marker. Reversals
    # are checked against the original's exact inverse by validate_guard.
    original = records.get(sid(e.get('ledger_reversal_of')))
    imported = e.get('sage_source') or (original and original[0]==ENTRY and original[1].get('sage_source'))
    limit = SAGE_LINE_LIMIT if imported else MANUAL_LINE_LIMIT
    if not 2 <= len(ls) <= limit:
        fail(f'Une écriture exige entre 2 et {limit} lignes actives.')
    if require_open:
        accounts = [r for code,r in records.values() if code==ACCOUNT and active(r) and r.get('company')==cid]
        code_counts = Counter(val(r,'code') for r in accounts if isinstance(val(r,'code'),str))
    totals=[ZERO,ZERO];ids=set();nums=set()
    for l in ls:
        w=l['values'];aid=w.get('account_id');a=row(ACCOUNT,records,aid,cid);ac=val(a,'code');no=w.get('line_number')
        if not managed(l) or l['company']!=cid or l['year']!=y or l['status']!=e['status'] or type(no) is not int or no<1 or no in nums:fail('Lignes et statut de l’écriture incohérents.')
        if require_open and (not isinstance(ac,str) or code_counts[ac]!=1):fail('Code de compte ambigu.')
        if not isinstance(ac,str) or not re.fullmatch('[1-8][0-9]{3,15}',ac) or l.get('ledger_account_code')!=ac or (val(a,'account_class') not in (None,'',ac[0])):fail('Compte CGNC non reconnu ou code modifié.')
        if opening and ac[0] not in '12345':fail('Les à-nouveaux sont réservés aux classes de bilan 1 à 5.')
        if require_open and aid not in ids and (val(a,'active') is False or str(val(a,'active')).lower() in ('false','0') or any(r['id']!=aid and (val(r,'parent_id')==aid or (isinstance(val(r,'code'),str) and val(r,'code').startswith(ac) and len(val(r,'code'))>len(ac))) for r in accounts)):fail('Compte inactif ou compte collectif non mouvementable.')
        line_axes(records,w,cid,require_open and not e.get('ledger_reversal_of'))
        de,cr=amount(w.get('debit')),amount(w.get('credit'))
        if (de>0)==(cr>0) or not text(w.get('label')):fail('Une seule colonne débit/crédit positive par ligne et libellé obligatoire.')
        ids.add(aid);nums.add(no);totals[0]+=de;totals[1]+=cr
    if len(ids)<2 or totals[0]!=totals[1] or totals[0]<=0:fail('Écriture déséquilibrée ou sans contrepartie distincte.')
    if nums!=set(range(1,len(ls)+1)):fail('Numérotation des lignes discontinue.')
    return j,opening,totals[0]

def validate_guard(previous,records,operation=None):
    """Called for EVERY shared write, including generic snapshot/record routes.
    Only dedicated endpoint can change controlled records. Legacy remains separate.
    """
    from .accounting_proposals import verify_mark
    verify_mark(previous,records,operation)
    from .asset_register import guard as asset_guard
    asset_guard(previous,records,operation)
    from .closing_operations import guard as closing_guard
    closing_guard(previous,records,operation)
    from .year_end_operations import guard as year_end_guard
    year_end_guard(previous,records,operation)
    old_e,old_l=group(previous);entries,lines=group(records)
    controlled=set(old_e)|set(entries)
    for code,r in records.values():
        if code==LINE and managed(r) and active(r) and sid(val(r,'entry_id')) not in entries:fail('Ligne contrôlée sans écriture active.')
    if not controlled and not any(code in (ENTRY,LINE) and managed(r) for code,r in records.values()):return
    changed={rid for rid,p in records.items() if previous.get(rid)!=p}
    target,action=operation or (None,None)
    imported = target if action=='sage_import' and isinstance(target,frozenset) else frozenset()
    if action=='sage_import' and (not imported or not imported<=set(entries) or imported & set(old_e)):
        fail('Lot Sage controle invalide.')
    for rid,(code,r) in records.items():
        prior=previous.get(rid); old_mark=prior[1].get('sage_source') if prior else None; mark=r.get('sage_source')
        if old_mark is not None and (mark!=old_mark or (rid==target and action=='edit')):fail('Provenance Sage immuable : retirer plutot que modifier.')
        if mark is not None and (code!=ENTRY or not managed(r) or not isinstance(mark,dict) or (old_mark is None and rid not in imported)):
            fail('Provenance Sage reservee au serveur.')
    for rid in changed:
        code,r=records[rid];old=previous.get(rid)
        if code not in (ENTRY,LINE):continue
        eid=rid if code==ENTRY else sid(val(r,'entry_id'))
        old_eid=rid if code==ENTRY else sid(val(old[1],'entry_id')) if old else ''
        protected=managed(r) or (old and managed(old[1])) or eid in controlled or old_eid in controlled
        if not protected and controlled:fail('Les anciennes écritures non contrôlées restent en consultation; utiliser le journal contrôlé pour les nouvelles opérations.')
        if protected and (not operation or (eid!=target and eid not in imported) or not managed(r) or (old and (not managed(old[1]) or eid in imported))):fail('Utiliser le volet de saisie comptable contrôlée pour cette écriture.')
    for rid,(code,r) in previous.items():
        if managed(r) and code in (ENTRY,LINE) and rid not in records:fail('Suppression physique d’une écriture contrôlée interdite.')
    # Freeze identifiers/date ranges of referenced entities, but permit period closing and account deactivation.
    protected_refs=defaultdict(set)
    for e in old_e.values():
        protected_refs[e['company']].add('currency_code');protected_refs[e['year']].update(('start_date','end_date'))
        protected_refs[val(e,'period_id')].update(('start_date','end_date','fiscal_year_id'))
        protected_refs[val(e,'journal_id')].update(('code','journal_type'))
    for ls in old_l.values():
        for l in ls:
            protected_refs[val(l,'account_id')].update(('code','account_class'))
            for k in AXES:
                if val(l,k):protected_refs[val(l,k)].add('code')
    for rid,keys in protected_refs.items():
        if rid not in changed:continue
        a=previous.get(rid);b=records.get(rid)
        if not b or not active(b[1]) or any(val(a[1],k)!=val(b[1],k) for k in keys):fail('Référentiel utilisé par une écriture contrôlée : identité verrouillée.')
    if controlled:
        for rid in changed:
            code,r=records[rid];old=previous.get(rid)
            if code in (FY,PERIOD) and old and truth(val(old[1],'closed')) and (not truth(val(r,'closed')) or r.get('deleted')):fail('Réouverture d’une période clôturée non autorisée dans le journal contrôlé.')
    # Include legacy numbers to prevent collision with controlled numbers.
    seen=Counter((r.get('company'),r.get('year'),sid(val(r,'journal_id')),sid(val(r,'entry_number')).strip().casefold()) for code,r in records.values() if code==ENTRY and active(r))
    reversals=Counter()
    for eid,e in entries.items():
        key=(e['company'],e['year'],val(e,'journal_id'),val(e,'entry_number').strip().casefold())
        if seen[key]>1:fail('Numéro d’écriture en double dans ce journal et cet exercice.')
        validate_entry(records,e,lines[eid],(eid==target or eid in imported) and action not in ('retire','return'))
        orig=e.get('ledger_reversal_of')
        if orig:
            reversals[orig]+=1
            other=entries.get(orig)
            if not other or other['status']!='approved' or other.get('ledger_reversal_of') or iso(val(e,'accounting_date'))<iso(val(other,'accounting_date')):fail('Contrepassation invalide.')
            sig=lambda ls,rev:Counter((val(l,'account_id'),val(l,'auxiliary_code') or '',tuple(val(l,k) or '' for k in AXES),amount(val(l,'credit' if rev else 'debit')),amount(val(l,'debit' if rev else 'credit'))) for l in ls)
            if sig(lines[eid],False)!=sig(lines[orig],True):fail('Contrepassation : inversion exacte des lignes obligatoire.')
    if any(n>1 for n in reversals.values()):fail('Une contrepassation active existe déjà.')

class StrictModel(BaseModel):model_config=ConfigDict(extra='forbid')
class EntryLine(StrictModel):
    account_id:str=Field(min_length=1,max_length=128);label:str=Field(min_length=1,max_length=250);debit:str=Field(max_length=32);credit:str=Field(max_length=32)
    auxiliary_code:str=Field(default='',max_length=120);cheque_number:str=Field(default='',max_length=80);matching_code:str=Field(default='',max_length=80)
    project_id:str=Field(default='',max_length=128);cost_center_id:str=Field(default='',max_length=128);establishment_id:str=Field(default='',max_length=128)
class EntryInput(StrictModel):
    revision:StrictInt=Field(ge=0,le=2147483646);year_id:str=Field(min_length=1,max_length=128);period_id:str=Field(min_length=1,max_length=128);journal_id:str=Field(min_length=1,max_length=128);accounting_date:str=Field(min_length=10,max_length=10);piece_date:str=Field(default='',max_length=10);piece_reference:str=Field(min_length=1,max_length=120);entry_number:str=Field(min_length=1,max_length=80);label:str=Field(min_length=1,max_length=250);lines:list[EntryLine]=Field(min_length=2,max_length=MANUAL_LINE_LIMIT)

class SageEntryInput(EntryInput):
    """Server-only input. The public entry endpoints retain EntryInput."""
    lines: list[EntryLine] = Field(min_length=2, max_length=SAGE_LINE_LIMIT)

class Action(StrictModel):
    revision:StrictInt=Field(ge=0,le=2147483646);action:Literal['submit','review','approve','return','retire']
class Reversal(StrictModel):
    revision:StrictInt=Field(ge=0,le=2147483646);year_id:str=Field(min_length=1,max_length=128);period_id:str=Field(min_length=1,max_length=128);journal_id:str=Field(min_length=1,max_length=128);accounting_date:str=Field(min_length=10,max_length=10);entry_number:str=Field(min_length=1,max_length=80);piece_reference:str=Field(min_length=1,max_length=120);label:str=Field(min_length=1,max_length=250)
class Reference(StrictModel):
    revision:StrictInt=Field(ge=0,le=2147483646);kind:Literal['starter','pcsi','account','journal'];code:str=Field(default='',max_length=16);name:str=Field(default='',max_length=160);nature:Literal['asset','liability','equity','expense','income','other']='other';journal_type:Literal['purchase','sale','bank','cash','general','opening']='general'

def stamp():return datetime.now(timezone.utc).isoformat()
def mk(cid,y,v,**extra):return dict(id=str(uuid4()),company=cid,year=y,values=v,status='draft',version=1,created=stamp(),updated=stamp(),**extra)
def touch(r):r['updated']=stamp();r['version']=r.get('version',0)+1

def locked(conn,wid,user,revision,*,request:HttpRequest):
    # A membership or session may expire while the request waits for the
    # workspace. Always recheck the cookie and MFA under the account lock.
    space,role=c.lock_workspace(conn,wid,user)
    c.lock_accounts(conn,user['id'])
    c.live_session(conn,request,user)
    if role not in ('editor','reviewer'):fail('Lecture seule.',403)
    if space['revision']!=revision:fail('Dossier modifié : actualiser avant de continuer.',409)
    state=json.loads(space['state']);return space,role,state,c.record_map(state)

def commit(conn,space,role,user,state,eid,action):return c.commit_workspace(conn,space,role,user,state,ledger_operation=(eid,action))['revision']

def build_entry(state,rec,cid,b,old=None,orig=None):
    v={k:getattr(b,k) for k in ('period_id','journal_id','accounting_date','piece_reference','entry_number','label','piece_date')};v.update(posting_state='draft',source_type='manual')
    if old:
        if old['year']!=b.year_id or old['status']!='draft' or old.get('ledger_reversal_of') or old.get('rc27_proposal') or old.get('rc273_asset_proposal') or old.get('rc275_closing_proposal') or old.get('rc318_year_end_proposal') or old.get('sage_source'):fail('Seul un brouillon ordinaire du même exercice est modifiable.')
        for l in state['rows'].get(LINE,[]):
            if active(l) and val(l,'entry_id')==old['id']:l['deleted']=True;touch(l)
        e=old;e['values']=v;touch(e)
    else:
        e=mk(cid,b.year_id,v,ledger_version=1)
        if orig:e['ledger_reversal_of']=orig
        state['rows'].setdefault(ENTRY,[]).append(e)
    for i,x in enumerate(b.lines,1):
        a=row(ACCOUNT,rec,x.account_id,cid);lv=x.model_dump();lv={k:v for k,v in lv.items() if k not in AXES or v};lv.update(entry_id=e['id'],line_number=i,debit=fmt(amount(x.debit)),credit=fmt(amount(x.credit)),source_type='manual')
        state['rows'].setdefault(LINE,[]).append(mk(cid,b.year_id,lv,ledger_version=1,ledger_account_code=val(a,'code'),ledger_account_name=val(a,'name') or ''))
    return e

@router.post('/workspaces/{wid}/accounting-ledger/references',dependencies=[Depends(c.write_guard)])
def references(wid:str,b:Reference,request: HttpRequest, user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        space,role,state,rec=locked(conn,wid,user,b.revision,request=request)
        if role!='reviewer':fail('Référentiel réservé au contrôleur.',403)
        cid=space['company_id'];row(COMPANY,rec,cid,cid)
        made=0
        def add(kind,v):
            nonlocal made
            if any(code==kind and active(r) and val(r,'code')==v['code'] for code,r in rec.values()):
                if b.kind in ('starter','pcsi'):return
                fail('Code déjà présent.')
            state['rows'].setdefault(kind,[]).append(mk(cid,'',v));made+=1
        if b.kind in ('starter','pcsi'):
            for ac,name,nature,side in STARTER+(PCSI if b.kind=='pcsi' else []):
                if ac=='34552' and b.kind=='pcsi':name='TVA récupérable sur travaux de construction ou de lotissement'
                add(ACCOUNT,dict(code=ac,name=name,nature=nature,account_class=ac[0],expected_side=side,active=True,source_type='manual'))
            for code,name,jt in JOURNALS:add(JOURNAL,dict(code=code,name=name,journal_type=jt,source_type='manual'))
        elif b.kind=='account':
            if not re.fullmatch('[1-8][0-9]{3,15}',b.code) or not text(b.name,160):fail('Code CGNC de 4 à 16 chiffres, classes 1–8, et intitulé requis.')
            add(ACCOUNT,dict(code=b.code,name=b.name,nature=b.nature,account_class=b.code[0],active=True,source_type='manual'))
        else:
            if not valid_journal_code(b.code) or not text(b.name,160):fail('Code journal et intitulé invalides.')
            add(JOURNAL,dict(code=b.code,name=b.name,journal_type=b.journal_type,source_type='manual'))
        result=c.commit_workspace(conn,space,role,user,state);return {'created':made,'revision':result['revision']}

@router.post('/workspaces/{wid}/accounting-ledger/entries',dependencies=[Depends(c.write_guard)])
def create(wid:str,b:EntryInput,request: HttpRequest, user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        space,role,state,rec=locked(conn,wid,user,b.revision,request=request);e=build_entry(state,rec,space['company_id'],b)
        return {'id':e['id'],'revision':commit(conn,space,role,user,state,e['id'],'create')}

@router.put('/workspaces/{wid}/accounting-ledger/entries/{eid}',dependencies=[Depends(c.write_guard)])
def edit(wid:str,eid:str,b:EntryInput,request: HttpRequest, user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        space,role,state,rec=locked(conn,wid,user,b.revision,request=request);e=group(rec)[0].get(eid)
        if not e:fail('Écriture contrôlée introuvable.',404)
        build_entry(state,rec,space['company_id'],b,e);return {'id':eid,'revision':commit(conn,space,role,user,state,eid,'edit')}

@router.post('/workspaces/{wid}/accounting-ledger/entries/{eid}/action',dependencies=[Depends(c.write_guard)])
def act(wid:str,eid:str,b:Action,request: HttpRequest, user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        space,role,state,rec=locked(conn,wid,user,b.revision,request=request);es,ls=group(rec);e=es.get(eid)
        if not e:fail('Écriture contrôlée introuvable.',404)
        status=e['status'];action=b.action
        if action=='retire':
            if status!='draft':fail('Seul un brouillon peut être retiré.')
            for r in [e,*ls[eid]]:r['deleted']=True;touch(r)
        else:
            nxt={'submit':{'draft':'submitted'},'review':{'submitted':'reviewed'},'approve':{'reviewed':'approved'},'return':{'submitted':'draft','reviewed':'draft'}}[action].get(status)
            if not nxt:fail('Transition interdite.')
            for r in [e,*ls[eid]]:r['status']=nxt;touch(r)
            if action=='approve':e['values']['posting_state']='posted'
        return {'id':eid,'revision':commit(conn,space,role,user,state,eid,action)}

@router.post('/workspaces/{wid}/accounting-ledger/entries/{eid}/reverse',dependencies=[Depends(c.write_guard)])
def reverse(wid:str,eid:str,b:Reversal,request: HttpRequest, user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        space,role,state,rec=locked(conn,wid,user,b.revision,request=request);es,ls=group(rec);orig=es.get(eid)
        if not orig or orig['status']!='approved' or orig.get('ledger_reversal_of'):fail('Contrepassation d’une écriture comptabilisée ordinaire uniquement.')
        input_type = SageEntryInput if orig.get('sage_source') else EntryInput
        body=input_type(**b.model_dump(),lines=[EntryLine(account_id=val(l,'account_id'),label='Contrepassation : '+sid(val(l,'label'))[:230],debit=val(l,'credit'),credit=val(l,'debit'),auxiliary_code=val(l,'auxiliary_code') or '',cheque_number=val(l,'cheque_number') or '',matching_code=val(l,'matching_code') or '',**{k:val(l,k) or '' for k in AXES}) for l in sorted(ls[eid],key=lambda r:val(r,'line_number'))]);e=build_entry(state,rec,space['company_id'],body,orig=eid)
        return {'id':e['id'],'revision':commit(conn,space,role,user,state,e['id'],'reverse')}

def report(rec,cid,y='',journal='',account='',q='',offset=0,limit=100,view='journal',include_balance=False):
    es,ls=group(rec);by=lambda code:[r for k,r in rec.values() if k==code and active(r) and r.get('company')==cid]
    years=sorted(by(FY),key=lambda r:sid(val(r,'start_date')),reverse=True);y=y or (years[0]['id'] if years else '')
    if y and not any(r['id']==y for r in years):fail('Exercice indisponible.')
    accounts=sorted(by(ACCOUNT),key=lambda r:sid(val(r,'code')));journals=sorted(by(JOURNAL),key=lambda r:sid(val(r,'code')));periods=[r for r in by(PERIOD) if r.get('year')==y]
    def ref(r):return dict(id=r['id'],**{k:r['values'].get(k) for k in ('code','name','label','start_date','end_date','closed','active','journal_type','nature','account_class')})
    data=[];book=[];analytic=defaultdict(lambda:[ZERO,ZERO,0]);balances=defaultdict(lambda:[ZERO]*4);running=defaultdict(lambda:ZERO);legacy=sum(code==ENTRY and active(r) and not managed(r) and r.get('year')==y for code,r in rec.values());total_de=total_cr=ZERO;posted_count=0;opening_count=0
    for e in sorted((e for e in es.values() if e['year']==y and e['company']==cid),key=lambda e:(val(e,'accounting_date'),0 if (val(rec[val(e,'journal_id')][1],'code')=='AN' or val(rec[val(e,'journal_id')][1],'journal_type')=='opening') else 1,val(e,'entry_number'),e['id'])):
        j,opening,total=validate_entry(rec,e,ls[e['id']]);posted=e['status']=='approved';posted_count+=int(posted);opening_count+=int(posted and opening)
        if posted:total_de+=total;total_cr+=total
        lines=[];all_lines=sorted(ls[e['id']],key=lambda l:val(l,'line_number'))
        # Compute counterparties once per side, not once per source line.
        opposite_by_side = {
            side: ', '.join(sorted({x['ledger_account_code'] for x in all_lines if amount(val(x,side))>0}))
            for side in ('debit','credit')
        }
        for l in all_lines:
            v=l['values'];de,cr=amount(v['debit']),amount(v['credit']);aid=v['account_id']
            opposite = opposite_by_side['credit' if de else 'debit']
            item={**v,'account_code':l['ledger_account_code'],'account_name':l['ledger_account_name'],'counterparties':opposite};lines.append(item)
            if posted:
                # One tuple per line, including explicit unassigned values; never fan out.
                if view=='analytic' and item['account_code'][0] in '67':
                    key=tuple(v.get(k) or '' for k in AXES)+(aid,)
                    bucket=analytic[key];bucket[0]+=de;bucket[1]+=cr;bucket[2]+=1
                bal=balances[aid];i=0 if opening else 2;bal[i]+=de;bal[i+1]+=cr;running[aid]+=de-cr
                if (not account or aid==account) and (not journal or j['id']==journal) and (not q or q.casefold() in (' '.join([sid(val(e,'entry_number')),sid(val(e,'piece_reference')),sid(v.get('label')),sid(v.get('cheque_number')),item['account_code']])).casefold()):book.append(dict(item,entry_number=val(e,'entry_number'),date=val(e,'accounting_date'),piece=val(e,'piece_reference'),journal=val(j,'code'),running=fmt(running[aid]),opening=opening))
        if (not journal or j['id']==journal) and (not account or any(l['account_id']==account for l in lines)) and (not q or q.casefold() in json.dumps([e['values'],lines],ensure_ascii=False).casefold()):data.append(dict(id=e['id'],status=e['status'],reversal_of=e.get('ledger_reversal_of'),sage_source=e.get('sage_source'),proposal=e.get('rc27_proposal'),asset_proposal=e.get('rc273_asset_proposal'),closing_proposal=e.get('rc275_closing_proposal'),year_end_proposal=e.get('rc318_year_end_proposal'),journal=val(j,'code'),**e['values'],total=fmt(total),lines=lines))
    balance=[]
    for a in accounts:
        aid=a['id']
        if aid not in balances:continue
        od,oc,md,mc=balances[aid];net=od-oc+md-mc;op=od-oc
        balance.append(dict(account_id=aid,code=val(a,'code'),name=val(a,'name'),opening_debit=fmt(max(op,ZERO)),opening_credit=fmt(max(-op,ZERO)),movement_debit=fmt(md),movement_credit=fmt(mc),closing_debit=fmt(max(net,ZERO)),closing_credit=fmt(max(-net,ZERO))))
    analytic_rows=[]
    for key,(de,cr,n) in sorted(analytic.items()):
        *axis_ids,aid=key;a=rec[aid][1];ac=val(a,'code')
        analytic_rows.append({**{k:rid for k,rid in zip(AXES,axis_ids)},'account_code':ac,'account_name':val(a,'name'),
            'debit':fmt(de),'credit':fmt(cr),'net_charge':fmt(de-cr) if ac[0]=='6' else fmt(ZERO),
            'net_product':fmt(cr-de) if ac[0]=='7' else fmt(ZERO),'line_count':n})
    dimensions={k:[ref(r) for r in sorted(by(form),key=lambda r:(sid(val(r,'code')),r['id'])) if r.get('year') in (None,'')] for k,form in AXES.items()}
    selected={'journal':data,'ledger':book,'balance':balance,'analytic':analytic_rows}[view]
    return dict(**({'balance_items':balance} if include_balance else {}),year_id=y,years=list(map(ref,years)),periods=list(map(ref,periods)),accounts=list(map(ref,accounts)),journals=list(map(ref,journals)),dimensions=dimensions,legacy_count=legacy,posted_count=posted_count,opening_count=opening_count,total_debit=fmt(total_de),total_credit=fmt(total_cr),view=view,total=len(selected),items=selected[offset:offset+limit],note='Classes 6 et 7 des écritures contrôlées approuvées, regroupement par compte et combinaison d’axes ; filtres journal, compte et recherche non appliqués. Périmètre partiel.' if view=='analytic' else 'Périmètre des seules écritures contrôlées et approuvées. Balance partielle tant que reprise et exhaustivité non validées. Les contreparties listées sont les comptes de sens opposé, pas une ventilation individuelle.')

@router.get('/workspaces/{wid}/accounting-ledger')
def get(wid:str,year_id:str='',journal_id:str='',account_id:str='',q:str=Query(default='',max_length=120),offset:int=Query(default=0,ge=0),limit:int=Query(default=50,ge=1,le=100),view:Literal['journal','ledger','balance','analytic']='journal',user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        space,role=c.indexed_read(conn,wid,user);data=report(c.record_map(json.loads(space['state'])),space['company_id'],year_id,journal_id,account_id,q,offset,limit,view);data.update(label=space['label'],role=role,revision=space['revision']);return data

@router.get('/workspaces/{wid}/accounting-ledger/export')
def export(wid:str,year_id:str='',view:Literal['ledger','balance','analytic']='ledger',user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        space,_=c.indexed_read(conn,wid,user);result=report(c.record_map(json.loads(space['state'])),space['company_id'],year_id,limit=150001,view=view)
        cols={'ledger':['date','journal','entry_number','piece','account_code','account_name','label','auxiliary_code','debit','credit','counterparties','cheque_number','matching_code','running','opening'],'balance':['code','name','opening_debit','opening_credit','movement_debit','movement_credit','closing_debit','closing_credit'],'analytic':['project_id','cost_center_id','establishment_id','account_code','account_name','debit','credit','net_charge','net_product','line_count']}[view]
        f=io.StringIO();w=csv.writer(f,delimiter=';');w.writerow(cols)
        def safe(k,v):
            s=str(v if v is not None else '');return "'"+s if s and k not in ('debit','credit','running','opening_debit','opening_credit','movement_debit','movement_credit','closing_debit','closing_credit','net_charge','net_product','line_count') and (s[:1] in '\t\r\n' or s.lstrip()[:1] in ('=','+','-','@')) else s
        for r in result['items']:w.writerow([safe(k,r.get(k)) for k in cols])
        return Response('\ufeff'+f.getvalue(),media_type='text/csv; charset=utf-8',headers={'Content-Disposition':f'attachment; filename="diavifin-{view}.csv"','Cache-Control':'no-store'})
