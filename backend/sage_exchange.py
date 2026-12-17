"""RC28.1 - controlled, neutral accounting exchange. Not a Sage import format.
Immutable package and independently attested reconciliation receipts in the pilot.
No connector, credentials, official posting, or automatic transmission.
"""
from collections import Counter, defaultdict
from typing import Literal
import csv, io, json, re
from fastapi import APIRouter, Depends, HTTPException, Request as HttpRequest
from fastapi.responses import Response
from pydantic import Field, StrictInt
from . import collaboration as c, accounting_ledger as l, accounting_reference as ref
from .sage_intake import new_row
from .write_access import enforce_special

router=APIRouter(prefix='/api/collab',tags=['sage-exchange'])
BATCH='imports.batch'; PKG='integration.sage_package.rc281'; ACK='integration.sage_reconciliation.rc281'
SCHEMA='diavifin.neutral-accounting-exchange.v1'
CODE=r'^[A-Za-z0-9][A-Za-z0-9_.:/-]{0,79}$'
ID=r'^[A-Za-z0-9][A-Za-z0-9_.:/-]{0,127}$'
MAX_LINES=1000

def digest(x):return ref.digest(x)
def fail(msg,status=422):l.fail(msg,status)
class Mapping(l.StrictModel):
    source_id:str=Field(min_length=1,max_length=128)
    external_code:str=Field(pattern=CODE)
class Request(l.StrictModel):
    revision:StrictInt=Field(ge=0,le=2147483646)
    year_id:str=Field(min_length=1,max_length=128)
    target_dossier:str=Field(pattern=CODE)
    mapping_reference:str=Field(min_length=1,max_length=500)
    entry_ids:list[str]=Field(min_length=1,max_length=100)
    accounts:list[Mapping]=Field(min_length=1,max_length=1000)
    journals:list[Mapping]=Field(min_length=1,max_length=100)
    confirm_checked_no_duplicate:bool=False
    confirm_same_auxiliary_codes:bool=False
class Create(Request):
    preview_sha256:str=Field(pattern=r'^[0-9a-f]{64}$')
class ReturnedLine(l.StrictModel):
    source_line_id:str=Field(min_length=1,max_length=128)
    external_entry_id:str=Field(pattern=ID)
    external_line_id:str=Field(pattern=ID)
    date:str=Field(pattern=r'^\d{4}-\d{2}-\d{2}$')
    journal:str=Field(pattern=CODE)
    account:str=Field(pattern=CODE)
    piece:str=Field(min_length=1,max_length=120)
    auxiliary_code:str=Field(default='',max_length=120)
    cheque_number:str=Field(default='',max_length=80)
    matching_code:str=Field(default='',max_length=80)
    piece_date:str=Field(default='',max_length=10)
    debit:str=Field(pattern=r'^\d{1,12}(?:\.\d{1,4})?$')
    credit:str=Field(pattern=r'^\d{1,12}(?:\.\d{1,4})?$')
class Reconcile(l.StrictModel):
    revision:StrictInt=Field(ge=0,le=2147483646)
    package_id:str=Field(min_length=1,max_length=128)
    package_sha256:str=Field(pattern=r'^[0-9a-f]{64}$')
    evidence_reference:str=Field(min_length=1,max_length=500)
    confirm_independent_return:bool=False
    lines:list[ReturnedLine]=Field(min_length=1,max_length=MAX_LINES)


def marker(r):
    if l.val(r,'target_code') in (PKG,ACK):return True
    raw=l.val(r,'mapping')
    try:m=json.loads(raw) if isinstance(raw,str) else raw
    except (ValueError,TypeError):return False
    return isinstance(m,dict) and m.get('schema')==SCHEMA

def receipt(r):
    raw=l.val(r,'mapping');m=json.loads(raw) if isinstance(raw,str) else raw
    if not isinstance(m,dict):raise ValueError('Recu invalide')
    return m

