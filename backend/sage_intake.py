"""Strict, versioned intake for nine-column Sage i7 TSV exports (RC11).
No automatic posting or inferred grouping. V4 optionally creates controlled journal drafts and mapped analytical drafts.
The server recomputes the plan from the original bytes on commit.
"""
from collections import defaultdict, Counter
from datetime import date, datetime, timezone
from decimal import Decimal
from hashlib import sha256
from uuid import uuid4
import json, re
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, Request, Response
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

def parse(raw,encoding,start,end,opening_code='RAN',detail=None,*,source_issues=None):
    if not raw or len(raw)>MAX_BYTES:fail('Fichier vide ou supérieur à 8 Mio.',413 if len(raw)>MAX_BYTES else 422)
    if encoding not in ENCODINGS:fail('Encodage non pris en charge.')
    if not re.fullmatch(r'[A-Za-z0-9 _.-]{1,20}',opening_code):fail('Code du journal d’ouverture invalide.')
    opening_code=opening_code.upper()
    try:txt=raw.decode(ENCODINGS[encoding],errors='strict')
    except UnicodeError:fail('Encodage incompatible avec le fichier.')
    if any(ord(x)<32 and x not in '\t\r\n' or 127<=ord(x)<160 for x in txt):fail('Caractères de contrôle interdits.')
    lines=re.split(r'\r\n|\r|\n',txt)
    if len(lines)>MAX_LINES+1:fail('Fichier supérieur à 20 000 lignes.',413)
    canonical=[]
    accounts={};last={};last_date={};seen=set();issues=[];counts=Counter();journals=Counter();groups=defaultdict(int)
    min_date=None;max_date=None;valid=0;missing_piece=0;blank_balance=0;ran=0;dups=0;group_missing=0;debit=credit=0
    def issue(code,n):
        counts[code]+=1
        if source_issues is not None:
            source_issues.append(dict(source_line=n or None, issue=code))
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
        if detail is not None:detail.append({'source_line':n,'account_code':ac,'date':day.isoformat(),'journal':j,'piece':p,'label':label,'matching_code':letter,'debit':dr,'credit':cc})
        key=(ac,day.isoformat(),j,p,label,letter,dr,cc,cum)
        # Preserve multiplicity and leading zeros. Ignore encoding, numeric
        # presentation, ordering and redundant running balances already checked.
        canonical.append(key[:-1])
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
    summary['journal_content_sha256']=sha256(c.dumps(sorted(canonical)).encode()).hexdigest()
    # A new matching code must not recreate balances or accounting entries.
    # Sort *after* dropping the code so a relettering cannot reorder tied rows.
    # This additional fingerprint is only a veto, never proof for recovery.
    movements = sorted((ac, day, journal, piece, label, dr, cr)
                       for ac, day, journal, piece, label, _, dr, cr in canonical)
    summary['journal_without_matching_sha256'] = sha256(c.dumps(movements).encode()).hexdigest()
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

def cumulative_manifest(m):
    """The owned manifest never changes. Inherited groups point to earlier entries,
    with their source positions in this cumulative export (not the older file).
    """
    own=m.get('journal_manifest',[])
    inherited=m.get('inherited_manifest',[])
    if not isinstance(own,list) or not isinstance(inherited,list):
        fail('Manifestes Sage invalides.')
    items=inherited+own
    keys=[(x['date'],x['journal'],x['piece']) for x in items]
    ids=[x['entry_id'] for x in items]
    if len(keys)!=len(set(keys)) or len(ids)!=len(set(ids)):
        fail('Groupes Sage cumulatifs dupliqués.')
    return items


def verify_journal_receipts(records):
    """Verify ownership once and reconcile every cumulative receipt to the journal.
    Inherited entries retain their original batch, period and integrity digest.
    """
    try:
        _verify_journal_receipts(records)
    except (KeyError,TypeError,ValueError,AttributeError,ArithmeticError):
        fail('Manifeste ou relations du journal Sage incohérents.')


