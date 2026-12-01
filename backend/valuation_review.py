"""RC32.4D - read-only, reproducible DCF workpaper on stored pilot models.
Not an appraisal, market-data feed, forecast certification or accounting posting.
"""
from decimal import Decimal, localcontext
from typing import Annotated, Literal
import csv, io, json, re
from fastapi import APIRouter, Depends
from fastapi.responses import Response
from pydantic import Field
from . import collaboration as c, financial_analysis as fa, statement_builder as sb
from .accounting_reference import Strict
from .planning_controls import when, amount
from .bi_portfolio import csv_cell

router=APIRouter(prefix='/api/collab', tags=['valuation-review'])
VERSION='diavifin.valuation-review.rc324d.v1'
NOTE=('Valorisation documentaire, non expertise independante. Flux FCFF, cout du capital, fiscalite, dette nette et actifs hors exploitation sont des hypotheses enregistrees, non controlees sur pieces. '
      'Actualisation ACT/365, taux et croissance en fractions, calcul Decimal a 50 chiffres puis arrondi a quatre decimales. '
      'Sensibilites toutes choses egales par ailleurs, sans probabilite. Aucun rapprochement automatique avec le bilan ou le business plan, aucune ecriture ni validation de valeur de marche.')
Id=Annotated[str,Field(strict=True,min_length=1,max_length=128)]
Step=Annotated[str,Field(strict=True,pattern=r'^(0|[1-9][0-9]{0,1})(\.[0-9]{1,4})?$',max_length=7)]
class Request(Strict):
    revision:int=Field(ge=0,le=2147483646,strict=True)
    model_id:Id
    rate_step_pct:Step
    growth_step_pct:Step
class Export(Request):
    expected_digest:Annotated[str,Field(pattern=r'^[a-f0-9]{64}$')]
    dataset:Literal['csv','json']='csv'


def ref(records,rid,code,cid=None):
    item=records.get(rid)
    if not item or item[0]!=code or item[1].get('deleted') or (cid is not None and item[1].get('company')!=cid):
        fa.fail('Source absente ou hors societe : '+code,404)
    return item[1]


def text(v,desc):
    if not isinstance(v,str) or not v.strip() or len(v)>4000 or any(ord(ch)<32 and ch not in '\r\n\t' for ch in v):fa.fail('Reference documentaire requise : '+desc)
    return v.strip()


def num(v,desc):
    if isinstance(v,bool) or not re.fullmatch(r'-?[0-9]{1,16}(\.[0-9]{1,10})?',str(v)):
        fa.fail('Hypothese numerique explicite requise : '+desc)
    n=Decimal(str(v))
    if abs(n)>Decimal('100'):fa.fail('Hypothese hors domaine : '+desc)
    return n


def wacc(v):
    if v.get('discount_rate') not in (None,''):
        return num(v['discount_rate'],'discount_rate'),{'mode':'explicit','inputs':{'discount_rate':str(v['discount_rate'])},'exact_rate':str(v['discount_rate'])}
    keys=('risk_free_rate','beta','equity_risk_premium','specific_risk_premium','cost_of_debt','effective_tax_rate','equity_weight','debt_weight')
    a={k:num(v.get(k),k) for k in keys}
    rf,b,erp,sp,kd,t,e,d=[a[k] for k in keys]
    if not (0<=t<=1 and 0<=e<=1 and 0<=d<=1 and e+d==1 and b>=0 and erp>=0 and kd>=0):fa.fail('Poids, prime, beta, cout de dette ou taux fiscal incoherents.')
    ke=rf+b*erp+sp;after=kd*(1-t);rate=e*ke+d*after
    return rate,{'mode':'wacc','inputs':{k:str(v[k]) for k in keys},'cost_of_equity':fa.fmt(ke),'cost_of_debt_after_tax':fa.fmt(after),'exact_cost_of_equity':format(ke,'f'),'exact_cost_of_debt_after_tax':format(after,'f'),'exact_rate':format(rate,'f'),'formula':'E*(Rf+beta*ERP+prime specifique)+D*Kd*(1-t)'}


def calc(origin,flows,mode,rate,growth,terminal,net_debt,nonop):
    if not 0<rate<=2:return None,'Taux DCF hors domaine (0, 200%].'
    last=flows[-1];prev=origin
    if mode=='gordon':
        if not -1<growth<rate or last['amount']<=0:return None,'Gordon : WACC > g > -100% et dernier FCFF positif.'
        for f in flows:
            if not 364<=(f['date']-prev).days<=367:return None,'Gordon : FCFF annuels consecutifs requis.'
            prev=f['date']
        tv=last['amount']*(1+growth)/(rate-growth)
    else:tv=terminal if mode=='explicit' else Decimal(0)
    # Keep full precision through the enterprise-to-equity bridge.
    present=[f['amount']/(1+rate)**(Decimal((f['date']-origin).days)/365) for f in flows]
    pv=sum(present,Decimal(0));tpv=tv/(1+rate)**(Decimal((last['date']-origin).days)/365)
    ev=pv+tpv;eq=ev-net_debt+nonop
    return {'pv_fcff':fa.fmt(pv),'terminal_value':fa.fmt(tv),'pv_terminal':fa.fmt(tpv),'enterprise_value':fa.fmt(ev),'equity_value':fa.fmt(eq),'terminal_share_pct':fa.fmt(tpv/ev*100) if ev>0 else None,'present_values':[fa.fmt(x) for x in present]},None