def hash_entry(e,ls):return digest([e,sorted(ls,key=lambda r:r['id'])])
def seal(m):return {**m,'sha256':digest(m)}
def items(rec,cid=None):
    return [(r,receipt(r)) for code,r in rec.values() if code==BATCH and marker(r) and (cid is None or r.get('company')==cid)]

def check_return(package,lines):
    """All-or-nothing comparison, with explicit internal line identifiers.
    No fuzzy pairing of Sage piece numbers or import of historical data.
    """
    expected={x['source_line_id']:x for x in package['lines']};received={};entry_map={};external_map={};external_lines=set()
    for raw in lines:
        x=ReturnedLine.model_validate(raw).model_dump();sid=x['source_line_id'];y=expected.get(sid)
        if not y or sid in received:fail('Ligne retour inconnue ou dupliquee.')
        x['debit']=l.fmt(l.amount(x['debit']));x['credit']=l.fmt(l.amount(x['credit']))
        for k in ('date','journal','account','piece','debit','credit','auxiliary_code','cheque_number','matching_code','piece_date'):
            if x[k]!=y[k]:fail('Ecart de rapprochement : '+sid+' / '+k,409)
        src=y['source_entry_id'];ext=x['external_entry_id'];linekey=(ext,x['external_line_id'])
        if entry_map.get(src,ext)!=ext or external_map.get(ext,src)!=src or linekey in external_lines:fail('Correspondance externe ambiguë ou dupliquee.',409)
        entry_map[src]=ext;external_map[ext]=src;external_lines.add(linekey);received[sid]=x
    if set(expected)!=set(received):fail('Retour incomplet : aucune confirmation partielle.',409)
    return [received[k] for k in sorted(received)],set(external_map)