def _verify_journal_receipts(records):
    from .accounting_ledger import ENTRY, LINE, managed
    from .sage_distribution import journal_digest
    children=defaultdict(list)
    for lid,(code,line) in records.items():
        if code==LINE and isinstance(line['values'].get('entry_id'),str):
            children[line['values']['entry_id']].append((lid,line))
    marked=set()
    successors=set()
    for bid,(code,batch) in records.items():
        m=receipt(batch) if code=='imports.batch' else None
        if not m:continue
        parent_id=m.get('incremental_parent_id')
        if ('incremental_parent_id' in m or 'inherited_manifest' in m) and (not parent_id or not m.get('journal_manifest')):
            fail('Reçu incrémental incomplet.')
        if 'journal_manifest' not in m:continue
        if batch.get('deleted') or not isinstance(m['journal_manifest'],list) or not m['journal_manifest']:
            fail('Reçu de journal Sage incohérent.')
        combined=cumulative_manifest(m)
        if parent_id:
            if parent_id in successors or m.get('parent_batch_id'):
                fail('Chaîne Sage incrémentale non linéaire.')
            successors.add(parent_id)
            pair=records.get(parent_id)
            prior=receipt(pair[1]) if pair and pair[0]=='imports.batch' and not pair[1].get('deleted') else None
            if (not prior or not prior.get('journal_manifest') or pair[1]['company']!=batch['company'] or pair[1]['year']!=batch['year']
                or any(prior.get(k)!=m.get(k) for k in ('period_start','currency','encoding','opening_code'))
                or not iso(prior['period_end'])<iso(m['period_end'])):
                fail('Parent ou couverture du reçu incrémental incohérents.')
            old={x['entry_id']:x for x in cumulative_manifest(prior)}
            inherited=m['inherited_manifest']
            if {x['entry_id'] for x in inherited}!=set(old):
                fail('Inventaire des groupes hérités incohérent.')
            for item in inherited:
                original=old[item['entry_id']]
                if ({k:v for k,v in item.items() if k!='source_lines'}!={k:v for k,v in original.items() if k!='source_lines'}
                    or len(item['source_lines'])!=len(original['source_lines'])):
                    fail('Identité ou empreinte du groupe hérité modifiée.')
        elif m.get('parent_batch_id'):
            p=records.get(m['parent_batch_id'])
            prior=receipt(p[1]) if p and p[0]=='imports.batch' else None
            if not prior or prior.get('journal_manifest') or any(prior.get(k)!=m.get(k) for k in ('snapshot_id','sha256','lines_manifest','period_id')):
                fail('Reprise Sage sans reçu de balance initiale correspondant.')
        own={x['entry_id'] for x in m['journal_manifest']}
        seen=[];amounts=defaultdict(lambda:[Decimal(0)]*4)
        account_positions=defaultdict(list)
        for item in combined:
            eid=item['entry_id'];pair=records.get(eid)
            owned=eid in own
            if not pair or pair[0]!=ENTRY or (owned and eid in marked):
                fail('Écriture Sage absente ou dupliquée dans les reçus.')
            e=pair[1];v=e['values'];ids=item['line_ids'];src=item['source_lines'];ls=children[eid]
            if (not managed(e) or e['company']!=batch['company'] or e['year']!=batch['year']
                or v.get('source_type')!='import' or v.get('piece_reference')!=item['piece'] or v.get('accounting_date')!=item['date']
                or not isinstance(ids,list) or not isinstance(src,list) or any(type(n) is not int or n<1 for n in src)
                or len(ids)!=len(src) or len(ids)!=len(set(ids)) or set(ids)!={lid for lid,_ in ls}):
                fail('Relations du journal Sage incohérentes.')
            if owned:
                if e.get('sage_source')!={'batch_id':bid,'sha256':m['sha256'],'source_lines':src}:
                    fail('Provenance du groupe Sage incohérente.')
                if parent_id:
                    period=records.get(item.get('period_id'))
                    if (not period or period[0]!='core.period' or period[1].get('deleted') or period[1].get('company')!=batch['company']
                        or period[1].get('year')!=batch['year'] or period[1]['values'].get('period_type')!='month'
                        or v.get('period_id')!=item['period_id'] or not iso(prior['period_end'])<iso(item['date'])<=iso(m['period_end'])
                        or not iso(period[1]['values']['start_date'])<=iso(item['date'])<=iso(period[1]['values']['end_date'])):
                        fail('Période mensuelle du groupe incrémental incohérente.')
                elif v.get('period_id')!=m['period_id']:
                    fail('Période du journal Sage incohérente.')
                marked.add(eid)
            # Inherited group provenance is verified in its owning receipt.
            if any(not managed(line) or line['company']!=e['company'] or line['year']!=e['year']
                or line['values'].get('source_type')!='import' or line['status']!=e['status']
                or bool(line.get('deleted'))!=bool(e.get('deleted')) for _,line in ls):
                fail('Lignes Sage hors contexte ou statut incohérent.')
            journal=records.get(v['journal_id']);opening=item['journal'].upper()==m['opening_code']
            if (not journal or journal[0]!='accounting.journal' or journal[1]['company']!=e['company']
                or journal[1]['values'].get('code')!=item['journal'] or journal_digest(e,[line for _,line in ls])!=item.get('integrity_sha256')):
                fail('Empreinte ou journal source Sage incohérent.')
            by_id=dict(ls)
            for lid,n in zip(ids,src):
                line=by_id[lid];aid=line['values']['account_id'];tot=amounts[aid];i=0 if opening else 2
                tot[i]+=Decimal(line['values']['debit']);tot[i+1]+=Decimal(line['values']['credit'])
                account_positions[aid].append(n)
            seen.extend(src)
        expected=[n for x in m['lines_manifest'] for n in x['source_lines']]
        if len(seen)!=len(set(seen)) or sorted(seen)!=sorted(expected):
            fail('Couverture des lignes source Sage incohérente.')
        if set(amounts)!={x['account_id'] for x in m['lines_manifest']}:
            fail('Comptes de la balance et du journal Sage divergents.')
        if parent_id and (len(m['lines_manifest'])!=len(amounts) or len(seen)!=m['lines']):
            fail('Inventaire de la balance cumulative incohérent.')
        for x in m['lines_manifest']:
            aid=x['account_id']
            if parent_id and sorted(account_positions[aid])!=sorted(x['source_lines']):
                fail('Affectation des positions source aux comptes incohérente.')
            od,oc,md,mc=amounts[aid];net=od-oc;ending=net+md-mc
            actual=(max(net,0),max(-net,0),md,mc,max(ending,0),max(-ending,0))
            if actual!=tuple(Decimal(x[k]) for k in FIELDS):
                fail('Montants du journal Sage et de la balance source divergents.')
    if marked!={rid for rid,(code,row) in records.items() if 'sage_source' in row}:
        fail('Provenance Sage sans reçu lié.')


