"""RC29.2: deterministic, read-only FP&A on native scenario records and RC15.
No inferred assumptions, no accounting entries, no approval or external exchange.
"""
from collections import defaultdict
from decimal import Decimal, ROUND_HALF_UP
import csv, io, json, re
from fastapi import APIRouter, Depends
from fastapi.responses import Response
from pydantic import Field, StrictInt
from . import collaboration as c, planning_controls as pc, financial_analysis as fa, statement_builder as sb, real_estate as re_export

router=APIRouter(prefix='/api/collab', tags=['fpa-review'])
ENGINE='diavifin.fpa-review.rc292.v1'
Z=Decimal(0); Q=Decimal('0.0001'); LIMIT=2000

class Shock(sb.StrictBody):
    sales_pct:str=Field(max_length=20)
    cost_pct:str=Field(max_length=20)
class Request(sb.StrictBody):
    revision:StrictInt=Field(ge=0,le=2147483646)
    scenario_id:str=Field(min_length=1,max_length=128)
    period_ids:list[str]=Field(min_length=1,max_length=12)
    favorable:Shock|None=None
    adverse:Shock|None=None
    actual_receipt_id:str|None=Field(default=None,max_length=128)
    plan_type:str=Field(default='budget',pattern='^(budget|forecast)$')
class Export(Request):
    digest:str=Field(pattern='^[a-f0-9]{64}$')
    view:str=Field(pattern='^(forecast|variance)$')

def fmt(x):return None if x is None else format((x if x else Z).quantize(Q,rounding=ROUND_HALF_UP),'f')
def quant(x):return x.quantize(Q,rounding=ROUND_HALF_UP)
def fail(msg,status=422):sb.fail(msg,status)
def ref(rec,rid,code,company=None):
    pair=rec.get(rid)
    if not pair or pair[0]!=code or pair[1].get('deleted') or company is not None and pair[1].get('company')!=company:fail('Référence absente ou hors société.',404)
    return pair[1]
def live(rec,code):return [r for t,r in rec.values() if t==code and not r.get('deleted')]

def context(state,company,body):
    rec=c.record_map(state);co=ref(rec,company,'core.company');s=ref(rec,body.scenario_id,'planning.scenario',company);sv=s['values'];currency=co['values'].get('currency_code')
    if not isinstance(currency,str) or not re.fullmatch('[A-Z]{3}',currency):fail('Devise de base requise.')
    if len(set(body.period_ids))!=len(body.period_ids) or any(not x or len(x)>128 for x in body.period_ids):fail('Sélection de périodes invalide ou en double.')
    start,end=pc.when(sv.get('start_date')),pc.when(sv.get('end_date'));pc.revision(sv.get('revision'))
    if start>end or sv.get('scenario_type') not in ('base','optimistic','pessimistic','stress','custom'):fail('Horizon ou type de scénario invalide.')
    ps=[]
    for rid in body.period_ids:
        p=ref(rec,rid,'core.period',company);v=p['values'];y=ref(rec,p.get('year'),'core.fiscal_year',company);a,b=pc.when(v.get('start_date')),pc.when(v.get('end_date'))
        if v.get('fiscal_year_id')!=y['id'] or not pc.when(y['values'].get('start_date'))<=a<=b<=pc.when(y['values'].get('end_date')):fail('Période ou exercice incompatible.')
        ps.append((a,b,p))
    ps.sort(key=lambda t:(t[0],t[1],t[2]['id']))
    if ps[0][0]!=start or ps[-1][1]!=end or any(a[1].toordinal()+1!=b[0].toordinal() for a,b in zip(ps,ps[1:])):fail('Les périodes doivent couvrir exactement le scénario, sans trou ni chevauchement.')
    source=defaultdict(list)
    for r in live(rec,'planning.assumption'):
        v=r['values'];code=str(v.get('code',''))
        if v.get('scenario_id')!=s['id'] or not code.startswith(pc.PREFIX):continue
        key=code[len(pc.PREFIX):];pid=v.get('period_id') or ''
        if pid and pid not in body.period_ids:continue # alternative period grain, not aggregated
        if r.get('company')!=company or key not in (pc.DRIVERS if pid else pc.OPEN):fail('Hypothèse hors périmètre ou code invalide.')
        source[(pid,key)].append(r)
    def inputs(pid,defs,year):
        vals={};proof=[];missing=[]
        for k,kind in defs.items():
            rows=source[(pid,k)]
            if len(rows)!=1:missing.append(k+(' (doublon)' if rows else ' (absent)'));continue
            r=rows[0];v=r['values'];unit='fraction' if kind=='rate' else currency
            if r.get('year')!=year or v.get('unit')!=unit or not str(v.get('justification') or '').strip():fail('Hypothèse incompatible ou non justifiée : '+k)
            vals[k]=pc.amount(v.get('numeric_value'),kind);proof.append({'id':r['id'],'period_id':pid or None,'code':k,'value':fmt(vals[k]),'unit':unit,'status':r['status'],'justification':v['justification']})
        if missing:fail('Hypothèses manquantes ou multiples pour '+(pid or 'ouverture')+' : '+', '.join(missing))
        return vals,proof
    sy=ref(rec,s.get('year'),'core.fiscal_year',company)
    if sy['id']!=ps[0][2]['year']:fail('Exercice d’origine du scénario incompatible avec sa première période.')
    opening,proof=inputs('',pc.OPEN,sy['id']);periods=[]
    for a,b,p in ps:
        v,pr=inputs(p['id'],pc.DRIVERS,p['year']);proof+=pr;periods.append((a,b,p,v))
    return rec,s,currency,opening,periods,proof