def verify_receipts(rec):
    packages={};acks={};reserved=set();external=set();targets={};stable={};es,ls=l.group(rec)
    try:
        for r,m in items(rec):
            target=l.val(r,'target_code');base={k:v for k,v in m.items() if k!='sha256'}
            if target not in (PKG,ACK) or m['schema']!=SCHEMA or m['kind']!=target or m['sha256']!=digest(base) or m['company_id']!=r['company'] or m['year_id']!=r['year'] or not l.active(r) or r['status']!='draft' or type(m['source_revision']) is not int or m['source_revision']<0 or not l.text(m['actor_id'],128):raise ValueError('Recu ou empreinte incoherente')
            if target==PKG:
                cid=r['company'];dest=m['target_dossier'];previous=targets.setdefault(cid,dest)
                if previous!=dest or not re.fullmatch(CODE,dest) or m['currency']!='MAD' or not l.text(m['mapping_reference'],500):raise ValueError('Destination incoherente')
                maps={x:dict(m[x]) for x in ('accounts','journals')};entry_ids=set(m['entry_hashes']);found=set();all_line_ids=set()
                if not 1<=len(entry_ids)<=100 or not 1<=len(m['lines'])<=MAX_LINES:raise ValueError('Lot hors limites')
                for x in ('accounts','journals'):
                    if len(maps[x])!=len(m[x]) or len(set(maps[x].values()))!=len(maps[x]) or any(not re.fullmatch(CODE,v) for v in maps[x].values()):raise ValueError('Mapping incoherent')
                    prior=stable.setdefault((cid,x),{});merged={**prior,**maps[x]}
                    if any(k in prior and prior[k]!=v for k,v in maps[x].items()) or len(set(merged.values()))!=len(merged):raise ValueError('Correspondance externe historique modifiee ou ambigue')
                    prior.update(maps[x])
                for eid in entry_ids:
                    e=es[eid];key=(cid,eid)
                    if key in reserved or e['company']!=cid or e['year']!=r['year'] or e['status']!='approved' or hash_entry(e,ls[eid])!=m['entry_hashes'][eid]:raise ValueError('Source du lot modifiee ou deja reservee')
                    reserved.add(key)
                for x in m['lines']:
                    sid=x['source_line_id'];eid=x['source_entry_id'];e=es[eid];line=rec[sid][1]
                    if sid in all_line_ids or eid not in entry_ids or rec[sid][0]!=l.LINE or l.val(line,'entry_id')!=eid or x!=exchange_line(e,line,maps['accounts'],maps['journals']):raise ValueError('Ligne de lot incoherente')
                    all_line_ids.add(sid);found.add(eid)
                if found!=entry_ids or all_line_ids!={x['id'] for eid in entry_ids for x in ls[eid]}:raise ValueError('Lot incomplet')
                if 'auxiliary_mapping' in m:
                    proof=m['auxiliary_mapping']
                    from .account_code_policy import exact
                    pairs=sorted({(x['auxiliary_code'],x['account']) for x in m['lines'] if x['auxiliary_code']})
                    if (not isinstance(proof,dict) or set(proof)!={'strategy','general_length','party_length','pairs','confirmed','policy_digest'}
                        or proof['strategy'] not in ('identity_attested','identity_attested_multi_account')
                        or type(proof['general_length']) is not int or not 4<=proof['general_length']<=16
                        or type(proof['party_length']) is not int or not 1<=proof['party_length']<=80
                        or proof['confirmed'] is not bool(pairs) or proof['pairs']!=[list(x) for x in pairs]
                        or not re.fullmatch(r'[a-f0-9]{64}',proof['policy_digest'])
                        or any(not exact(x,proof['general_length']) for x in maps['accounts'].values())
                        or any(not exact(x,proof['party_length']) for x,_ in pairs)
                        or proof['strategy']=='identity_attested' and len({x for x,_ in pairs})!=len(pairs)):
                        raise ValueError('Attestation auxiliaire du lot incoherente')
                packages[r['id']]=(r,m)
            else:
                if m['package_id'] in acks:raise ValueError('Retour duplique')
                acks[m['package_id']]=(r,m)
        for pid,(r,m) in acks.items():
            pr,p=packages[pid]
            if m['package_sha256']!=p['sha256'] or m['actor_id']==p['actor_id'] or r['company']!=pr['company'] or r['year']!=pr['year'] or m['target_dossier']!=p['target_dossier'] or m['source_revision']<=p['source_revision'] or not l.text(m['evidence_reference'],500):raise ValueError('Retour hors lot ou non independant')
            canonical,ext=check_return(p,m['lines']);keys={(r['company'],p['target_dossier'],x) for x in ext}
            if canonical!=m['lines'] or keys&external:raise ValueError('Identifiant externe reutilise')
            if 'return_file' in m:
                proof=m['return_file']
                if (not isinstance(proof,dict) or set(proof)!={'format','text_sha256','rows_sha256','row_count'}
                    or proof['format']!='neutral-csv-v1' or not re.fullmatch(r'[0-9a-f]{64}',proof['text_sha256'])
                    or proof['rows_sha256']!=digest(canonical) or type(proof['row_count']) is not int or proof['row_count']!=len(canonical)):
                    raise ValueError('Preuve du fichier retour incoherente')
            external|=keys
        return packages,acks,reserved,targets,external
    except (KeyError,ValueError,TypeError,AttributeError,HTTPException) as e:raise ValueError('Registre echanges Sage RC28.1 incoherent : '+str(e)) from e


def validate_receipts(previous,records,allowed=None):
    for rid,(code,r) in previous.items():
        if code==BATCH and marker(r) and records.get(rid)!=(code,r):fail('Lot ou retour Sage fige : modification interdite.')
    for rid,(code,r) in records.items():
        if code==BATCH and marker(r) and rid not in previous and rid!=allowed:fail('Recu reserve au service integration Sage.',403)
        if code==BATCH and marker(r) and rid in previous and not (previous[rid][0]==BATCH and marker(previous[rid][1])):fail('Recu reserve au service integration Sage.',403)
    try:verify_receipts(records)
    except ValueError as e:fail(str(e))


