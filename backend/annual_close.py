"""RC31.3: independently reconciled annual journal lock in the pilot.
No fiscal certification, automatic closing entry, Sage posting or other-module lock.
"""
from collections import defaultdict
from decimal import Decimal
import json
from fastapi import APIRouter, Depends, Query, Request as HttpRequest
from pydantic import Field, StrictInt
from . import collaboration as c, accounting_ledger as l, statement_builder as s
from .closing_review import receipt as preclose_receipt
from .accounting_review import KEYS
from .sage_intake import new_row
from .write_access import enforce_special

router=APIRouter(prefix='/api/collab',tags=['annual-close'])
TARGET='RC313_ANNUAL_LOCK'; ENGINE='diavifin.annual-close.rc313.v1'; BATCH='imports.batch'
CHECKS={'inventory':'Inventaire et immobilisations','adjustments':'Regularisations et provisions','tax':'Fiscalite et TVA','bank':'Banque et tiers','result':'Solde des comptes de resultat et affectations documentees','statements':'Etats avant cloture et justificatifs','sage':'Exhaustivite et rapprochement Sage','approval':'Autorisation interne de verrouiller le journal'}

class Preview(l.StrictModel):
    revision:StrictInt=Field(ge=0,le=2147483646)
    snapshot_id:str=Field(min_length=1,max_length=128)
    profile_id:str=Field(min_length=1,max_length=128)
    external_reference:str=Field(default='',max_length=500)
    checklist:dict[str,str]=Field(default_factory=dict,max_length=8)
    confirm_independent:bool=False
    confirm_irreversible:bool=False
class Commit(Preview):
    preview_sha256:str=Field(pattern=r'^[a-f0-9]{64}$')

def receipt(r):
    if l.val(r,'target_code')!=TARGET:return None
    try:m=json.loads(l.val(r,'mapping'))
    except (ValueError,TypeError):l.fail('Recu annuel invalide.')
    if not isinstance(m,dict) or m.get('engine')!=ENGINE:l.fail('Recu annuel invalide.')
    return m

def locks(rec,cid,year):
    return [receipt(r) for code,r in rec.values() if code==BATCH and r.get('company')==cid and r.get('year')==year and l.val(r,'target_code')==TARGET]

def scope(rec,cid,year):
    es=[r for code,r in rec.values() if code==l.ENTRY and l.active(r) and r.get('company')==cid and r.get('year')==year]
    ids={r['id'] for r in es}
    ls=[r for code,r in rec.values() if code==l.LINE and l.active(r) and ((r.get('company')==cid and r.get('year')==year) or l.val(r,'entry_id') in ids)]
    return sorted(es,key=lambda r:r['id']),sorted(ls,key=lambda r:r['id'])

def seal(rec,cid,year,snapshot_id):
    # Freeze exact accounting payload, balance and accounting identities, not subsequent
    # descriptive metadata or activation of accounts. The fiscal dates remain immutable.
    snap=l.row('accounting.balance_snapshot',rec,snapshot_id,cid,year)
    fy=l.row(l.FY,rec,year,cid); p=l.row(l.PERIOD,rec,l.val(snap,'period_id'),cid,year)
    co=l.row(l.COMPANY,rec,cid,cid)
    lines=sorted([r for code,r in rec.values() if code=='accounting.balance_line' and l.active(r) and l.val(r,'snapshot_id')==snapshot_id],key=lambda r:r['id'])
    es,ls=scope(rec,cid,year)
    aids={l.val(r,'account_id') for r in lines+ls}
    accounts=[(aid,l.val(a,'code'),l.val(a,'account_class')) for aid in sorted(aids) for a in [l.row(l.ACCOUNT,rec,aid,cid)]]
    return s.digest({'snapshot':snap,'balance_lines':lines,'journal_entries':es,'journal_lines':ls,'accounts':accounts,'currency':l.val(co,'currency_code'),'year':{k:l.val(fy,k) for k in ('start_date','end_date')},'period':{k:l.val(p,k) for k in ('start_date','end_date','fiscal_year_id')}})