def shocks(body):
    result=[('base',Z,Z)]
    for name,obj in [('favorable',body.favorable),('adverse',body.adverse)]:
        if obj is None:continue
        a,b=pc.amount(obj.sales_pct),pc.amount(obj.cost_pct)
        if not -100<=a<=200 or not -100<=b<=200 or (name=='favorable' and (a<0 or b>0)) or (name=='adverse' and (a>0 or b<0)):fail('Chocs entre -100 % et +200 %, signes cohérents avec le scénario.')
        result.append((name,a,b))
    return result

def run(opening,periods,case):
    name,sales_pct,cost_pct=case
    fixed,bfr,cash,debt,equity=(opening[k] for k in pc.OPEN)
    if fixed+bfr+cash!=debt+equity:fail('Bilan d’ouverture simplifié déséquilibré.')
    out=[];opening_cash=cash
    for a,b,p,v in periods:
        sales=quant(v['SALES']*(1+sales_pct/100));cost=quant(v['CASH_COST']*(1+cost_pct/100));depr=v['DEPR'];interest=v['INTEREST'];ebitda=sales-cost;ebit=ebitda-depr;ebt=ebit-interest;tax=quant(max(Z,ebt)*v['TAX_RATE']);net=ebt-tax
        dbfr=v['END_BFR']-bfr;cfo=net+depr-dbfr;cfi=-v['CAPEX'];cff=v['DEBT_DRAW']-v['DEBT_REPAY']+v['EQUITY_IN']-v['DIVIDENDS'];cash_open=cash;cash+=cfo+cfi+cff;fixed+=v['CAPEX']-depr;debt+=v['DEBT_DRAW']-v['DEBT_REPAY'];equity+=net+v['EQUITY_IN']-v['DIVIDENDS'];bfr=v['END_BFR'];gap=fixed+bfr+cash-debt-equity
        if fixed<0 or debt<0 or gap:fail('Trajectoire incohérente ('+name+', '+p['id']+') : actif immobilisé/dette négatifs ou bilan déséquilibré.')
        fcff=ebit-quant(max(Z,ebit)*v['TAX_RATE'])+depr-dbfr-v['CAPEX']
        vals=dict(sales=sales,cash_cost=cost,ebitda=ebitda,ebit=ebit,interest=interest,tax=tax,net=net,delta_bfr=dbfr,cfo=cfo,cfi=cfi,cff=cff,fcff=fcff,cash_open=cash_open,cash=cash,fixed=fixed,bfr=bfr,debt=debt,equity=equity,gap=gap,need=max(Z,-cash))
        out.append(dict(period_id=p['id'],start=str(a),end=str(b),**{k:fmt(x) for k,x in vals.items()}))
    mincash=min([opening_cash,*[Decimal(x['cash']) for x in out]])
    return {'case':name,'sales_pct':fmt(sales_pct),'cost_pct':fmt(cost_pct),'periods':out,'summary':{'sales':fmt(sum((Decimal(x['sales']) for x in out),Z)),'net':fmt(sum((Decimal(x['net']) for x in out),Z)),'cash_end':fmt(cash),'min_cash_period_end_including_opening':fmt(mincash),'peak_need':fmt(max(Z,-mincash))}}

