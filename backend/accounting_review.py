"""RC7 read-only reconciliation of a saved balance version and structured journal.
No inferred zeroes, no regulatory mapping, no posting or mutation of ledger data.
"""
from collections import defaultdict, Counter
from decimal import Decimal, InvalidOperation
from datetime import date
import json
from fastapi import APIRouter, Depends, HTTPException, Query
from . import collaboration as c

router=APIRouter(prefix='/api/collab')
KEYS=('opening_debit','opening_credit','movement_debit','movement_credit','closing_debit','closing_credit')
ZERO=Decimal(0)
LIMIT=Decimal('900719925474.0991')

def money(v):
    if not isinstance(v,(str,int,float)) or isinstance(v,bool) or len(str(v))>40:return None
    try:
        n=Decimal(str(v))
        if not n.is_finite() or n<0 or n>LIMIT or n.as_tuple().exponent < -4:return None
        return n
    except (InvalidOperation,ValueError):return None

def iso(v):
    try:return date.fromisoformat(v) if isinstance(v,str) and len(v)==10 else None
    except ValueError:return None

def dec(v):return None if v is None else format(v,'f')

def analyze(state,snapshot_id):
    records=c.record_map(state)
    def get(rid,code):
        x=records.get(rid) if isinstance(rid,str) else None
        return x[1] if x and x[0]==code and not x[1].get('deleted') else None
    def rows(code):return [r for k,r in records.values() if k==code and not r.get('deleted')]
    snap=get(snapshot_id,'accounting.balance_snapshot')
    if not snap:raise HTTPException(404,'Version de balance indisponible.')
    company,year=snap.get('company'),snap.get('year')
    period=get(snap['values'].get('period_id'),'core.period');fy=get(year,'core.fiscal_year')
    if not period or not fy or period.get('company')!=company or period.get('year')!=year or fy.get('company')!=company or period['values'].get('fiscal_year_id')!=year:
        raise HTTPException(422,'Version de balance hors contexte comptable.')
    start,end=iso(period['values'].get('start_date')),iso(period['values'].get('end_date'))
    if not start or not end or start>end:raise HTTPException(422,'Periode comptable invalide.')
    co=get(company,'core.company');currency=co['values'].get('currency_code') if co else None
    # Do not assume a currency when none has been specified.
    currency=currency if isinstance(currency,str) and currency else None
    issues=[]
    def issue(code,record,detail):issues.append({'code':code,'record_id':record,'detail':detail})
    def account(rid):
        a=get(rid,'accounting.account')
        return a if a and a.get('company')==company else None
    def account_label(rid):
        a=account(rid)
        return (str(a['values'].get('code',''))+' · '+str(a['values'].get('name',''))) if a else 'Compte indisponible'
    b_rows=[r for r in rows('accounting.balance_line') if r['values'].get('snapshot_id')==snapshot_id]
    b_groups=defaultdict(list);b_output=[];b_valid=True;totals=[ZERO]*6
    for r in b_rows:
        v=r['values'];rid=r['id'];aid=v.get('account_id');a=account(aid)
        nums=[money(v.get(k)) for k in KEYS];valid=all(n is not None for n in nums)
        scoped=r.get('company')==company and r.get('year')==year and a is not None
        if not scoped:issue('BALANCE_REFERENCE',rid,'Compte, societe ou exercice incompatible.')
        if not valid:issue('BALANCE_AMOUNT',rid,'Un ou plusieurs montants sont absents ou invalides.')
        if not valid or not scoped:b_valid=False
        gap=None
        if valid and scoped:
            gap=nums[0]-nums[1]+nums[2]-nums[3]-nums[4]+nums[5]
            if gap:issue('BALANCE_CLOSING',rid,'Solde de cloture different du solde recalcule.')
            if (nums[0]>0 and nums[1]>0) or (nums[4]>0 and nums[5]>0):issue('BALANCE_BOTH_SIDES',rid,'Deux sens de solde renseignes : verifier la granularite.')
            totals=[x+y for x,y in zip(totals,nums)]
        if isinstance(aid,str):b_groups[aid].append((rid,nums,scoped and valid))
        b_output.append({'record_id':rid,'account_id':aid if isinstance(aid,str) else None,'account':account_label(aid),'amounts':dict(zip(KEYS,map(dec,nums))),'closing_gap':dec(gap),'status':r['status']})
    for aid,items in b_groups.items():
        if len(items)>1:issue('BALANCE_DUPLICATE',aid,'Compte present plusieurs fois dans cette version.');b_valid=False
    b_complete=bool(b_rows) and b_valid
    gaps=[totals[i]-totals[i+1] if b_complete else None for i in (0,2,4)]
    for name,gap in zip(('OPENING','MOVEMENTS','CLOSING'),gaps):
        if gap:issue('BALANCE_'+name+'_TOTAL',snapshot_id,'Total debits et credits non concordant.')
    all_entries={r['id']:r for r in rows('accounting.journal_entry')}
    entries={rid:r for rid,r in all_entries.items() if r['values'].get('period_id')==period['id']}
    by_entry=defaultdict(list);orphan_count=0
    for r in rows('accounting.journal_line'):
        eid=r['values'].get('entry_id')
        if isinstance(eid,str) and eid in entries:by_entry[eid].append(r)
        elif r.get('company')==company and r.get('year')==year and (not isinstance(eid,str) or eid not in all_entries):
            orphan_count+=1;issue('JOURNAL_ORPHAN',r['id'],'Ligne sans ecriture active dans cet exercice; periode inconnue.')
    journal=[];j_groups=defaultdict(lambda:[ZERO,ZERO]);posted=0;excluded=0;opening_entries=0;j_complete=not orphan_count
    for eid,e in entries.items():
        v=e['values'];state_flag=v.get('posting_state');posted_flag=state_flag=='posted';posted+=int(posted_flag);excluded+=int(not posted_flag)
        d=iso(v.get('accounting_date'));j=get(v.get('journal_id'),'accounting.journal');valid=bool(d and start<=d<=end and e.get('company')==company and e.get('year')==year and j and j.get('company')==company)
        if not valid:issue('JOURNAL_CONTEXT',eid,'Date, journal ou contexte incompatible.')
        ls=by_entry[eid];valid=valid and bool(ls)
        if not ls:issue('JOURNAL_EMPTY',eid,'Ecriture sans ligne active.')
        seen=set();dt=ct=ZERO;local=[]
        for r in ls:
            rv=r['values'];aid=rv.get('account_id');num=rv.get('line_number');de,cr=money(rv.get('debit')),money(rv.get('credit'))
            try:line_no=int(str(num));num_valid=line_no>0 and str(line_no)==str(num)
            except (ValueError,TypeError):num_valid=False;line_no=None
            ok=bool(num_valid and line_no not in seen and account(aid) and r.get('company')==company and r.get('year')==year and de is not None and cr is not None and not (de>0 and cr>0))
            if not ok:issue('JOURNAL_LINE',r['id'],'Ligne invalide: numero, compte, contexte ou montants.');valid=False
            else:dt+=de;ct+=cr;local.append((aid,de,cr))
            if num_valid:seen.add(line_no)
        gap=dt-ct if valid else None
        if gap:issue('JOURNAL_UNBALANCED',eid,'Ecriture non equilibree.')
        opening_flag=bool(e.get('ledger_version')==1 and j and (j['values'].get('journal_type')=='opening' or j['values'].get('code')=='AN'))
        if posted_flag:
            if not valid or gap!=ZERO:j_complete=False
            elif opening_flag:opening_entries+=1
            else:
                for aid,de,cr in local:j_groups[aid][0]+=de;j_groups[aid][1]+=cr
        journal.append({'record_id':eid,'number':v.get('entry_number'),'date':v.get('accounting_date'),'posting_state':state_flag,'opening':opening_flag,'status':e['status'],'line_count':len(ls),'debit':dec(dt if valid else None),'credit':dec(ct if valid else None),'gap':dec(gap)})
    j_complete=j_complete and posted-opening_entries>0
    # Compare only recorded posted journal movements for the exact same period.
    # Never assume a missing account in either source is zero or the journal exhaustive.
    compare=[]
    for aid in sorted(set(b_groups)|set(j_groups)):
        bl=b_groups.get(aid,[]);bv=bl[0][1][2:4] if len(bl)==1 and bl[0][2] else None;jv=j_groups.get(aid) if j_complete else None
        gap=[x-y for x,y in zip(bv,jv)] if bv is not None and jv is not None and currency else None
        result='non_comparable' if gap is None else ('ecart' if any(gap) else 'concordant')
        if result=='ecart':issue('CROSS_MOVEMENTS',aid,'Mouvements balance differents des ecritures comptabilisees disponibles.')
        compare.append({'account_id':aid,'account':account_label(aid),'balance_line_ids':[x[0] for x in bl],'balance_debit':dec(bv[0]) if bv else None,'balance_credit':dec(bv[1]) if bv else None,'journal_debit':dec(jv[0]) if jv else None,'journal_credit':dec(jv[1]) if jv else None,'debit_gap':dec(gap[0]) if gap else None,'credit_gap':dec(gap[1]) if gap else None,'result':result})
    return {'snapshot_id':snapshot_id,'snapshot_label':snap['values'].get('label'),'snapshot_status':snap['status'],'period_id':period['id'],'period_start':str(start),'period_end':str(end),'currency':currency,'balance_complete':b_complete,'journal_comparable':j_complete,'balance_totals':{k:dec(v) if b_complete else None for k,v in zip(KEYS,totals)},'balance_gaps':dict(zip(('opening','movements','closing'),map(dec,gaps))),'posted_entries':posted,'controlled_opening_entries_excluded_from_movements':opening_entries,'excluded_entries':excluded,'orphan_lines':orphan_count,'balance':b_output,'journal':journal,'comparison':compare,'issues':issues,'note':'Controle indicatif des donnees structurees sauvegardees, pas un rapprochement avec Sage ni une certification comptable. Les lignes absentes ne sont pas supposees nulles; les ecritures non comptabilisees sont exclues de la comparaison.'}

@router.get('/workspaces/{wid}/accounting-review')
def review(wid:str,snapshot_id:str|None=Query(default=None,max_length=128),user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        space,_=c.lock_workspace(conn,wid,user)
        state=json.loads(space['state'])
        if snapshot_id is None:
            return {'label':space['label'],'snapshots':[{'id':r['id'],'label':r['values'].get('label'),'status':r['status'],'year':r.get('year')} for r in state['rows'].get('accounting.balance_snapshot',[]) if not r.get('deleted')]}
        result=analyze(state,snapshot_id);result['workspace_revision']=space['revision'];return result
