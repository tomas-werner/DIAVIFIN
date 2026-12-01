"""RC29.1: read-only financial analysis of verified RC15 analytical receipts.
No annualisation, no assumed missing amounts, no posting or published statements.
"""
from decimal import Decimal, ROUND_HALF_UP
from fractions import Fraction
import csv, io, json
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from . import collaboration as c, statement_builder as sb, real_estate as re

router=APIRouter(prefix='/api/collab')
Q=Decimal('0.0001')
MARKER='diavifin.financial-analysis.rc324a.v2'

def fmt(v):
    if v is None:return None
    n=v.quantize(Q,rounding=ROUND_HALF_UP)
    return format(n if n else Decimal('0').quantize(Q),'f')

def round_exact(value):
    """Round a rational value to four decimals, half away from zero."""
    if value is None:return None
    x=Fraction(value);q,r=divmod(abs(x.numerator)*10000,x.denominator)
    if r*2>=x.denominator:q+=1
    return ('-' if x<0 and q else '')+str(q//10000)+'.'+str(q%10000).zfill(4)

def exact_value(row):
    n=Fraction(row['numerator']);d=row['denominator']
    return n if d is None else n/Fraction(d)*row['multiplier'] if Fraction(d)>0 else None

def calculation(num,den=None,multiplier=1):
    result={'numerator':format(num,'f'),'denominator':None if den is None else format(den,'f'),'multiplier':multiplier}
    result['value']=round_exact(exact_value(result))
    return result

def fail(s,status=422):raise HTTPException(status,s)

def read_source(state,rec,rid):
    pair=rec.get(rid);m=sb.receipt(pair[1]) if pair and pair[0]==sb.BATCH and not pair[1].get('deleted') else None
    if not m:fail('Reçu analytique RC15 introuvable.',404)
    try:
        protected=sb.verify_receipts(rec)
        if protected.get(rid)!=rid:raise ValueError()
    except (ValueError,TypeError,KeyError):fail('Intégrité du reçu analytique invalide.',409)
    p=m['proof']
    try:result=sb.plan(state,sb.Preview(revision=0,snapshot_id=p['balance_snapshot_id'],mapping_version=p['mapping_version'],confirm_complete=True,confirm_preclosing=True))
    except HTTPException:fail('Source analytique indisponible ou obsolète : recréer les états RC15.',409)
    if any(result['proof'].get(k)!=p.get(k) for k in ('reference_handoff_sha256','closing_handoff_sha256')):fail('Preuve de mapping ou préclôture modifiée : recréer les états RC15.',409)
    if not result['eligible'] or result['proof']['source_digest']!=p['source_digest'] or result['statements']!=m['statements'] or result['accounts']!=m['accounts']:fail('Source analytique obsolète ou incohérente : recréer les états RC15.',409)
    # Match the immutable statement rows as well as the recomputed receipt.
    frozen={r['values']['line_code']:r['values'] for code,r in rec.values() if code==sb.LINE and r['values'].get('snapshot_id')==m['statement_snapshot_id']}
    if len(frozen)!=len(result['statements']) or any(any(frozen.get(x['line_code'],{}).get(k)!=x[k] for k in ('line_code','statement_type','side','line_label','unit','amount')) for x in result['statements']):fail('Lignes figées incohérentes.',409)
    s,co,fy,period,start,end,ys,ye,currency,*_=sb.context(state,p['balance_snapshot_id'])
    meta={'receipt_id':rid,'statement_snapshot_id':m['statement_snapshot_id'],'balance_snapshot_id':s['id'],'company_id':co['id'],'company':co['values'].get('legal_name') or co['values'].get('name') or co['id'],'year_id':fy['id'],'period_start':str(start),'period_end':str(end),'fiscal_start':str(ys),'fiscal_end':str(ye),'full_year':start==ys and end==ye,'currency':currency,'mapping_version':p['mapping_version'],'source_digest':p['source_digest'],'source_approved':result['source_approved'],'state':'analytical_draft'}
    return meta,result['statements'],result['accounts']

# Primitive RC15 bucket -> line; additional statement totals are composed from these.
B={k:('DF_' if k in sb.DF_DIRECT else 'RC15_')+k for k in sb.BUCKETS}
DERIVED={
 'DF_SALES':('MERCH_SALES','PROD_SALES'), 'DF_TRADE_MARGIN':('MERCH_SALES','MERCH_COST'), 'DF_PRODUCTION':('PROD_SALES','PROD_STOCK','PROD_CAP'),
 'RC15_VA':('DF_TRADE_MARGIN','DF_PRODUCTION','CONSUMPTION'), 'RC15_EBE':('RC15_VA','OP_SUBSIDIES','OP_TAX','PERSONNEL'),
 'RC15_OP_RESULT':('RC15_EBE','OP_OTHER_IN','OP_OTHER_OUT','OP_REVERSALS','OP_DEPR'), 'RC15_FIN_RESULT':('FIN_IN','FIN_OUT'), 'RC15_NC_RESULT':('NC_IN','NC_OUT'),
 'RC15_NET_RESULT':('RC15_OP_RESULT','RC15_FIN_RESULT','RC15_NC_RESULT','TAX'), 'DF_EQUITY':('EQUITY_BASE','RC15_NET_RESULT'),
 'RC15_TOTAL_ASSETS':sb.ASSET, 'RC15_TOTAL_LIABS':(*sb.LIAB,'DF_EQUITY')}

def buckets(keys):
    out=set()
    for key in keys:
        if key in B:out.add(key)
        elif key in DERIVED:out.update(buckets(DERIVED[key]))
        elif key in B.values():out.add(next(k for k,v in B.items() if v==key))
        else:raise ValueError('Unknown dependency '+key)
    return sorted(out)

def metrics(statements):
    v={x['line_code']:Decimal(x['amount']) for x in statements};out=[]
    def get(k):return v[B.get(k,k)]
    def emit(key,label,group,unit,formula,keys,num,reason=None,den=None):
        out.append(dict(code=key,label=label,group=group,unit=unit,formula=formula,source_lines=[B.get(k,k) for k in keys],buckets=buckets(keys),reason=reason,**calculation(num,den,100 if unit=="pct" else 1)))
    def direct(key,label,group,source):emit(key,label,group,'currency',source,[source],get(source))
    def linear(key,label,group,formula,positive,negative=()):
        n=sum((get(k) for k in positive),Decimal(0))-sum((get(k) for k in negative),Decimal(0));emit(key,label,group,'currency',formula,[*positive,*negative],n);return n
    def ratio(key,label,group,unit,formula,n,d,keys):
        reason=None if d>0 else ('Dénominateur nul : non calculable.' if d==0 else 'Dénominateur négatif : non interprétable.')
        emit(key,label,group,unit,formula,keys,n,reason,den=d)
    for key,label,source in [('CA','Chiffre d’affaires HT','DF_SALES'),('MARGE','Marge commerciale','DF_TRADE_MARGIN'),('PROD','Production','DF_PRODUCTION'),('VA','Valeur ajoutée','RC15_VA'),('EBE','Excédent brut d’exploitation','RC15_EBE'),('REX','Résultat d’exploitation','RC15_OP_RESULT'),('RFIN','Résultat financier','RC15_FIN_RESULT'),('RNC','Résultat non courant','RC15_NC_RESULT'),('RN','Résultat net','RC15_NET_RESULT')]:direct(key,label,'Performance',source)
    for key,label,source in [('ACTIF','Total actif','RC15_TOTAL_ASSETS'),('CP','Capitaux propres','DF_EQUITY'),('DETTE','Dettes de financement','DEBT')]:direct(key,label,'Structure',source)
    frng=linear('FRNG','Fonds de roulement net global','Structure','Capitaux propres + dettes de financement + autres financements permanents − actif immobilisé net',('DF_EQUITY','DEBT','STABLE_OTHER'),('FIXED',))
    bfre=linear('BFRE','BFR exploitation','Structure','Stocks + clients + autres actifs exploitation − fournisseurs − autres passifs exploitation',('STOCK','CLIENT','OCA'),('SUPPLIER','OCL'))
    bfrhe=linear('BFRHE','BFR hors exploitation','Structure','Actifs circulants hors exploitation − passifs circulants hors exploitation',('NOCA',),('NOCL',))
    bfr=linear('BFR','Besoin en fonds de roulement','Structure','BFRE + BFRHE',('STOCK','CLIENT','OCA','NOCA'),('SUPPLIER','OCL','NOCL'))
    tn=linear('TN','Trésorerie nette','Structure','Trésorerie-actif − trésorerie-passif',('CASH_A',),('CASH_L',))
    netdebt=linear('DETTE_NETTE','Dette financière nette (indicative)','Structure','Dettes de financement + trésorerie-passif − trésorerie-actif',('DEBT','CASH_L'),('CASH_A',))
    if frng-bfr!=tn:fail('Contrôle FRNG − BFR = trésorerie nette non satisfait.',409)
    sales=get('DF_SALES');assets=get('RC15_TOTAL_ASSETS');cp=get('DF_EQUITY');curr=('STOCK','CLIENT','OCA','NOCA','CASH_A');short=('SUPPLIER','OCL','NOCL','CASH_L');ca=sum(get(k) for k in curr);cl=sum(get(k) for k in short)
    for key,label,source in [('TAUX_VA','Taux de valeur ajoutée','RC15_VA'),('MARGE_EBE','Marge EBE','RC15_EBE'),('MARGE_REX','Marge d’exploitation','RC15_OP_RESULT'),('MARGE_NETTE','Marge nette','RC15_NET_RESULT')]:ratio(key,label,'Rentabilité','pct',source+' / chiffre d’affaires × 100',get(source),sales,[source,'DF_SALES'])
    ratio('AUTONOMIE','Autonomie financière','Solvabilité','pct','Capitaux propres / total actif × 100',cp,assets,['DF_EQUITY','RC15_TOTAL_ASSETS'])
    ratio('ENDETTEMENT','Dette financière brute / capitaux propres','Solvabilité','x','(Dettes de financement + trésorerie-passif) / capitaux propres',get('DEBT')+get('CASH_L'),cp,['DEBT','CASH_L','DF_EQUITY'])
    ratio('GEARING','Dette nette / capitaux propres','Solvabilité','x','Dette financière nette / capitaux propres',netdebt,cp,['DEBT','CASH_L','CASH_A','DF_EQUITY'])
    ratio('LIQ_GENERALE','Liquidité générale (indicative)','Liquidité','x','(Actif circulant + trésorerie-actif) / (passif circulant + trésorerie-passif)',ca,cl,[*curr,*short])
    ratio('LIQ_REDUITE','Liquidité réduite (indicative)','Liquidité','x','(Actifs circulants + trésorerie-actif − stocks) / passifs circulants et trésorerie-passif',ca-get('STOCK'),cl,[*curr,*short])
    ratio('LIQ_IMMEDIATE','Liquidité immédiate (indicative)','Liquidité','x','Trésorerie-actif / passifs circulants et trésorerie-passif',get('CASH_A'),cl,['CASH_A',*short])
    ratio('ROA_FIN','Rentabilité nette sur actif de clôture','Rentabilité','pct','Résultat net / actif de clôture × 100 (non annualisé)',get('RC15_NET_RESULT'),assets,['RC15_NET_RESULT','RC15_TOTAL_ASSETS'])
    ratio('ROE_FIN','Rentabilité nette sur capitaux propres de clôture','Rentabilité','pct','Résultat net / capitaux propres de clôture × 100 (non annualisé)',get('RC15_NET_RESULT'),cp,['RC15_NET_RESULT','DF_EQUITY'])
    return out

def vertical(statements):
    vals={x['line_code']:Decimal(x['amount']) for x in statements};out=[]
    for x in statements:
        t=x['statement_type'];den='RC15_TOTAL_ASSETS' if t=='balance_sheet' else 'DF_SALES';d=vals[den];n=vals[x['line_code']]
        out.append(dict(code=x['line_code'],label=x['line_label'],group='Verticale bilan' if t=='balance_sheet' else 'Verticale CPC / ESG',unit='pct',formula=x['line_code']+' / '+den+' × 100',source_lines=[x['line_code'],den],buckets=buckets([x['line_code'],den]),**calculation(n,d,100),reason=None if d>0 else ('Dénominateur nul : non calculable.' if d==0 else 'Dénominateur négatif : non interprétable.')))
    return out

def coverage(statements,accounts):
    lines={x['line_code']:x for x in statements}
    if len(lines)!=len(statements) or set(lines)!=set(B.values())|set(DERIVED):fail('Lignes de synthèse manquantes ou dupliquées.',409)
    groups={k:[] for k in B};ids=set();codes=set();records=set()
    for a in accounts:
        if a['bucket'] not in groups or not a['account_id'] or not a['record_id'] or not a['account_code'] or a['account_id'] in ids or a['account_code'] in codes or a['record_id'] in records or a['amount'] is None or not a['rule_id']:fail('Traçabilité des comptes incomplète ou dupliquée.',409)
        ids.add(a['account_id']);codes.add(a['account_code']);records.add(a['record_id']);groups[a['bucket']].append(a)
    out={}
    for key,group in groups.items():
        line=lines[B[key]];amount=sum((Fraction(a['amount']) for a in group),Fraction(0));origin='mapped' if group else 'zero_confirmed'
        if amount!=Fraction(line['amount']) or line.get('origin')!=origin:fail('Rubrique non rapprochée des comptes : '+key,409)
        out[key]={'line_code':B[key],'amount':line['amount'],'account_count':len(group),'origin':origin}
    return out

def enrich(rows,statements,accounts):
    cov=coverage(statements,accounts);lines={x['line_code']:x for x in statements}
    for r in rows:
        dependencies=[cov[k] for k in r['buckets']]
        r['source_line_values']=[{'code':k,'amount':lines[k]['amount'],'origin':lines[k]['origin']} for k in dict.fromkeys(r['source_lines'])]
        r['mapped_account_count']=sum(x['account_count'] for x in dependencies)
        r['zero_confirmed_buckets']=[k for k in r['buckets'] if cov[k]['origin']=='zero_confirmed']
        r['calculation_status']=('zero_denominator' if Fraction(r['denominator'])==0 else 'negative_denominator') if r['value'] is None else 'calculated'
    return {'buckets':list({'bucket':k,**v} for k,v in cov.items()),'mapped_accounts':len(accounts),'mapped_buckets':sum(v['origin']=='mapped' for v in cov.values()),'zero_confirmed_buckets':sum(v['origin']=='zero_confirmed' for v in cov.values()),'calculated':sum(r['calculation_status']=='calculated' for r in rows),'not_calculable':sum(r['calculation_status']!='calculated' for r in rows),'independent_document_check':False,'note':'Rapprochement arithmétique des rubriques primitives avec les comptes mappés. Les zéros sans comptes sont confirmés par le déclarant RC15, non vérifiés indépendamment.'}

def compare(current,previous):
    a,_,aa=current;b,_,ba=previous
    reasons=[]
    if a['company_id']!=b['company_id'] or a['currency']!=b['currency']:reasons.append('Société ou devise différente.')
    if b['period_end']>=a['period_start']:reasons.append('Période précédente non antérieure et distincte.')
    if a['full_year']!=b['full_year'] or a['period_start'][5:]!=b['period_start'][5:] or a['period_end'][5:]!=b['period_end'][5:]:reasons.append('Périodes non comparables (annuel/intermédiaire ou dates différentes).')
    x={r['account_code']:r['bucket'] for r in aa};y={r['account_code']:r['bucket'] for r in ba};changes=sorted(k for k in x.keys()&y.keys() if x[k]!=y[k]);added=sorted(x.keys()-y.keys());removed=sorted(y.keys()-x.keys())
    if changes:reasons.append('Affectations de comptes modifiées : retraitement comparatif requis.')
    return dict(eligible=not reasons,reasons=reasons,mapping_changed=changes,accounts_added=added,accounts_removed=removed,note='Même société et devise, dates homologues et classification commune. Les changements de périmètre et de méthode restent à vérifier par l’analyste.')

def report(state,receipt_id,previous_id=None):
    rec=c.record_map(state);current=read_source(state,rec,receipt_id);prior=read_source(state,rec,previous_id) if previous_id else None
    comp=compare(current,prior) if prior else None
    rows=metrics(current[1])+vertical(current[1]);quality=enrich(rows,current[1],current[2]);old={};previous_quality=None
    if prior and comp['eligible']:
        previous_rows=metrics(prior[1])+vertical(prior[1]);previous_quality=enrich(previous_rows,prior[1],prior[2]);old={r['code']:r for r in previous_rows}
    changed_current={a['bucket'] for a in current[2] if comp and a['account_code'] in comp['accounts_added']}
    changed_previous={a['bucket'] for a in prior[2] if a['account_code'] in comp['accounts_removed']} if prior else set()
    for r in rows:
        p=old.get(r['code']);r.update(previous=None,delta=None,growth_pct=None,delta_unit=None,diagnostic=None,previous_numerator=None,previous_denominator=None,previous_calculation_status=None,previous_zero_confirmed_buckets=[],comparison_scope_changed=bool(prior and (set(r['buckets']) & (changed_current|changed_previous))))
        if p:
            r['previous']=p['value'];r['previous_numerator']=p['numerator'];r['previous_denominator']=p['denominator'];r['previous_calculation_status']=p['calculation_status'];r['previous_zero_confirmed_buckets']=p['zero_confirmed_buckets'];a=exact_value(r);b=exact_value(p)
            if a is not None and b is not None:
                r['delta']=round_exact(a-b);r['delta_unit']='pp' if r['unit']=='pct' else r['unit']
                if r['unit']=='currency' and b>0:r['growth_pct']=round_exact((a-b)/b*100)
    # Simple arithmetic signals, never a credit score or an insolvency decision.
    for r in rows:
        if r['code'] in ('CP','EBE','REX','RN','FRNG','TN') and r['value'] is not None:
            if Decimal(r['value'])<0:r['diagnostic']='Valeur négative : analyser les causes et le contexte sectoriel.'
        if r['code']=='LIQ_GENERALE' and r['value'] is not None and exact_value(r)<1:r['diagnostic']='Actifs circulants inférieurs aux passifs circulants selon ce classement.'
        if r['code']=='BFR' and r['value'] is not None and Decimal(r['value'])>0:r['diagnostic']='Besoin de financement du cycle ; analyser délais et saisonnalité.'
    return {'engine':MARKER,'source':current[0],'previous_source':prior[0] if prior else None,'comparison':comp,'quality':quality,'previous_quality':previous_quality,'rows':rows,'accounts':current[2],'previous_accounts':prior[2] if prior and comp['eligible'] else [],'unavailable':[{'code':'CAF','reason':'Ventilation des charges et produits non décaissés/encaissés, cessions et reprises nécessaire.'},{'code':'DSCR','reason':'Service de la dette et flux disponibles documentés nécessaires.'},{'code':'ROIC','reason':'Capital investi moyen et résultat opérationnel après impôt documentés nécessaires.'},{'code':'DELAIS','reason':'Flux HT/TTC homogènes, achats et encours moyens nécessaires.'}],'note':'Analyse de brouillons RC15 reconstitués, non publiés. Pas de certification, pas d’annualisation. Les rubriques verticales et agrégats se recouvrent : ne pas les additionner. Les comptes absents ne sont pas assimilés à zéro en comparaison. Les variations sont calculées avant arrondi ; les changements de périmètre signalés requièrent une revue. Les zéros confirmés RC15 ne constituent pas une preuve indépendante.'}

def snapshot(conn,wid,user,receipt_id,previous_id):
    sp,_=c.indexed_read(conn,wid,user);d=report(json.loads(sp['state']),receipt_id,previous_id)
    if d['source']['company_id']!=sp['company_id'] or (d['previous_source'] and d['previous_source']['company_id']!=sp['company_id']):fail('Source hors société du dossier.',404)
    d.update(revision=sp['revision'],label=sp['label']);d['digest']=sb.digest(d);return d

@router.get('/workspaces/{wid}/financial-analysis')
def options(wid:str,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        sp,_=c.indexed_read(conn,wid,user);state=json.loads(sp['state']);res=[]
        for r in sb.active(state,sb.BATCH):
            if r.get('company')==sp['company_id'] and (m:=sb.receipt(r)):
                p=m['proof'];res.append({'receipt_id':r['id'],'snapshot_id':m['statement_snapshot_id'],'balance_snapshot_id':p['balance_snapshot_id'],'mapping_version':p['mapping_version'],'year_id':r.get('year'),'period_id':p['period_id']})
        return {'revision':sp['revision'],'label':sp['label'],'receipts':res}

@router.get('/workspaces/{wid}/financial-analysis/report')
def get_report(wid:str,receipt_id:str=Query(min_length=1,max_length=128),previous_id:str|None=Query(default=None,max_length=128),user=Depends(c.require_user)):
    with c.engine().begin() as conn:return snapshot(conn,wid,user,receipt_id,previous_id)

@router.get('/workspaces/{wid}/financial-analysis/export')
def export_report(wid:str,receipt_id:str=Query(min_length=1,max_length=128),previous_id:str|None=Query(default=None,max_length=128),digest:str=Query(pattern='^[a-f0-9]{64}$'),view:str=Query(default='metrics',pattern='^(metrics|accounts)$'),user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        d=snapshot(conn,wid,user,receipt_id,previous_id)
        if d['digest']!=digest:fail('Révision ou sources modifiées : recalculer avant export.',409)
        buf=io.StringIO(newline='');w=csv.writer(buf,delimiter=';');s=d['source'];p=d['previous_source'] or {};common=[d['revision'],digest,receipt_id,s['source_digest'],s['period_start'],s['period_end'],s['currency'],previous_id or '',p.get('source_digest'),p.get('period_start'),p.get('period_end'),s['source_approved'],p.get('source_approved')];w.writerow(['revision','digest','receipt_id','source_sha256','period_start','period_end','currency','previous_receipt_id','previous_source_sha256','previous_start','previous_end','source_approved','previous_source_approved']+(['code','label','group','unit','formula','value','previous','delta','delta_unit','growth_pct','reason','diagnostic','source_lines','buckets','comparison_eligible','numerator','denominator','multiplier','calculation_status','mapped_account_count','zero_confirmed_buckets','previous_numerator','previous_denominator','previous_calculation_status','previous_zero_confirmed_buckets','comparison_scope_changed','source_line_values'] if view=='metrics' else ['period_role','record_id','account_id','account_code','account_name','bucket','amount','rule_id']))
        if view=='metrics':
            for r in d['rows']:w.writerow([re.safe_csv(x) for x in common]+[re.safe_csv(r[k]) for k in ('code','label','group','unit','formula')]+[r[k] for k in ('value','previous','delta','delta_unit','growth_pct')]+[re.safe_csv(r['reason']),re.safe_csv(r['diagnostic']),';'.join(r['source_lines']),';'.join(r['buckets']),None if d['comparison'] is None else d['comparison']['eligible'],r['numerator'],r['denominator'],r['multiplier'],r['calculation_status'],r['mapped_account_count'],';'.join(r['zero_confirmed_buckets']),r['previous_numerator'],r['previous_denominator'],r['previous_calculation_status'],';'.join(r['previous_zero_confirmed_buckets']),r['comparison_scope_changed'],json.dumps(r['source_line_values'],ensure_ascii=False)])
        else:
            for role,rows in [('current',d['accounts']),('previous',d['previous_accounts'])]:
                for r in rows:w.writerow([re.safe_csv(x) for x in common]+[role]+[re.safe_csv(r[k]) for k in ('record_id','account_id','account_code','account_name','bucket')]+[r['amount'],re.safe_csv(r['rule_id'])])
        return Response('\ufeff'+buf.getvalue(),media_type='text/csv; charset=utf-8',headers={'Content-Disposition':f'attachment; filename="DIAVIFIN_finance_{view}.csv"','Cache-Control':'no-store'})
