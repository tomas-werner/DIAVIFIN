"""Strict, versioned intake for nine-column Sage i7 TSV exports (RC11).
No posting, no CGNC mapping, no inferred journal grouping, no raw-file persistence.
The server recomputes the plan from the original bytes on commit.
"""
from collections import defaultdict, Counter
from datetime import date, datetime, timezone
from decimal import Decimal
from hashlib import sha256
from uuid import uuid4
import json, re
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from . import collaboration as c
from .write_access import get_policy, catalog

router = APIRouter(prefix='/api/collab')
MAX_BYTES=8*1024*1024
MAX_LINES=20000
MAX_ACCOUNTS=2000
MAX_UNITS=9007199254740991
ENCODINGS={'cp850':'cp850','utf8':'utf-8-sig','windows1252':'cp1252'}
MARKER='sage-intake-rc11-v1'
FIELDS=('opening_debit','opening_credit','movement_debit','movement_credit','closing_debit','closing_credit')

def fail(msg,code=422):
    raise HTTPException(code,msg)

def iso(s):
    try:
        if not isinstance(s,str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}',s):raise ValueError()
        return date.fromisoformat(s)
    except ValueError:fail('Date de période invalide.')

def amount(s, blank=False, signed=False):
    s=s.strip()
    if s=='':
        if blank:return None
        raise ValueError('Montant manquant')
    if not re.fullmatch(r'-?\d{1,13}(?:[,.]\d{1,4})?',s):raise ValueError('Montant décimal invalide')
    v=int(Decimal(s.replace(',','.'))*10000)
    if abs(v)>MAX_UNITS or (not signed and v<0):raise ValueError('Montant hors domaine')
    return v

def dec(v):
    return format(Decimal(v)/10000,'.4f')