def report(state,cid,q):
    records=c.record_map(state);co=ref(records,cid,'core.company');currency=co['values'].get('currency_code')
    if not isinstance(currency,str) or not re.fullmatch('[A-Z]{3}',currency):fa.fail('Devise de base absente.')
    m=ref(records,q.model_id,'valuation.model',cid);v=m['values'];origin=when(v.get('valuation_date'))
    if v.get('method')!='dcf':fa.fail('Ce controle concerne uniquement les modeles DCF.')
    period=ref(records,v.get('period_id'),'core.period',cid);year=ref(records,m.get('year'),'core.fiscal_year',cid)
    if period.get('year')!=m.get('year') or period['values'].get('fiscal_year_id')!=year['id'] or not when(year['values'].get('start_date'))<=when(period['values'].get('start_date'))<=origin<=when(period['values'].get('end_date'))<=when(year['values'].get('end_date')):fa.fail('Date de valorisation hors periode ou exercice incoherent.')
    reference=text(v.get('notes'),'modele et hypotheses');mode=v.get('terminal_method')
    if mode not in ('gordon','explicit','none'):fa.fail('Methode terminale explicite requise.')
    nd=amount(v.get('net_debt'));no=amount(v.get('non_operating_assets'),'money')
    # No silent treatment of adjustments or other types of cash flow.
    kids=sorted([(code,r) for code,r in records.values() if code in ('valuation.cash_flow','valuation.adjustment','valuation.comparable') and not r.get('deleted') and r['values'].get('model_id')==m['id']],key=lambda x:x[1]['id'])
    if len(kids)>200:fa.fail('Plus de 200 sources : reduire le modele.')
    if any(r.get('company')!=cid for _,r in kids):fa.fail('Source de valorisation hors societe.')
    if any(code=='valuation.adjustment' for code,_ in kids):fa.fail('Ajustements distincts non pris en charge : documenter leur traitement avant calcul.')
    raw=[];terms=[];grouped={};excluded=[]
    for code,r in kids:
        x=r['values']
        if code=='valuation.comparable':excluded.append(r['id']);continue
        kind=x.get('flow_type')
        if kind not in ('fcff','terminal'):fa.fail('Flux incompatible avec DCF FCFF : '+r['id'])
        dt=when(x.get('flow_date'));a=amount(x.get('amount'));proof=text(x.get('source_reference'),'flux '+r['id'])
        if dt<=origin or (dt-origin).days>36525 or x.get('currency_code')!=currency or num(x.get('fx_rate_to_base'),'conversion')!=1:fa.fail('Date, horizon ou devise de flux incompatible.')
        raw.append({'id':r['id'],'status':r['status'],'version':r['version'],'date':dt.isoformat(),'kind':kind,'amount':fa.fmt(a),'reference':proof})
        if kind=='terminal':terms.append((dt,a));continue
        grouped.setdefault(dt,{'date':dt,'amount':Decimal(0),'ids':[]});grouped[dt]['amount']+=a;grouped[dt]['ids'].append(r['id'])
    flows=sorted(grouped.values(),key=lambda f:f['date'])
    if not flows:fa.fail('FCFF futurs requis.')
    if mode=='explicit' and (len(terms)!=1 or terms[0][0]!=flows[-1]['date'] or terms[0][1]<0):fa.fail('Un seul terminal positif ou nul a la derniere date FCFF est requis.')
    if mode!='explicit' and terms:fa.fail('Flux terminal incompatible avec la methode choisie.')
    terminal=terms[0][1] if terms else Decimal(0)
    with localcontext() as ctx:
        ctx.prec=50
        rate,rate_detail=wacc(v);g=num(v.get('terminal_growth_rate'),'croissance terminale') if mode=='gordon' else None
        rs=Decimal(q.rate_step_pct)/100;gs=Decimal(q.growth_step_pct)/100
        if not 0<rs<=Decimal('.2') or not (0<gs<=Decimal('.2') if mode=='gordon' else gs==0):fa.fail('Pas de sensibilite entre 0 et 20 points ; croissance nulle hors Gordon.')
        base,error=calc(origin,flows,mode,rate,g,terminal,nd,no)
        if error:fa.fail(error)
        sensitivity=[]
        for i in (-1,0,1):
            for j in ((-1,0,1) if mode=='gordon' else (0,)):
                rr=rate+i*rs;gg=g+j*gs if g is not None else None
                case,reason=calc(origin,flows,mode,rr,gg,terminal,nd,no)
                sensitivity.append({'rate_pct':fa.fmt(rr*100),'growth_pct':fa.fmt(gg*100) if gg is not None else None,'rate_offset_pct':fa.fmt(i*rs*100),'growth_offset_pct':fa.fmt(j*gs*100),'enterprise_value':case['enterprise_value'] if case else None,'equity_value':case['equity_value'] if case else None,'reason':reason})
        return {'engine':VERSION,'revision':q.revision,'company_id':cid,'currency':currency,'model_id':m['id'],'model_code':v.get('code'),'model_version':v.get('version_no'),'scenario_id':v.get('scenario_id'),'model_status':m['status'],'period_id':period['id'],'valuation_date':origin.isoformat(),'model_reference':reference,'source_digest':sb.digest({'model':m,'period':period,'year':year,'currency':currency,'children':kids}),'rate_detail':rate_detail,'rate_pct':fa.fmt(rate*100),'growth_pct':fa.fmt(g*100) if g is not None else None,'terminal_method':mode,'net_debt':fa.fmt(nd),'non_operating_assets':fa.fmt(no),'base':base,'flows':[{'date':f['date'].isoformat(),'days':(f['date']-origin).days,'amount':fa.fmt(f['amount']),'present_value':pv,'source_ids':f['ids']} for f,pv in zip(flows,base['present_values'])],'raw_flows':raw,'excluded_comparables':excluded,'sensitivity':sensitivity,'parameters':q.model_dump(),'evidence_independently_verified':False,'published':False,'note':NOTE}