def plan(state,cid,b):
    rec=c.record_map(state)
    snap,co,fy,p,start,end,ys,ye,cur,lines,accounts=s.context(state,b.snapshot_id)
    year=fy['id']
    if co['id']!=cid or cur!='MAD' or start!=ys or end!=ye:l.fail('Balance annuelle integrale en MAD de la societe requise.')
    from .accounting_reference import require_general_model
    profile,prof=require_general_model(rec,cid,year,start,end,required=True)
    if profile['id']!=b.profile_id:l.fail('Selectionner la version applicable la plus recente du referentiel.',409)
    if any(code==BATCH and (m:=preclose_receipt(r)) and m['snapshot_id']==snap['id'] for code,r in rec.values()):l.fail('Une balance avant cloture RC27.4 ne peut pas servir de reference postcloture.')
    expected,errors=s.check_balance(lines);issues=[]
    if errors:issues.append('Balance de reference incoherente ou desequilibree.')
    if snap['status']!='approved' or any(r['status']!='approved' for r in lines):issues.append('Balance et toutes ses lignes a faire approuver.')
    if not b.confirm_independent or not l.text(b.external_reference,500):issues.append('Attester une balance postcloture independante et sa reference.')
    if not b.confirm_irreversible:issues.append('Confirmer le verrouillage irreversible du journal pilote.')
    if set(b.checklist)!=set(CHECKS) or any(not l.text(x,500) for x in b.checklist.values()):issues.append('Documenter les huit controles.')
    es,ls=scope(rec,cid,year);by=defaultdict(list)
    for r in ls:by[l.val(r,'entry_id')].append(r)
    totals=defaultdict(lambda:[Decimal(0)]*4);pending=[];legacy=[];posted=0
    for e in es:
        if not l.managed(e):legacy.append(e['id']);continue
        _,opening,_=l.validate_entry(rec,e,by[e['id']]);
        if e['status']!='approved':pending.append(e['id']);continue
        posted+=1
        for x in by[e['id']]:
            v=totals[l.val(x,'account_id')];i=0 if opening else 2
            v[i]+=l.amount(l.val(x,'debit'));v[i+1]+=l.amount(l.val(x,'credit'))
    managed_ids={e['id'] for e in es if l.managed(e)}
    legacy.extend(x['id'] for x in ls if l.val(x,'entry_id') not in managed_ids)
    if not posted:issues.append('Aucune ecriture controlee approuvee.')
    if pending:issues.append('Ecritures en attente a traiter.')
    if legacy:issues.append('Ecritures historiques ou lignes orphelines a rapprocher hors moteur.')
    if len(set(totals)|set(accounts))>s.MAX_ACCOUNTS:l.fail('Perimetre superieur a 2000 comptes.',413)
    rows=[];codes=set()
    for aid in sorted(set(totals)|set(accounts)):
        a=l.row(l.ACCOUNT,rec,aid,cid);code=l.val(a,'code');ref=expected.get(aid);actual=None
        if not isinstance(code,str) or not code or code[0] not in '12345678' or code in codes:issues.append('Code comptable invalide ou ambigu.')
        codes.add(code)
        if aid in totals:
            od,oc,md,mc=totals[aid];op=od-oc;net=op+md-mc;z=Decimal(0)
            actual=[max(op,z),max(-op,z),md,mc,max(net,z),max(-net,z)]
        state='missing' if actual is None or ref is None else 'match' if actual==ref else 'gap'
        if isinstance(code,str) and code and code[0] in '678' and ((actual is not None and (actual[0] or actual[1] or actual[4] or actual[5])) or (ref is not None and (ref[0] or ref[1] or ref[4] or ref[5]))):issues.append('Compte de resultat non solde ou a-nouveau de resultat : '+code)
        rows.append({'account_id':aid,'code':code,'state':state,'ledger':dict(zip(KEYS,map(s.fmt,actual))) if actual is not None else None,'reference':dict(zip(KEYS,map(s.fmt,ref))) if ref is not None else None})
    if any(r['state']!='match' for r in rows):issues.append('Rapprochement des six colonnes incomplet ou divergent.')
    from .adjustment_review import report as review_adjustments
    adjustments=review_adjustments(rec,cid,year)
    if adjustments['blocking_count']:issues.append('Regularisations comptables RC27.5 non rapprochees : '+str(adjustments['blocking_count']))
    existing=locks(rec,cid,year)
    if existing:issues.append('Journal annuel deja verrouille par RC31.3.')
    result={'profile_id':profile['id'],'profile_sha256':prof['sha256'],'standard':prof['profile']['standard'],'year_id':year,'period_id':p['id'],'snapshot_id':snap['id'],'start':str(start),'end':str(end),'currency':cur,'posted':posted,'pending':len(pending),'legacy':len(legacy),'rows':rows,'adjustment_review':adjustments,'issues':issues,'eligible':not issues,'source_revision':b.revision,'source_sha256':seal(rec,cid,year,snap['id'])}
    result['preview_sha256']=s.digest({'result':result,'request':b.model_dump(exclude={'preview_sha256'})});return result