def variance(state,rec,company,currency,s,periods,body):
    if not body.actual_receipt_id:return None
    meta,_,_=fa.read_source(state,rec,body.actual_receipt_id)
    if meta['company_id']!=company or meta['currency']!=currency:fail('Réalisé hors société ou devise.',404)
    snap,_,_,period,start,end,*rest=sb.context(state,meta['balance_snapshot_id'])
    if not any(p['id']==period['id'] and a==start and b==end for a,b,p,v in periods):fail('Le réalisé doit correspondre exactement à une période sélectionnée, sans prorata.')
    actual={r['values']['account_id']:r for r in live(rec,'accounting.balance_line') if r['values'].get('snapshot_id')==snap['id']}
    budget=defaultdict(list);seen=set()
    for r in live(rec,'planning.budget_line'):
        v=r['values']
        if v.get('scenario_id')!=s['id'] or v.get('period_id')!=period['id'] or v.get('plan_type')!=body.plan_type:continue
        pc.same_unit(v,ref(rec,company,'core.company'))
        if r.get('company')!=company or r.get('year')!=period['year'] or v.get('currency_code')!=currency or Decimal(str(v.get('fx_rate_to_base')))!=1:fail('Ligne budgétaire hors périmètre ou devise non comparable.')
        aid=v.get('account_id');ref(rec,aid,'accounting.account',company);k=(aid,v.get('cost_center_id') or '',v.get('project_id') or '')
        if k in seen:fail('Double ligne budgétaire sur les mêmes axes.')
        seen.add(k);budget[aid].append(r)
    if len(set(actual)|set(budget))>LIMIT:fail('Comparatif supérieur à 2 000 comptes.',413)
    rows=[]
    for aid in sorted(set(actual)|set(budget)):
        acc=ref(rec,aid,'accounting.account',company);bs=budget[aid];ar=actual.get(aid);bv=sum((pc.amount(r['values'].get('amount')) for r in bs),Z) if bs else None;av=pc.amount(ar['values']['movement_debit'],'money')-pc.amount(ar['values']['movement_credit'],'money') if ar else None;delta=av-bv if av is not None and bv is not None else None
        rows.append(dict(account_id=aid,account_code=acc['values']['code'],account_name=acc['values'].get('name'),budget=fmt(bv),actual=fmt(av),delta=fmt(delta),delta_pct=fmt(delta/abs(bv)*100) if delta is not None and bv!=0 else None,budget_ids=[r['id'] for r in bs],budget_statuses=[r['status'] for r in bs],actual_id=ar['id'] if ar else None,state='comparable' if delta is not None else 'non_comparable'))
    rows.sort(key=lambda r:r['account_code']);return {'source':meta,'period_id':period['id'],'plan_type':body.plan_type,'rows':rows,'note':'Montants signés débit − crédit. Axes budgétaires agrégés par compte ; pas de répartition analytique du réalisé. Écart non qualifié favorable/défavorable. Un compte absent reste inconnu.'}

def report(state,company,body):
    rec,s,currency,opening,periods,proof=context(state,company,body);cases=[run(opening,periods,case) for case in shocks(body)]
    return {'engine':ENGINE,'company_id':company,'currency':currency,'scenario':{'id':s['id'],'code':s['values']['code'],'label':s['values']['label'],'version':s['values']['revision'],'status':s['status']},'request':body.model_dump(include=set(Request.model_fields)),'opening':{k:fmt(v) for k,v in opening.items()},'sources':proof,'cases':cases,'variance':variance(state,rec,company,currency,s,periods,body),'note':'Prévision simplifiée, hypothèses explicites, impôt effectif saisi, pas de calcul fiscal réglementaire. Chocs sur ventes et coûts seuls, BFR et autres hypothèses inchangés. Besoin mesuré aux bornes des périodes, hors tension intra-période. Aucun enregistrement ni approbation.'}