def validate_receipts(previous,records,server_batch_id=None):
    """Server-origin receipts are immutable; old ordinary import batches unchanged."""
    for rid,(code,r) in records.items():
        if code!='imports.batch':continue
        old=previous.get(rid);old_receipt=receipt(old[1]) if old and old[0]==code else None
        new_receipt=receipt(r)
        if old_receipt and (r['values']!=old[1]['values'] or r.get('deleted')!=old[1].get('deleted')):fail('Reçu Sage serveur immuable.')
        if new_receipt and not old_receipt and rid!=server_batch_id:fail('Reçu Sage serveur : utiliser le connecteur contrôlé.',403)
    verify_journal_receipts(records)

def permissions(conn,wid,user,role,need_accounts=False):
    if role not in ('editor','reviewer'):fail('Lecture seule.',403)
    policy=get_policy(conn,wid,user['id'])
    if policy is None:return
    fam=catalog()[0]
    codes=['imports.batch','accounting.balance_snapshot','accounting.balance_line']+(['accounting.account'] if need_accounts else [])
    if 'imports' not in policy['special'] or any('create' not in policy['families'].get(fam[x],[]) for x in codes):fail('Import hors habilitation.',403)

def checked_workspace(conn, wid, request, user, *, for_import):
    """Revalidate the session under the same locks as the Sage operation."""
    space, role = c.indexed_read(conn, wid, user)
    c.lock_accounts(conn, user['id'])
    c.live_session(conn, request, user)
    if for_import:
        permissions(conn, wid, user, role)
    return space, role