def exchange_line(e,line,accounts,journals):
    v=line['values'];aid=v['account_id'];jid=l.val(e,'journal_id')
    return {'source_entry_id':e['id'],'source_line_id':line['id'],'source_account_id':aid,'source_journal_id':jid,'source_account_code':line['ledger_account_code'],'entry_number':l.val(e,'entry_number'),'date':l.val(e,'accounting_date'),'journal':journals[jid],'account':accounts[aid],'piece':l.val(e,'piece_reference'),'label':v.get('label') or l.val(e,'label'),'auxiliary_code':v.get('auxiliary_code') or '', 'cheque_number':v.get('cheque_number') or '', 'matching_code':v.get('matching_code') or '', 'piece_date':l.val(e,'piece_date') or '', 'reversal_of':e.get('ledger_reversal_of') or '', 'debit':l.fmt(l.amount(v['debit'])),'credit':l.fmt(l.amount(v['credit']))}


def exportability(e, entries, reserved, acknowledged):
    """One classification for candidate selection and supervision; no transfer."""
    if e['status']!='approved' or l.val(e,'posting_state')!='posted':return 'pending'
    if e.get('sage_source'):return 'sage_imported'
    if e['id'] in acknowledged:return 'reconciled'
    if (e['company'],e['id']) in reserved:return 'waiting_return'
    original_id=e.get('ledger_reversal_of')
    if original_id and original_id not in acknowledged:
        original=entries.get(original_id)
        if (not original or original['company']!=e['company'] or original['year']!=e['year']
            or original.get('sage_source') or original['status']!='approved' or l.val(original,'posting_state')!='posted'
            or (e['company'],original_id) in reserved):return 'blocked_reversal'
    return 'exportable'