def snapshot(conn,wid,user,body):
    sp,_=c.indexed_read(conn,wid,user)
    if sp['revision']!=body.revision:fail('Révision modifiée : actualiser les sources.',409)
    d=report(json.loads(sp['state']),sp['company_id'],body);d.update(revision=sp['revision'],label=sp['label']);d['digest']=sb.digest(d);return d

@router.get('/workspaces/{wid}/fpa-review')
def options(wid:str,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        sp,_=c.indexed_read(conn,wid,user);state=json.loads(sp['state']);rec=c.record_map(state);co=sp['company_id']
        scopes=lambda code:[r for r in live(rec,code) if r.get('company')==co]
        sc=[{'id':r['id'],'status':r['status'],**{k:r['values'].get(k) for k in ('code','label','revision','start_date','end_date')}} for r in scopes('planning.scenario')]
        ps=[{'id':r['id'],**{k:r['values'].get(k) for k in ('label','period_type','start_date','end_date')}} for r in scopes('core.period')]
        rs=[]
        for r in scopes(sb.BATCH):
            if m:=sb.receipt(r):rs.append({'id':r['id'],'period_id':m['proof']['period_id'],'balance_snapshot_id':m['proof']['balance_snapshot_id']})
        return {'revision':sp['revision'],'label':sp['label'],'scenarios':sc,'periods':ps,'receipts':rs}

@router.post('/workspaces/{wid}/fpa-review/report')
def calculate(wid:str,body:Request,user=Depends(c.require_user)):
    with c.engine().begin() as conn:return snapshot(conn,wid,user,body)

@router.post('/workspaces/{wid}/fpa-review/export')
def export(wid:str,body:Export,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        d=snapshot(conn,wid,user,body)
        if d['digest']!=body.digest:fail('Preuve du calcul modifiée : recalculer avant export.',409)
        buf=io.StringIO(newline='');w=csv.writer(buf,delimiter=';');safe=re_export.safe_csv;common=[d['revision'],d['digest'],safe(d['company_id']),safe(d['scenario']['id']),safe(d['scenario']['version']),safe(d['scenario']['status']),d['currency']]
        prefix=['revision','digest','company_id','scenario_id','scenario_version','scenario_status','currency']
        if body.view=='forecast':
            keys=list(d['cases'][0]['periods'][0]);w.writerow(prefix+['case','sales_shock_pct','cost_shock_pct']+keys+['assumption_ids'])
            for case in d['cases']:
                used={None}
                for r in case['periods']:
                    used.add(r['period_id'])
                    w.writerow(common+[case['case'],case['sales_pct'],case['cost_pct']]+[safe(r[k]) if k=='period_id' else r[k] for k in keys]+[safe('|'.join(x['id'] for x in d['sources'] if x['period_id'] in used))])
        else:
            v=d['variance']
            if v is None:fail('Aucun réalisé sélectionné.')
            w.writerow(prefix+['receipt_id','source_sha256','source_approved','period_id','plan_type','account_code','account_name','budget','actual','delta','delta_pct','state','budget_ids','budget_statuses','actual_id'])
            for r in v['rows']:w.writerow(common+[safe(v['source']['receipt_id']),v['source']['source_digest'],v['source']['source_approved'],safe(v['period_id']),v['plan_type'],safe(r['account_code']),safe(r['account_name']),r['budget'],r['actual'],r['delta'],r['delta_pct'],r['state'],safe('|'.join(r['budget_ids'])),safe('|'.join(r['budget_statuses'])),safe(r['actual_id'])])
        return Response('\ufeff'+buf.getvalue(),media_type='text/csv; charset=utf-8',headers={'Content-Disposition':f'attachment; filename="DIAVIFIN_FPA_{body.view}.csv"','Cache-Control':'no-store'})