def plan(state,revision,raw,encoding,period_id,opening_code,detail=None,*,source_issues=None):
    co,yr,p,currency,start,end=context(state,period_id)
    summary,rows=parse(raw,encoding,start,end,opening_code,detail,source_issues=source_issues)
    bycode=defaultdict(list)
    for r in active(state,'accounting.account'):
        if r.get('company')==co['id'] and isinstance(r['values'].get('code'),str):bycode[r['values']['code']].append(r)
    from .account_code_policy import current as code_policy, exact as exact_code
    policy=code_policy(c.record_map(state),co['id'])
    missing=[];invalid=[]
    for x in rows:
        ac=x['account_code'];found=bycode.get(ac,[])
        if policy and (not exact_code(ac,policy['values']['general_length']) or not found):
            if not found:missing.append(ac)
            invalid.append(ac)
        elif not found:missing.append(ac)
        elif len(found)!=1 or found[0].get('year') not in ('',None) or found[0]['values'].get('active') in (False,'false','0',0):invalid.append(ac)
        else:x['account_id']=found[0]['id']
    existing = [m for r in state['rows'].get('imports.batch', [])
                if r.get('year') == yr['id'] and (m := receipt(r))]
    duplicate = any(m.get('sha256') == summary['sha256'] for m in existing)
    equivalent = not duplicate and any(
        m.get('journal_content_sha256') == summary['journal_content_sha256'] for m in existing)
    # Always prefer an exact receipt. A balance can be resumed in detail only
    # from that original file. Never infer a missing fingerprint on old receipts.
    matching_only = not (duplicate or equivalent) and any(
        m.get('journal_without_matching_sha256') == summary['journal_without_matching_sha256']
        and m.get('journal_content_sha256')
        and m['journal_content_sha256'] != summary['journal_content_sha256']
        for m in existing)
    summary['equivalent_export']=equivalent
    summary['matching_only_change']=matching_only
    duplicate=duplicate or equivalent or matching_only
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

def make_rows(state,summary,rows,provisional,detailed=False):
    if not summary['eligible']:fail('Import bloqué : corriger les anomalies, le contexte ou le doublon.')
    if summary['missing_accounts'] and not provisional:fail('Comptes manquants : créer le plan ou autoriser les comptes provisoires.')
    co,yr,p,currency,*_=context(state,summary['period_id']);co,yr=co['id'],yr['id'];p=p['id']
    def add(code,year,values):
        row=new_row(co,year,values);state['rows'].setdefault(code,[]).append(row);return row['id']
    sid=add('accounting.balance_snapshot',yr,{'period_id':p,'revision':summary['new_version'],'label':'Sage · balance de l’export '+summary['last_date']+' · '+summary['sha256'][:12],'source_type':'import'})
    lines=[]
    for x in rows:
        aid=x.get('account_id')
        if not aid:aid=add('accounting.account','',{'code':x['account_code'],'name':'Compte provisoire '+x['account_code'],'account_class':x['account_code'][0] if detailed else 'non_classe','nature':'other','active':True,'source_type':'import'})
        bid=add('accounting.balance_line',yr,{'snapshot_id':sid,'account_id':aid,**{k:x[k] for k in FIELDS},'comment':'Import contrôlé Sage '+summary['sha256'][:12]+' ; voir reçu de collecte.','source_type':'import'})
        lines.append({'record_id':bid,'account_id':aid,'account_code':x['account_code'],'source_lines':x['source_lines'],**{k:x[k] for k in FIELDS}})
    manifest={k:v for k,v in summary.items() if k not in ('issues','missing_accounts','invalid_accounts','eligible','preview_id','company')}
    manifest.update(engine=MARKER,snapshot_id=sid,lines_manifest=lines,provisional_accounts=summary['missing_accounts'],coverage_attested=True,opening_attested=True)
    bid=add('imports.batch',yr,{'period_id':p,'format':'other','target_code':'accounting.balance_snapshot','row_count':summary['lines'],'error_count':0,'state':'completed','mapping':c.dumps(manifest),'source_type':'import'})
    return sid,bid