def snapshot(wid,q,user):
    with c.engine().begin() as conn:
        sp,_=c.indexed_read(conn,wid,user)
        if sp['revision']!=q.revision:fa.fail('Revision modifiee : actualiser les modeles.',409)
        d=report(json.loads(sp['state']),sp['company_id'],Request(**q.model_dump(include=set(Request.model_fields))));d['label']=sp['label'];d['digest']=sb.digest(d);return d

@router.get('/workspaces/{wid}/valuation-review')
def list_models(wid:str,user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        sp,_=c.indexed_read(conn,wid,user);state=json.loads(sp['state']);models=[{'id':r['id'],'code':r['values'].get('code'),'version':r['values'].get('version_no'),'date':r['values'].get('valuation_date'),'terminal_method':r['values'].get('terminal_method'),'status':r['status']} for r in state['rows'].get('valuation.model',[]) if not r.get('deleted') and r.get('company')==sp['company_id'] and r['values'].get('method')=='dcf']
        return {'revision':sp['revision'],'label':sp['label'],'models':sorted(models,key=lambda x:x['id'])}

@router.post('/workspaces/{wid}/valuation-review/report',dependencies=[Depends(c.write_guard)])
def get_report(wid:str,q:Request,user=Depends(c.require_user)):
    return snapshot(wid,q,user)

@router.post('/workspaces/{wid}/valuation-review/export',dependencies=[Depends(c.write_guard)])
def export_report(wid:str,q:Export,user=Depends(c.require_user)):
    d=snapshot(wid,q,user)
    if d['digest']!=q.expected_digest:fa.fail('Modele ou parametres modifies : recalculer.',409)
    headers={'Cache-Control':'no-store','Content-Disposition':'attachment; filename="DIAVIFIN_DCF.'+q.dataset+'"'}
    if q.dataset=='json':return Response(json.dumps(d,ensure_ascii=False,indent=2),media_type='application/json',headers=headers)
    buf=io.StringIO(newline='');w=csv.writer(buf,delimiter=';');w.writerow(['revision','digest','source_sha256','model_id','model_code','currency','valuation_date','rate_pct','growth_pct','kind','code_or_date','amount','present_value','scenario_rate_pct','scenario_growth_pct','reference_or_reason'])
    common=[csv_cell(d[k]) for k in ('revision','digest','source_digest','model_id','model_code','currency','valuation_date')]+[d['rate_pct'],d['growth_pct']]
    for k,x in d['base'].items():
        if k!='present_values':w.writerow(common+['result',k,x,'','','',csv_cell(d['model_reference'])])
    for r in d['raw_flows']:w.writerow(common+['source_'+r['kind'],csv_cell(r['date']),r['amount'],'','','',csv_cell(r['id']+' : '+r['reference'])])
    for r in d['flows']:w.writerow(common+['fcff_discounted',r['date'],r['amount'],r['present_value'],'','',csv_cell(','.join(r['source_ids']))])
    for r in d['sensitivity']:w.writerow(common+['sensitivity','equity_value',r['equity_value'],'',r['rate_pct'],r['growth_pct'],csv_cell(r['reason'])])
    return Response('\ufeff'+buf.getvalue(),media_type='text/csv; charset=utf-8',headers=headers)