def parse(raw,encoding,start,end,opening_code='RAN'):
    if not raw or len(raw)>MAX_BYTES:fail('Fichier vide ou supérieur à 8 Mio.',413 if len(raw)>MAX_BYTES else 422)
    if encoding not in ENCODINGS:fail('Encodage non pris en charge.')
    if not re.fullmatch(r'[A-Za-z0-9 _.-]{1,20}',opening_code):fail('Code du journal d’ouverture invalide.')
    opening_code=opening_code.upper()
    try:txt=raw.decode(ENCODINGS[encoding],errors='strict')
    except UnicodeError:fail('Encodage incompatible avec le fichier.')
    if any(ord(x)<32 and x not in '\t\r\n' or 127<=ord(x)<160 for x in txt):fail('Caractères de contrôle interdits.')
    lines=re.split(r'\r\n|\r|\n',txt)
    if len(lines)>MAX_LINES+1:fail('Fichier supérieur à 20 000 lignes.',413)
    accounts={};last={};last_date={};seen=set();issues=[];counts=Counter();journals=Counter();groups=defaultdict(int)
    min_date=None;max_date=None;valid=0;missing_piece=0;blank_balance=0;ran=0;dups=0;group_missing=0;debit=credit=0
    def issue(code,n):
        counts[code]+=1
        if len(issues)<100:issues.append({'line':n,'code':code})
    for n,line in enumerate(lines,1):
        if not line.strip():continue
        if len(line)>8192:issue('LINE_TOO_LONG',n);continue
        cols=[x.strip() for x in line.split('\t')]
        if len(cols)!=9:issue('COLUMN_COUNT',n);continue
        ac,ds,j,p,label,letter,d,cr,b=cols
        try:
            if not re.fullmatch(r'[0-9A-Za-z._-]{1,40}',ac) or not j or len(j)>40 or not label or len(label)>4000:raise ValueError('FIELD')
            if not re.fullmatch(r'\d{6}',ds):raise ValueError('DATE_FORMAT')
            day=date(2000+int(ds[4:]),int(ds[2:4]),int(ds[:2]))
            if not start<=day<=end:raise ValueError('DATE_SCOPE')
            dr,cc=amount(d,True),amount(cr,True)
            if dr is None and cc is None:raise ValueError('MISSING_BOTH_AMOUNTS')
            dr,cc=dr or 0,cc or 0
            if dr and cc:raise ValueError('TWO_SIDES')
            cum=amount(b,True,True)
        except ValueError as e:
            code=str(e)
            issue(code if code in {'FIELD','DATE_FORMAT','DATE_SCOPE','MISSING_BOTH_AMOUNTS','TWO_SIDES'} else 'INVALID_DATE_OR_AMOUNT',n);continue
        key=(ac,day.isoformat(),j,p,label,letter,dr,cc,cum)
        if key in seen:dups+=1;issue('POTENTIAL_DUPLICATE',n)
        seen.add(key)
        if ac in last_date and day<last_date[ac]:issue('ACCOUNT_DATE_ORDER',n)
        last_date[ac]=day
        expected=last.get(ac,0)+dr-cc;last[ac]=expected
        if cum is None:blank_balance+=1
        if cum!=expected and not (cum is None and expected==0):issue('RUNNING_BALANCE',n)
        is_open=j.upper()==opening_code
        if is_open and day!=start:issue('OPENING_DATE',n)
        if ac not in accounts:
            if len(accounts)>=MAX_ACCOUNTS:fail('Plus de 2 000 comptes : fractionnement contrôlé requis.',413)
            accounts[ac]={'gross_open_d':0,'gross_open_c':0,'md':0,'mc':0,'source_lines':[]}
        a=accounts[ac];a['source_lines'].append(n);a['gross_open_d' if is_open else 'md']+=dr;a['gross_open_c' if is_open else 'mc']+=cc
        ran+=int(is_open);debit+=dr;credit+=cc;valid+=1;journals[j]+=1
        min_date=day if min_date is None else min(day,min_date);max_date=day if max_date is None else max(day,max_date)
        if not p:missing_piece+=1;group_missing+=1
        else:groups[(day,j,p)]+=dr-cc
    if not valid:issue('EMPTY',0)
    if min_date!=start:issue('START_NOT_COVERED',0)
    if not ran:issue('NO_OPENING_JOURNAL',0)
    output=[];totals=[0]*6;gross=[0,0]
    for ac,a in sorted(accounts.items()):
        op=a['gross_open_d']-a['gross_open_c'];cl=op+a['md']-a['mc']
        vals=[max(op,0),max(-op,0),a['md'],a['mc'],max(cl,0),max(-cl,0)]
        totals=[x+y for x,y in zip(totals,vals)];gross[0]+=a['gross_open_d'];gross[1]+=a['gross_open_c']
        if any(x>MAX_UNITS for x in vals):issue('ACCOUNT_OVERFLOW',0)
        output.append({'account_code':ac,**dict(zip(FIELDS,map(dec,vals))),'source_lines':a['source_lines']})
    for idx,name in ((0,'OPENING_GAP'),(2,'MOVEMENT_GAP'),(4,'CLOSING_GAP')):
        if totals[idx]!=totals[idx+1]:issue(name,0)
    if any(x>MAX_UNITS for x in totals+[debit,credit]+gross):issue('TOTAL_OVERFLOW',0)
    summary={'sha256':sha256(raw).hexdigest(),'encoding':encoding,'opening_code':opening_code,'lines':valid,'accounts':len(output),'first_date':str(min_date) if min_date else None,'last_date':str(max_date) if max_date else None,'period_start':str(start),'period_end':str(end),'gross_debit':dec(debit),'gross_credit':dec(credit),'gross_opening_debit':dec(gross[0]),'gross_opening_credit':dec(gross[1]),'totals':dict(zip(FIELDS,map(dec,totals))),'opening_lines':ran,'missing_piece':missing_piece,'blank_reported_balance':blank_balance,'potential_duplicates':dups,'unbalanced_piece_groups':sum(v!=0 for v in groups.values()),'piece_groups':len(groups),'journals':dict(sorted(journals.items())),'blocking_counts':dict(counts),'issues':issues,'eligible':not counts}
    return summary,output

