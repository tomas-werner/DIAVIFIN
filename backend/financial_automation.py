"""RC17: read-only contractual cash calendar and dependency register.
No implied receipts, bank balance, cash posting or overwrite of FP&A scenarios.
"""
from collections import defaultdict, Counter
from datetime import date, timedelta
from decimal import Decimal
from hashlib import sha256
import json
from fastapi import APIRouter, Depends, Query, HTTPException
from . import collaboration as c, business_cycle as bc, statement_builder as sb, financial_server as fs
from .reporting_controls import capture, REPORT

router=APIRouter(prefix='/api/collab',tags=['financial-automation'])
WEEKS=13
MAX_SOURCES=20000
ZERO=Decimal(0)
VERSION='diavifin.contractual-calendar.v1'

def fail(msg,status=422):raise HTTPException(status,msg)

def source_hash(records,cutoff):
    pairs=sorted((rid,code,r) for rid,(code,r) in records.items() if not r.get('deleted') and code in bc.CODES|{'core.company'})
    if len(pairs)>MAX_SOURCES:fail('Plus de 20 000 sources : projection pilote indisponible.',413)
    return sha256(fs.canonical({'engine':VERSION,'as_of':str(cutoff),'weeks':WEEKS,'sources':pairs})).hexdigest()

def calendar(records,cutoff):
    if not isinstance(cutoff,date) or cutoff>date.max-timedelta(days=91):fail('Horizon de projection hors calendrier.')
    fingerprint=source_hash(records,cutoff)
    data,_,_=bc.analyze(records,cutoff)
    end=cutoff+timedelta(days=WEEKS*7)
    dates=[{'week':i+1,'start':str(cutoff+timedelta(days=i*7+1)),'end':str(cutoff+timedelta(days=(i+1)*7))} for i in range(WEEKS)]
    def new_group():return {'included':0,'excluded':0,'open':ZERO,'overdue':ZERO,'today':ZERO,'undated':ZERO,'beyond':ZERO,'within':ZERO,'draft_reserved':ZERO,'unallocated_payments':ZERO,'unallocated_credits':ZERO,'pending_payments':0,'excluded_credits':0,'excluded_payments':0,'included_credits':0,'included_payments':0,'future_approved':ZERO,'weeks':[ZERO]*WEEKS}
    groups=defaultdict(new_group);detail=[];issues=list(data['issues']);invoice_map={}
    def key(x):return (x['currency'] or 'unknown',x['direction'] if x['direction'] in ('sale','purchase') else 'unknown')
    def amount(x):return Decimal(x) if x is not None else None
    for inv in data['invoices']:
        k=key(inv);g=groups[k];invoice_map[inv['id']]=inv
        if inv['kind']=='credit_note':
            if inv['eligible']:g['unallocated_credits']+=amount(inv['open']);g['included_credits']+=1
            else:g['excluded_credits']+=1
            continue
        if inv['kind']!='invoice' or not inv['eligible']:
            g['excluded']+=1;continue
        left=amount(inv['open'])
        if inv['dues']:
            items=[(u['id'],bc.iso(u['date']),amount(u['open'])) for u in inv['dues']]
        else:
            source=records[inv['id']][1]
            items=[(None,bc.iso(source['values'].get('due_date')),left)]
        # Do not silently drop a missing/negative residual or invent its date.
        if left is None or any(v is None or v<ZERO for _,_,v in items) or sum((v for _,_,v in items),ZERO)!=left:
            g['excluded']+=1;issues.append({'code':'CALENDAR_RESIDUAL','record_id':inv['id'],'message':'Les échéances ouvertes ne concordent pas avec l’encours.'});continue
        g['included']+=1;g['open']+=left;g['draft_reserved']+=amount(inv['reserved']) or ZERO
        for due_id,dt,value in items:
            if not value:continue
            week=None
            if dt is None:bucket='undated'
            elif dt<cutoff:bucket='overdue'
            elif dt==cutoff:bucket='today'
            elif dt>end:bucket='beyond'
            else:
                bucket='within';week=((dt-cutoff).days-1)//7+1
                g['weeks'][week-1]+=value
            g[bucket]+=value
            detail.append({'invoice_id':inv['id'],'due_id':due_id,'number':inv['number'],'party':inv['party'],'direction':k[1],'currency':k[0],'date':str(dt) if dt else None,'amount':bc.fmt(value),'bucket':bucket,'week':week})
    for p in data['payments']:
        k=(p['currency'] or 'unknown',{'incoming':'sale','outgoing':'purchase'}.get(p['direction'],'unknown'));g=groups[k]
        if p['eligible']:g['unallocated_payments']+=amount(p['unallocated']);g['included_payments']+=1
        else:
            g['excluded_payments']+=1
            if p['state']=='pending':g['pending_payments']+=1
    for a in data['allocations']:
        # Approved future allocations do not reduce exposure at cutoff. They are
        # warnings, not extra planned cash (a prior receipt may already exist).
        inv=invoice_map.get(a['invoice_id'])
        if inv and a['valid'] and a['status']=='approved' and bc.iso(a['date']) and bc.iso(a['date'])>cutoff:
            groups[key(inv)]['future_approved']+=amount(a['amount'])
    if len(groups)>60:fail('Plus de 60 groupes devise/sens : projection pilote indisponible.',413)
    summaries=[]
    exposure_fields={'open','overdue','today','undated','beyond','within','draft_reserved'}
    for (cur,dr),g in sorted(groups.items()):
        assert g['open']==g['overdue']+g['today']+g['undated']+g['beyond']+g['within'] and g['within']==sum(g['weeks'],ZERO)
        summary={'currency':cur,'direction':dr,**{k:(bc.fmt(v) if k not in exposure_fields or g['included'] else None) if isinstance(v,Decimal) else v for k,v in g.items() if k!='weeks'},'weeks':[bc.fmt(v) if g['included'] else None for v in g['weeks']]}
        if g['excluded_credits'] and not g['included_credits']:summary['unallocated_credits']=None
        if g['excluded_payments'] and not g['included_payments']:summary['unallocated_payments']=None
        summaries.append(summary)
    detail.sort(key=lambda x:(x['currency'],x['direction'],x['date'] or '9999-12-31',x['invoice_id'],x['due_id'] or ''))
    issues.sort(key=lambda x:(x['code'],x['record_id']))
    return {'as_of':str(cutoff),'start':dates[0]['start'],'end':str(end),'weeks':dates,'summary':summaries,'detail':detail,'issues':issues,'issue_counts':dict(sorted(Counter(i['code'] for i in issues).items())),'source_digest':fingerprint,'source_count':sum(1 for code,r in records.values() if not r.get('deleted') and code in bc.CODES|{'core.company'}),'engine':VERSION,'note':'Échéancier contractuel des pièces actuellement enregistrées à la coupure, non prévision de trésorerie exhaustive. Les retards, montants sans date, avoirs et règlements non affectés sont séparés. Aucune conversion, compensation, estimation de délai ni intégration aux scénarios FP&A.'}