def verify_receipts(rec):
    seen=set()
    for rid,(code,r) in rec.items():
        if code!=BATCH or l.val(r,'target_code')!=TARGET:continue
        m=receipt(r);key=(r['company'],r['year'])
        try:
            if key in seen or r.get('deleted') or r['status']!='draft' or m['year_id']!=r['year'] or m['company_id']!=r['company'] or m['period_id']!=l.val(r,'period_id') or type(m['source_revision']) is not int or m['source_revision']<0 or not l.text(m['actor_id'],128) or m['sha256']!=s.digest({k:v for k,v in m.items() if k!='sha256'}) or m['source_sha256']!=seal(rec,*key,m['snapshot_id']):raise ValueError()
            from .accounting_reference import receipt as profile_receipt, TARGET as profile_target
            pc,pr=rec[m['profile_id']];pm=profile_receipt(pr)
            if pc!=BATCH or l.val(pr,'target_code')!=profile_target or pr['company']!=r['company'] or pr['year']!=r['year'] or pm['sha256']!=m['profile_sha256'] or pm['profile']['standard']!=m['standard']:raise ValueError()
            # Legacy receipts keep their original seal. New receipts also seal adjustment sources.
            if 'adjustments_sha256' in m:
                from .adjustment_review import source_seal
                if m['adjustments_sha256']!=source_seal(rec,*key):raise ValueError()
            seen.add(key)
        except (ValueError,KeyError,TypeError,l.HTTPException):l.fail('Verrou annuel RC31.3 incoherent ou perimetre comptable modifie.',409)

def validate_receipts(previous,rec,authorized=None):
    for rid,(code,r) in previous.items():
        if code==BATCH and l.val(r,'target_code')==TARGET and rec.get(rid)!=(code,r):l.fail('Recu de verrouillage annuel immuable.',409)
    for rid,(code,r) in rec.items():
        if code==BATCH and l.val(r,'target_code')==TARGET and rid not in previous and rid!=authorized:l.fail('Verrou annuel reserve au serveur.',403)
        if code==BATCH and l.val(r,'target_code')==TARGET and rid in previous and l.val(previous[rid][1],'target_code')!=TARGET:l.fail('Verrou annuel reserve au serveur.',403)
    verify_receipts(rec)