def active(state,code):return [r for r in state['rows'].get(code,[]) if not r.get('deleted')]
def context(state,period_id):
    cos=active(state,'core.company')
    if len(cos)!=1:fail('Créer une société dans le dossier avant l’import.')
    co=cos[0];currency=co['values'].get('currency_code')
    if not isinstance(currency,str) or not re.fullmatch('[A-Z]{3}',currency):fail('Devise de la société obligatoire.')
    period=next((r for r in active(state,'core.period') if r['id']==period_id),None)
    if not period or period.get('company')!=co['id']:fail('Période introuvable.',404)
    pv=period['values'];yr=next((r for r in active(state,'core.fiscal_year') if r['id']==pv.get('fiscal_year_id')),None)
    if not yr or yr.get('company')!=co['id'] or period.get('year')!=yr['id']:fail('Contexte exercice incompatible.')
    yv=yr['values'];start,end=iso(pv.get('start_date')),iso(pv.get('end_date'))
    if start!=iso(yv.get('start_date')) or not start<=end<=iso(yv.get('end_date')):fail('La période doit commencer au premier jour de l’exercice (cumul à date).')
    if any(v.get('closed') in (True,'true','1',1) for v in (pv,yv)):fail('Exercice ou période clôturé.')
    return co,yr,period,currency,start,end

def receipt(row):
    try:
        m=row['values'].get('mapping');m=json.loads(m) if isinstance(m,str) else m
        return m if isinstance(m,dict) and m.get('engine')==MARKER else None
    except (ValueError,TypeError,KeyError):return None

def validate_receipts(previous,records,server_batch_id=None):
    """Server-origin receipts are immutable; old ordinary import batches unchanged."""
    for rid,(code,r) in records.items():
        if code!='imports.batch':continue
        old=previous.get(rid);old_receipt=receipt(old[1]) if old and old[0]==code else None
        new_receipt=receipt(r)
        if old_receipt and (r['values']!=old[1]['values'] or r.get('deleted')!=old[1].get('deleted')):fail('Reçu Sage serveur immuable.')
        if new_receipt and not old_receipt and rid!=server_batch_id:fail('Reçu Sage serveur : utiliser le connecteur contrôlé.',403)

def permissions(conn,wid,user,role,need_accounts=False):
    if role not in ('editor','reviewer'):fail('Lecture seule.',403)
    policy=get_policy(conn,wid,user['id'])
    if policy is None:return
    fam=catalog()[0]
    codes=['imports.batch','accounting.balance_snapshot','accounting.balance_line']+(['accounting.account'] if need_accounts else [])
    if 'imports' not in policy['special'] or any('create' not in policy['families'].get(fam[x],[]) for x in codes):fail('Import hors habilitation.',403)

def plan(state,revision,raw,encoding,period_id,opening_code):
    co,yr,p,currency,start,end=context(state,period_id)
    summary,rows=parse(raw,encoding,start,end,opening_code)
    bycode=defaultdict(list)
    for r in active(state,'accounting.account'):
        if r.get('company')==co['id'] and isinstance(r['values'].get('code'),str):bycode[r['values']['code']].append(r)
    missing=[];invalid=[]
    for x in rows:
        ac=x['account_code'];found=bycode.get(ac,[])
        if not found:missing.append(ac)
        elif len(found)!=1 or found[0].get('year') not in ('',None) or found[0]['values'].get('active') in (False,'false','0',0):invalid.append(ac)
        else:x['account_id']=found[0]['id']
    existing=[(r,receipt(r)) for r in state['rows'].get('imports.batch',[])]
    duplicate=any(m and m.get('sha256')==summary['sha256'] and r.get('year')==yr['id'] for r,m in existing)
    revs=[]
    for r in state['rows'].get('accounting.balance_snapshot',[]):
        if r['values'].get('period_id')==period_id:
            v=r['values'].get('revision')
            if not re.fullmatch(r'[1-9]\d{0,9}',str(v)) or int(v)>=2147483646:fail('Révisions de balance invalides.')
            revs.append(int(v))
    result={**summary,'workspace_revision':revision,'company':co['values'].get('legal_name'),'currency':currency,'year_id':yr['id'],'period_id':p['id'],'new_version':max(revs,default=0)+1,'missing_accounts':missing,'invalid_accounts':invalid,'duplicate_import':duplicate,'eligible':summary['eligible'] and not duplicate and not invalid}
    result['preview_id']=sha256(c.dumps({'revision':revision,'period':period_id,'sha256':summary['sha256'],'encoding':encoding,'opening_code':summary['opening_code']}).encode()).hexdigest()
    return result,rows