@router.get('/workspaces/{wid}/sage-intake')
def options(wid:str,request:Request,response:Response,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        space,role=checked_workspace(conn,wid,request,user,for_import=False)
        response.headers['Cache-Control']='no-store'
        state=json.loads(space['state']);periods=[]
        for p in active(state,'core.period'):
            try:co,yr,_,curr,start,end=context(state,p['id'])
            except HTTPException:continue
            periods.append({'id':p['id'],'label':p['values'].get('label'),'start':str(start),'end':str(end),'currency':curr})
        history=[]
        for r in active(state,'imports.batch'):
            m=receipt(r)
            if m:
                history.append(dict(id=r['id'], snapshot_id=m['snapshot_id'], sha256=m['sha256'],
                                    lines=m['lines'], period_end=m['period_end'], first_date=m['first_date'],
                                    last_date=m['last_date'], journal_entries=len(cumulative_manifest(m)),
                                    new_journal_entries=len(m.get('journal_manifest', [])),
                                    parent_batch_id=m.get('parent_batch_id'),
                                    incremental_parent_id=m.get('incremental_parent_id'),
                                    review_at_import=m.get('review_at_import')))
        return {'label':space['label'],'revision':space['revision'],'role':role,'periods':periods,'receipts':history}

@router.post('/workspaces/{wid}/sage-intake/preview',dependencies=[Depends(c.write_guard)])
def preview(wid:str,request:Request,response:Response,file:UploadFile=File(...),period_id:str=Form(...,max_length=128),encoding:str=Form('cp850'),opening_code:str=Form('RAN'),user=Depends(c.require_user)):
    raw=file.file.read(MAX_BYTES+1)
    with c.engine().begin() as conn:
        space,role=checked_workspace(conn,wid,request,user,for_import=True)
        response.headers['Cache-Control']='no-store'
        state=json.loads(space['state']);detail=[]
        summary,rows=plan(state,space['revision'],raw,encoding,period_id,opening_code,detail)
        from .sage_distribution import plan as distribution_plan
        distribution,_=distribution_plan(state,summary,rows,detail,with_diagnostic=True)
        return {'summary':summary,'balance':rows,'distribution':distribution}

@router.post('/workspaces/{wid}/sage-intake/diagnostic-export',dependencies=[Depends(c.write_guard)])
def export_diagnostic(wid:str,request:Request,file:UploadFile=File(...),
                      period_id:str=Form(...,max_length=128),encoding:str=Form('cp850'),
                      opening_code:str=Form('RAN'),preview_id:str=Form(...,pattern='^[a-f0-9]{64}$'),
                      revision:int=Form(...,ge=0),include_ledger:bool=Form(False),
                      user=Depends(c.require_user)):
    from .review_exports import diagnostic_download
    raw=file.file.read(MAX_BYTES+1)
    with c.engine().begin() as conn:
        space,role=checked_workspace(conn,wid,request,user,for_import=True)
        if space['revision']!=revision:
            fail('Dossier modifié. Refaire l’aperçu.',409)
        detail=[];issues=[]
        summary,_=plan(json.loads(space['state']),revision,raw,encoding,period_id,opening_code,
                       detail,source_issues=issues)
        if summary['preview_id']!=preview_id:
            fail('Source ou options modifiées. Refaire l’aperçu.',409)
    return diagnostic_download(wid,summary,detail,issues,include_ledger=include_ledger)


@router.post('/workspaces/{wid}/sage-intake/commit',dependencies=[Depends(c.write_guard)])
def commit(wid:str,request:Request,response:Response,file:UploadFile=File(...),period_id:str=Form(...,max_length=128),encoding:str=Form('cp850'),opening_code:str=Form('RAN'),preview_id:str=Form(...,max_length=64),revision:int=Form(...,ge=0),confirm_coverage:bool=Form(False),confirm_opening:bool=Form(False),provisional:bool=Form(False),detailed:bool=Form(False),confirm_groups:bool=Form(False),auto_statements:bool=Form(False),confirm_preclosing:bool=Form(False),user=Depends(c.require_user)):
    if not confirm_coverage or not confirm_opening:fail('Confirmer la couverture de la période et le journal de reports à nouveau.')
    raw=file.file.read(MAX_BYTES+1)
    with c.engine().begin() as conn:
        space,role=checked_workspace(conn,wid,request,user,for_import=True)
        response.headers['Cache-Control']='no-store'
        if revision!=space['revision']:fail('Dossier modifié : refaire la prévisualisation.',409)
        state=json.loads(space['state']);detail=[]
        summary,rows=plan(state,revision,raw,encoding,period_id,opening_code,detail)
        if preview_id!=summary['preview_id']:fail('Fichier ou paramètres modifiés : refaire la prévisualisation.',409)
        permissions(conn,wid,user,role,bool(summary['missing_accounts']))
        from .sage_distribution import plan as distribution_plan, materialize
        distribution,groups=distribution_plan(state,summary,rows,detail,with_diagnostic=True)
        if detailed and (not confirm_groups or not distribution['eligible']):fail('Reprise détaillée bloquée : confirmer les groupes et corriger les anomalies du journal.')
        if detailed and distribution['provisional_classes'] and not provisional:fail('Confirmer le classement des anciens comptes provisoires.')
        if auto_statements and not confirm_preclosing:fail('Confirmer une balance avant clôture pour générer les états.')
        recovery=distribution['recovery_batch_id'] if detailed else None
        # Freeze only server-computed counts. The file, labels and matching
        # codes of unresolved lines are not copied into a balance-only receipt.
        summary['review_at_import']=distribution['reconciliation']['counts']
        if recovery:
            old=c.record_map(state)[recovery][1];m=receipt(old);sid=m['snapshot_id']
            r=new_row(old['company'],old['year'],{**old['values'],'target_code':'accounting.journal_entry'})
            state['rows']['imports.batch'].append(r);bid=r['id']
            manifest={**m,'parent_batch_id':recovery,
                      'review_at_import':summary['review_at_import'],
                      'journal_without_matching_sha256':summary['journal_without_matching_sha256'],
                      'journal_content_sha256':summary['journal_content_sha256']}
        else:
            sid,bid=make_rows(state,summary,rows,provisional,detailed)
            r=c.record_map(state)[bid][1];manifest=receipt(r)
        entries=[]
        if detailed:
            entries=materialize(state,summary,distribution,groups,bid)
            manifest['journal_manifest']=entries
            r['values']['mapping']=c.dumps(manifest)
        statement={'status':'not_requested'};statement_batch=None
        if auto_statements:
            from .statement_builder import auto_materialize
            statement,statement_batch=auto_materialize(state,sid,revision)
        result=c.commit_workspace(conn,space,role,user,state,server_sage_batch_id=bid,server_statement_batch_id=statement_batch,
            ledger_operation=(frozenset(x['entry_id'] for x in entries),'sage_import') if entries else None)
        return {'snapshot_id':sid,'batch_id':bid,'revision':result['revision'],'accounts':summary['accounts'],'lines':summary['lines'],'sha256':summary['sha256'],
            'balance_created':not bool(recovery),'journal_entries':len(entries),'journal_lines':sum(len(x['line_ids']) for x in entries),'statements':statement}

@router.get('/workspaces/{wid}/sage-intake/receipts/{rid}')
def get_receipt(wid:str,rid:str,request:Request,response:Response,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        space,_=checked_workspace(conn,wid,request,user,for_import=False)
        response.headers['Cache-Control']='no-store'
        state=json.loads(space['state']);records=c.record_map(state);pair=records.get(rid)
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
        journal=[]
        for entry in cumulative_manifest(m):
            pair=records.get(entry['entry_id']);e=pair[1] if pair else None
            if not e or e.get('deleted'):changes.append({'record_id':entry['entry_id'],'reason':'journal_retired_or_absent'})
            journal.append({**entry,'status':e['status'] if e else 'absent','retired':bool(e and e.get('deleted'))})
        return {'receipt':m,'current_revision':space['revision'],'matches_original':not changes,'changes':changes,'journal':journal}