@router.get('/workspaces/{wid}/financial-automation/calendar')
def calendar_route(wid:str,as_of:str=Query(min_length=10,max_length=10),previous_digest:str|None=Query(default=None,pattern=r'^[0-9a-f]{64}$'),offset:int=Query(default=0,ge=0,le=MAX_SOURCES),limit:int=Query(default=50,ge=1,le=100),user=Depends(c.require_user)):
    dt=bc.iso(as_of)
    if not dt:fail('Date de coupure invalide.')
    with c.engine().begin() as conn:
        space,_=c.indexed_read(conn,wid,user);records=c.record_map(json.loads(space['state']));data=calendar(records,dt)
        data['detail_total']=len(data['detail']);data['detail']=data['detail'][offset:offset+limit];data['issues_total']=len(data['issues']);data['issues']=data['issues'][:50];data.update(offset=offset,limit=limit,label=space['label'],revision=space['revision'],source_changed=None if previous_digest is None else previous_digest!=data['source_digest']);return data

@router.get('/workspaces/{wid}/financial-automation/dependencies')
def dependencies_route(wid:str,offset:int=Query(default=0,ge=0,le=150000),limit:int=Query(default=10,ge=1,le=20),user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        space,_=c.indexed_read(conn,wid,user);state=json.loads(space['state']);records=c.record_map(state)
        refs=[]
        for rid,(code,r) in records.items():
            if r.get('deleted'):continue
            if code==sb.BATCH and sb.receipt(r):refs.append((rid,'statement',r))
            elif code==REPORT and capture(r):refs.append((rid,'report',r))
        refs.sort(key=lambda x:(x[1],x[0]));rows=[]
        try:protected=sb.verify_receipts(records);statement_integrity=True
        except ValueError:protected={};statement_integrity=False
        for rid,kind,r in refs[offset:offset+limit]:
            if kind=='statement':
                m=sb.receipt(r);proof=m.get('proof',{});status='invalid';msg='Reçu de génération incohérent.'
                if statement_integrity and protected.get(rid)==rid:
                    fresh=sb.source_current(state,m);status='current' if fresh else 'stale';msg='Balance et mapping identiques à la génération.' if fresh else 'Balance ou mapping modifié : générer une nouvelle version.'
                continuity=None
                if status=='current' and proof.get('previous_snapshot_id'):
                    try:continuity=sb.digest(sb.continuity(state,sb.context(state,proof['balance_snapshot_id']),proof['previous_snapshot_id']))==proof['continuity_digest']
                    except (HTTPException,KeyError,TypeError,ValueError):continuity=False
                    if not continuity:msg+=' Le contrôle de continuité a changé.'
                rows.append({'id':rid,'type':kind,'label':'États analytiques générés','snapshot_id':m.get('statement_snapshot_id'),'state':status,'continuity_current':continuity,'source_revision':proof.get('source_revision') if isinstance(proof,dict) else None,'workflow':r['status'],'message':msg})
            else:
                verified=fs.receipt(conn,wid,r);m=fs.marker(r);dep=fs.report_dependency(records,r,verified)
                status='invalid' if m is not None and not verified else dep['state']
                rows.append({'id':rid,'type':kind,'label':bc.sid(r['values'].get('title')) or bc.sid(r['values'].get('report_code')) or 'Rapport financier','state':status,'source_revision':dep.get('source_revision'),'workflow':r['status'],'message':'Preuve serveur incohérente ou absente.' if status=='invalid' else dep['message']})
        return {'revision':space['revision'],'label':space['label'],'total':len(refs),'offset':offset,'limit':limit,'rows':rows,'note':'Contrôles à la demande sur les objets de la page, sans modification de statut ni recalcul automatique des captures. Les rapports historiques sans preuve restent non vérifiés.'}