@router.get('/workspaces/{wid}/annual-close')
def options(wid:str,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        sp,role=c.indexed_read(conn,wid,user);rec=c.record_map(json.loads(sp['state']));cid=sp['company_id']
        from .accounting_reference import profiles
        return {'revision':sp['revision'],'role':role,'checks':CHECKS,'years':[{'id':r['id'],'label':l.val(r,'label'),'start':l.val(r,'start_date'),'end':l.val(r,'end_date')} for code,r in rec.values() if code==l.FY and l.active(r) and r['company']==cid],'profiles':[{'id':r['id'],'year_id':r['year'],'version':m['version'],'standard':m['profile']['standard'],'start':m['profile']['valid_from'],'end':m['profile']['valid_until']} for r,m in profiles(rec,cid)],'snapshots':[{'id':r['id'],'label':l.val(r,'label'),'year_id':r['year'],'status':r['status']} for code,r in rec.values() if code=='accounting.balance_snapshot' and l.active(r) and r['company']==cid],'locks':[receipt(r) for code,r in rec.values() if code==BATCH and r['company']==cid and l.val(r,'target_code')==TARGET]}

@router.get('/workspaces/{wid}/annual-close/continuity')
def continuity(wid:str,revision:int=Query(ge=0,le=2147483646),prior_year_id:str=Query(min_length=1,max_length=128),next_year_id:str=Query(min_length=1,max_length=128),user=Depends(c.require_user)):
    from .opening_continuity import report
    with c.engine().begin() as conn:
        sp,_=c.indexed_read(conn,wid,user)
        if revision!=sp['revision']:l.fail('Dossier modifie : actualiser et recalculer.',409)
        return {'revision':sp['revision'],**report(json.loads(sp['state']),sp['company_id'],prior_year_id,next_year_id)}

@router.post('/workspaces/{wid}/annual-close/preview',dependencies=[Depends(c.write_guard)])
def preview(wid:str,b:Preview,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        sp,_=c.indexed_read(conn,wid,user);s.ensure_revision(sp,b);return plan(json.loads(sp['state']),sp['company_id'],b)

@router.post('/workspaces/{wid}/annual-close/commit',dependencies=[Depends(c.write_guard)])
def commit(wid:str,b:Commit,request: HttpRequest, user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        sp,role,state,rec=l.locked(conn,wid,user,b.revision,request=request);c.indexed_read(conn,wid,user)
        if role!='reviewer':l.fail('Verrouillage reserve au controleur habilite.',403)
        enforce_special(conn,wid,user,'imports');cid=sp['company_id'];p=plan(state,cid,b)
        if p['preview_sha256']!=b.preview_sha256:l.fail('Previsualisation obsolete : recalculer.',409)
        if not p['eligible']:l.fail('Controles annuels incomplets.')
        # Same independent human separation as the approved reference workflow.
        ids=[b.snapshot_id]+[r['id'] for code,r in rec.values() if code=='accounting.balance_line' and l.active(r) and l.val(r,'snapshot_id')==b.snapshot_id]
        editors=json.loads(sp['editors'])
        if any(not editors.get(i) or editors[i]==user['id'] for i in ids):l.fail('Controleur distinct du preparateur de la balance requis.',403)
        m={'engine':ENGINE,'company_id':cid,'year_id':p['year_id'],'period_id':p['period_id'],'snapshot_id':b.snapshot_id,'profile_id':p['profile_id'],'profile_sha256':p['profile_sha256'],'standard':p['standard'],'source_revision':b.revision,'source_sha256':p['source_sha256'],'preview_sha256':p['preview_sha256'],'request':b.model_dump(exclude={'revision','preview_sha256'}),'actor_id':user['id'],'adjustments_sha256':p['adjustment_review']['source_sha256']};m['sha256']=s.digest(m)
        batch=new_row(cid,p['year_id'],{'period_id':p['period_id'],'format':'other','target_code':TARGET,'row_count':len(p['rows']),'error_count':0,'state':'completed','mapping':c.dumps(m),'source_type':'calculated'});state['rows'].setdefault(BATCH,[]).append(batch)
        result=c.commit_workspace(conn,sp,role,user,state,server_annual_batch_id=batch['id']);return {'receipt_id':batch['id'],'revision':result['revision'],'journal_locked':True,'official_closure':False,'sha256':m['sha256']}