def new_row(co,yr,values):
    now=datetime.now(timezone.utc).isoformat();return {'id':str(uuid4()),'company':co,'year':yr,'values':values,'status':'draft','created':now,'updated':now,'version':1}

def make_rows(state,summary,rows,provisional):
    if not summary['eligible']:fail('Import bloqué : corriger les anomalies, le contexte ou le doublon.')
    if summary['missing_accounts'] and not provisional:fail('Comptes manquants : créer le plan ou autoriser les comptes provisoires.')
    co,yr,p,currency,*_=context(state,summary['period_id']);co,yr=co['id'],yr['id'];p=p['id']
    def add(code,year,values):
        row=new_row(co,year,values);state['rows'].setdefault(code,[]).append(row);return row['id']
    sid=add('accounting.balance_snapshot',yr,{'period_id':p,'revision':summary['new_version'],'label':'Sage · balance de l’export '+summary['last_date']+' · '+summary['sha256'][:12],'source_type':'import'})
    lines=[]
    for x in rows:
        aid=x.get('account_id')
        if not aid:aid=add('accounting.account','',{'code':x['account_code'],'name':'Compte provisoire '+x['account_code'],'account_class':'non_classe','nature':'other','active':True,'source_type':'import'})
        bid=add('accounting.balance_line',yr,{'snapshot_id':sid,'account_id':aid,**{k:x[k] for k in FIELDS},'comment':'Import contrôlé Sage '+summary['sha256'][:12]+' ; voir reçu de collecte.','source_type':'import'})
        lines.append({'record_id':bid,'account_id':aid,'account_code':x['account_code'],'source_lines':x['source_lines'],**{k:x[k] for k in FIELDS}})
    manifest={k:v for k,v in summary.items() if k not in ('issues','missing_accounts','invalid_accounts','eligible','preview_id','company')}
    manifest.update(engine=MARKER,snapshot_id=sid,lines_manifest=lines,provisional_accounts=summary['missing_accounts'],coverage_attested=True,opening_attested=True)
    bid=add('imports.batch',yr,{'period_id':p,'format':'other','target_code':'accounting.balance_snapshot','row_count':summary['lines'],'error_count':0,'state':'completed','mapping':c.dumps(manifest),'source_type':'import'})
    return sid,bid