def plan(rec,cid,p,actor):
    packages,acks,reserved,targets,external=verify_receipts(rec)
    if not p.confirm_checked_no_duplicate or not l.text(p.mapping_reference,500):fail('Documenter le mapping et confirmer la recherche de doublons dans Sage.')
    if cid in targets and targets[cid]!=p.target_dossier:fail('Dossier Sage deja fixe : changement a traiter avec une procedure de migration.',409)
    from .external_adapter import receipts as external_receipts
    *_,dossiers=external_receipts(rec)
    if dossiers.get((cid,'sage'),p.target_dossier)!=p.target_dossier:fail('Dossier Sage incompatible avec le registre externe RC28.3.',409)
    l.row(l.FY,rec,p.year_id,cid);co=l.row(l.COMPANY,rec,cid,cid)
    if l.val(co,'currency_code')!='MAD':fail('Recette actuelle en MAD uniquement.')
    es,ls=l.group(rec);ids=set(p.entry_ids)
    if len(ids)!=len(p.entry_ids):fail('Ecriture dupliquee dans la selection.')
    def mapping(rows,kind):
        values={x.source_id:x.external_code for x in rows}
        if len(values)!=len(rows) or len(set(values.values()))!=len(values):fail('Mapping explicite un a un requis.')
        for rid in values:l.row(kind,rec,rid,cid)
        return values
    accounts=mapping(p.accounts,l.ACCOUNT);journals=mapping(p.journals,l.JOURNAL)
    from .account_code_policy import current as code_policy,exact,assert_compatible
    policy=code_policy(rec,cid)
    if policy:
        pv=policy['values']
        assert_compatible(rec,cid,pv['general_length'],pv['party_length'])
        if any(not exact(x,pv['general_length']) for x in accounts.values()):
            fail('Codes comptes generaux de destination incompatibles avec la longueur configuree.')
    for key,selected in (('accounts',accounts),('journals',journals)):
        previous={k:v for r,m in packages.values() if r['company']==cid for k,v in m[key]};merged={**previous,**selected}
        if any(k in previous and previous[k]!=v for k,v in selected.items()) or len(set(merged.values()))!=len(merged):fail('Correspondance externe historique modifiee ou ambigue : migration a documenter.',409)
    acknowledged={eid for pid,(r,m) in packages.items() if pid in acks and r['company']==cid for eid in m['entry_hashes']}
    expected_accounts=set();expected_journals=set();result=[];hashes={}
    chosen=[l.row(l.ENTRY,rec,eid,cid,p.year_id) for eid in ids]
    for e in sorted(chosen,key=lambda x:(l.val(x,'accounting_date') or '',bool(x.get('ledger_reversal_of')),x['id'])):
        eid=e['id']
        if e.get('sage_source'):fail('Ecriture issue de Sage : reexport interdit pour eviter un doublon.',409)
        if eid not in es or e['status']!='approved' or l.val(e,'posting_state')!='posted':fail('Seules les ecritures controlees et approuvees sont exportables.')
        if (cid,eid) in reserved:fail('Ecriture deja reservee : retrouver le lot existant.',409)
        if e.get('ledger_reversal_of') and e['ledger_reversal_of'] not in ids|acknowledged:fail('Rapprocher le lot original ou inclure original et contrepassation ensemble.',409)
        j,opening,total=l.validate_entry(rec,e,ls[eid]);expected_journals.add(j['id']);hashes[eid]=hash_entry(e,ls[eid])
        for line in sorted(ls[eid],key=lambda x:l.val(x,'line_number')):
            aid=l.val(line,'account_id');expected_accounts.add(aid)
            if aid not in accounts or j['id'] not in journals:fail('Mapping compte ou journal manquant.')
            result.append(exchange_line(e,line,accounts,journals))
            if len(result)>MAX_LINES:fail('Lot limite a 1000 lignes.',413)
    if set(accounts)!=expected_accounts or set(journals)!=expected_journals:fail('Mapping limite aux references utilisees par le lot.')
    m={'schema':SCHEMA,'kind':PKG,'company_id':cid,'year_id':p.year_id,'source_revision':p.revision,'actor_id':actor,'target_dossier':p.target_dossier,'mapping_reference':p.mapping_reference,'currency':'MAD','accounts':sorted(accounts.items()),'journals':sorted(journals.items()),'entry_hashes':hashes,'lines':result}
    if policy:
        auxiliary=sorted({(x['auxiliary_code'],x['account']) for x in result if x['auxiliary_code']})
        if auxiliary and not p.confirm_same_auxiliary_codes:
            fail('Confirmer explicitement les memes codes tiers et rattachements dans le dossier Sage cible.')
        m['auxiliary_mapping']={'strategy':'identity_attested_multi_account','general_length':pv['general_length'],
            'party_length':pv['party_length'],'pairs':[list(x) for x in auxiliary],
            'confirmed':bool(auxiliary) and p.confirm_same_auxiliary_codes,
            'policy_digest':pv['receipt_digest']}
    # JSON serialization changes tuple to list; keep canonical form identical in memory and storage.
    return seal(json.loads(c.dumps(m)))


def permission(conn,wid,user,role,reviewer=False):
    if role not in ('editor','reviewer') or reviewer and role!='reviewer':fail('Action reservee aux utilisateurs habilites.',403)
    enforce_special(conn,wid,user,'imports')

def create_receipt(conn,space,role,user,state,m):
    r=new_row(m['company_id'],m['year_id'],{'format':'other','target_code':m['kind'],'mapping':c.dumps(m),'row_count':len(m['lines']),'error_count':0,'state':'completed','source_type':'manual'})
    state['rows'].setdefault(BATCH,[]).append(r)
    result=c.commit_workspace(conn,space,role,user,state,server_exchange_batch_id=r['id'])
    return {'id':r['id'],'revision':result['revision'],'sha256':m['sha256'],'official_posting':False}