@router.get('/workspaces/{wid}/sage-intake')
def options(wid:str,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        space,role=c.indexed_read(conn,wid,user);state=json.loads(space['state']);periods=[]
        for p in active(state,'core.period'):
            try:co,yr,_,curr,start,end=context(state,p['id'])
            except HTTPException:continue
            periods.append({'id':p['id'],'label':p['values'].get('label'),'start':str(start),'end':str(end),'currency':curr})
        history=[]
        for r in active(state,'imports.batch'):
            m=receipt(r)
            if m:history.append({'id':r['id'],'snapshot_id':m['snapshot_id'],'sha256':m['sha256'],'lines':m['lines'],'period_end':m['period_end'],'first_date':m['first_date'],'last_date':m['last_date']})
        return {'label':space['label'],'revision':space['revision'],'role':role,'periods':periods,'receipts':history}

@router.post('/workspaces/{wid}/sage-intake/preview',dependencies=[Depends(c.write_guard)])
def preview(wid:str,file:UploadFile=File(...),period_id:str=Form(...,max_length=128),encoding:str=Form('cp850'),opening_code:str=Form('RAN'),user=Depends(c.require_user)):
    raw=file.file.read(MAX_BYTES+1)
    with c.engine().begin() as conn:
        space,role=c.indexed_read(conn,wid,user);permissions(conn,wid,user,role)
        summary,rows=plan(json.loads(space['state']),space['revision'],raw,encoding,period_id,opening_code)
        return {'summary':summary,'balance':rows}

@router.post('/workspaces/{wid}/sage-intake/commit',dependencies=[Depends(c.write_guard)])
def commit(wid:str,file:UploadFile=File(...),period_id:str=Form(...,max_length=128),encoding:str=Form('cp850'),opening_code:str=Form('RAN'),preview_id:str=Form(...,max_length=64),revision:int=Form(...,ge=0),confirm_coverage:bool=Form(False),confirm_opening:bool=Form(False),provisional:bool=Form(False),user=Depends(c.require_user)):
    if not confirm_coverage or not confirm_opening:fail('Confirmer la couverture de la période et le journal de reports à nouveau.')
    raw=file.file.read(MAX_BYTES+1)
    with c.engine().begin() as conn:
        space,role=c.lock_workspace(conn,wid,user);permissions(conn,wid,user,role)
        if revision!=space['revision']:fail('Dossier modifié : refaire la prévisualisation.',409)
        state=json.loads(space['state']);summary,rows=plan(state,revision,raw,encoding,period_id,opening_code)
        if preview_id!=summary['preview_id']:fail('Fichier ou paramètres modifiés : refaire la prévisualisation.',409)
        permissions(conn,wid,user,role,bool(summary['missing_accounts']))
        sid,bid=make_rows(state,summary,rows,provisional)
        result=c.commit_workspace(conn,space,role,user,state,server_sage_batch_id=bid)
        return {'snapshot_id':sid,'batch_id':bid,'revision':result['revision'],'accounts':summary['accounts'],'lines':summary['lines'],'sha256':summary['sha256']}

@router.get('/workspaces/{wid}/sage-intake/receipts/{rid}')
def get_receipt(wid:str,rid:str,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        space,_=c.indexed_read(conn,wid,user);state=json.loads(space['state']);records=c.record_map(state);pair=records.get(rid)
        m=receipt(pair[1]) if pair and pair[0]=='imports.batch' and not pair[1].get('deleted') else None
        if not m:fail('Reçu introuvable.',404)
        # The receipt is original evidence, not a guarantee of current draft values.
        changes=[];original={x['record_id']:x for x in m['lines_manifest']}
        for lid,x in original.items():
            cur=records.get(lid)
            if not cur or cur[0]!='accounting.balance_line' or cur[1].get('deleted'):changes.append({'record_id':lid,'reason':'absent_or_deleted'});continue
            v=cur[1]['values'];a=records.get(v.get('account_id')) if isinstance(v.get('account_id'),str) else None
            if v.get('snapshot_id')!=m['snapshot_id'] or v.get('account_id')!=x['account_id'] or not a or a[0]!='accounting.account' or a[1].get('deleted') or a[1]['values'].get('code')!=x['account_code'] or any(str(v.get(k))!=x[k] for k in FIELDS):changes.append({'record_id':lid,'reason':'source_values_changed'})
        for r in active(state,'accounting.balance_line'):
            if r['values'].get('snapshot_id')==m['snapshot_id'] and r['id'] not in original:changes.append({'record_id':r['id'],'reason':'additional_line'})
        parent=records.get(m['snapshot_id'])
        if not parent or parent[0]!='accounting.balance_snapshot' or parent[1].get('deleted') or parent[1]['values'].get('period_id')!=m['period_id'] or parent[1]['values'].get('revision')!=m['new_version']:changes.append({'record_id':m['snapshot_id'],'reason':'snapshot_changed'})
        try:
            _,_,_,currency,start,end=context(state,m['period_id'])
            if currency!=m['currency'] or str(start)!=m['period_start'] or str(end)!=m['period_end']:changes.append({'record_id':m['period_id'],'reason':'period_context_changed'})
        except HTTPException:
            # A normally closed period is not necessarily altered, but cannot be verified by this open-period intake.
            changes.append({'record_id':m['period_id'],'reason':'period_context_unavailable_or_closed'})
        return {'receipt':m,'current_revision':space['revision'],'matches_original':not changes,'changes':changes}