@router.get('/workspaces/{wid}/sage-exchange')
def options(wid:str,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        sp,role=c.indexed_read(conn,wid,user);rec=c.record_map(json.loads(sp['state']));cid=sp['company_id'];packages,acks,reserved,targets,_=verify_receipts(rec);es,ls=l.group(rec)
        candidates=[]
        acknowledged={eid for pid,(r,m) in packages.items() if pid in acks and r['company']==cid for eid in m['entry_hashes']}
        for eid,e in es.items():
            if e['company']!=cid or exportability(e,es,reserved,acknowledged)!='exportable':continue
            j,_,total=l.validate_entry(rec,e,ls[eid]);candidates.append({'id':eid,'year_id':e['year'],'date':l.val(e,'accounting_date'),'number':l.val(e,'entry_number'),'piece':l.val(e,'piece_reference'),'total':l.fmt(total),'journal_id':j['id'],'journal_code':l.val(j,'code'),'accounts':[{ 'id':aid,'code':code} for aid,code in sorted({(l.val(x,'account_id'),x['ledger_account_code']) for x in ls[eid]})]})
        candidates.sort(key=lambda x:(x['date'],x['number'],x['id']))
        return {'revision':sp['revision'],'role':role,'actor_id':user['id'],'target_dossier':targets.get(cid),'mapped_accounts':{k:v for r,m in packages.values() if r['company']==cid for k,v in m['accounts']},'mapped_journals':{k:v for r,m in packages.values() if r['company']==cid for k,v in m['journals']},'candidates':candidates[:1000],'candidate_count':len(candidates),'packages':[{'id':i,'sha256':p['sha256'],'actor_id':p['actor_id'],'target_dossier':p['target_dossier'],'source_revision':p['source_revision'],'entries':len(p['entry_hashes']),'lines':len(p['lines']),'state':'reconciled_attested' if i in acks else 'prepared','ack_id':acks[i][0]['id'] if i in acks else None} for i,(r,p) in packages.items() if r['company']==cid], 'note':'Format neutre ; aucun envoi ni comptabilisation Sage.'}

@router.post('/workspaces/{wid}/sage-exchange/preview',dependencies=[Depends(c.write_guard)])
def preview(wid:str,p:Request,request: HttpRequest, user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        sp,role,state,rec=l.locked(conn,wid,user,p.revision,request=request);permission(conn,wid,user,role)
        return plan(rec,sp['company_id'],p,user['id'])

@router.post('/workspaces/{wid}/sage-exchange/packages',dependencies=[Depends(c.write_guard)])
def create(wid:str,p:Create,request: HttpRequest, user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        sp,role,state,rec=l.locked(conn,wid,user,p.revision,request=request);permission(conn,wid,user,role);m=plan(rec,sp['company_id'],p,user['id'])
        if p.preview_sha256!=m['sha256']:fail('Apercu obsolete ou modifie.',409)
        return create_receipt(conn,sp,role,user,state,m)

def package_workbook(pid,m):
    """Neutral exact-text workbook; not a native Sage import file."""
    from openpyxl import Workbook
    from openpyxl.utils import get_column_letter
    book=Workbook();ws=book.active;ws.title='Ecritures'
    cols=list(m['lines'][0])
    def text_row(sheet,items):
        sheet.append([str(v) if v is not None else '' for v in items])
        for cell in sheet[sheet.max_row]:
            cell.data_type='s';cell.number_format='@'
    text_row(ws,cols)
    for row in m['lines']:text_row(ws,[row[k] for k in cols])
    ws.freeze_panes='A2';ws.auto_filter.ref=ws.dimensions
    for i,key in enumerate(cols,1):
        ws.column_dimensions[get_column_letter(i)].width=36 if key in ('source_entry_id','source_line_id','label') else 21
    info=book.create_sheet('Lot');text_row(info,['Champ','Valeur'])
    for key,value in [('package_id',pid),('sha256',m['sha256']),('target_dossier',m['target_dossier']),
                      ('source_revision',m['source_revision']),('currency',m['currency']),
                      ('format','Neutre DIAVIFIN — non certifie Sage natif'),
                      ('auxiliary_mapping',c.dumps(m.get('auxiliary_mapping')))]:
        text_row(info,[key,value])
    info.column_dimensions['A'].width=24;info.column_dimensions['B'].width=90;info.freeze_panes='A2'
    out=io.BytesIO();book.save(out);return out.getvalue()


@router.get('/workspaces/{wid}/sage-exchange/packages/{pid}')
def download(wid:str,pid:str,format:Literal['json','csv','xlsx']='json',user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        sp,role=c.indexed_read(conn,wid,user);permission(conn,wid,user,role);rec=c.record_map(json.loads(sp['state']));packages,*_=verify_receipts(rec)
        if pid not in packages or packages[pid][0]['company']!=sp['company_id']:fail('Lot introuvable.',404)
        m=packages[pid][1];headers={'Cache-Control':'no-store','Content-Disposition':f'attachment; filename="diavifin-neutral-{pid}.{format}"'}
        if format=='json':return Response(c.dumps({'package_id':pid,**m}),media_type='application/json',headers=headers)
        if format=='xlsx':return Response(package_workbook(pid,m),media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',headers=headers)
        out=io.StringIO();cols=list(m['lines'][0]);w=csv.DictWriter(out,fieldnames=cols,delimiter=';');w.writeheader()
        def safe(v):
            x=str(v or '');return "'"+x if x.lstrip().startswith(('=','+','-','@')) or x[:1] in ('\t','\r','\n') else x
        for x in m['lines']:w.writerow({k:safe(v) for k,v in x.items()})
        return Response('\ufeff'+out.getvalue(),media_type='text/csv; charset=utf-8',headers=headers)

def reconcile_locked(conn,sp,role,user,state,rec,p,file_sha256=None):
    cid=sp['company_id'];packages,acks,_,_,external=verify_receipts(rec)
    if p.package_id not in packages or packages[p.package_id][0]['company']!=cid:fail('Lot introuvable.',404)
    _,pkg=packages[p.package_id]
    if p.package_id in acks:fail('Lot deja rapproche.',409)
    if user['id']==pkg['actor_id']:fail('Controleur distinct du preparateur requis.',403)
    if not p.confirm_independent_return or not l.text(p.evidence_reference,500):fail('Attester une source retour independante et documentee.')
    if p.package_sha256!=pkg['sha256']:fail('Empreinte de lot differente.',409)
    rows,ext=check_return(pkg,[x.model_dump() for x in p.lines]);keys={(cid,pkg['target_dossier'],x) for x in ext}
    if keys&external:fail('Identifiant ecriture externe deja rapproche.',409)
    m={'schema':SCHEMA,'kind':ACK,'company_id':cid,'year_id':pkg['year_id'],'source_revision':p.revision,'actor_id':user['id'],'target_dossier':pkg['target_dossier'],'package_id':p.package_id,'package_sha256':pkg['sha256'],'evidence_reference':p.evidence_reference,'lines':rows}
    if file_sha256 is not None:
        m['return_file']={'format':'neutral-csv-v1','text_sha256':file_sha256,'rows_sha256':digest(rows),'row_count':len(rows)}
    return create_receipt(conn,sp,role,user,state,seal(m))

@router.post('/workspaces/{wid}/sage-exchange/reconcile',dependencies=[Depends(c.write_guard)])
def reconcile(wid:str,p:Reconcile,request: HttpRequest, user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        sp,role,state,rec=l.locked(conn,wid,user,p.revision,request=request);permission(conn,wid,user,role,True)
        return reconcile_locked(conn,sp,role,user,state,rec,p)
