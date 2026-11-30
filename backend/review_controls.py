"""RC1 pilot: deterministic group-package arithmetic and targeted risk/fiscal guards.
No regulatory/tax rates, no cross-workspace access, no claim of statutory consolidation.
"""
from collections import Counter, defaultdict
from decimal import Decimal, InvalidOperation
from datetime import date
import re
from fastapi import HTTPException

PACK='local.group_package'; ELIM='local.group_elimination'
KEYS=('assets','liabilities','equity','revenue','expenses','internal_receivables','internal_payables','internal_revenue','internal_expenses')
MAX=9007199254740991
SCALE=10000

def fail(msg): raise HTTPException(422,msg)
def blank(x): return x is None or isinstance(x,str) and not x.strip()
def dec(x,lo=None,hi=None,precision=None):
    if isinstance(x,bool) or not isinstance(x,(str,int,float,Decimal)): raise ValueError('Nombre invalide')
    s=str(x).strip().replace(',','.')
    if not re.fullmatch(r'[-+]?\d+(?:\.\d+)?',s) or len(s)>64: raise ValueError('Nombre invalide')
    try: n=Decimal(s)
    except InvalidOperation: raise ValueError('Nombre invalide')
    if not n.is_finite() or (lo is not None and n<lo) or (hi is not None and n>hi) or (precision is not None and n.as_tuple().exponent < -precision):raise ValueError('Nombre hors limites')
    return n

def amt(x,negative=False): return int(dec(x,-Decimal(MAX)/SCALE if negative else 0,Decimal(MAX)/SCALE,4)*SCALE)
def code(x): return isinstance(x,str) and re.fullmatch(r'[A-Z0-9][A-Z0-9_.-]{0,39}',x)
def label(x): return isinstance(x,str) and bool(x.strip()) and len(x)<=200
def safe(x):
    if abs(x)>MAX:raise ValueError('Somme hors précision du pilote')
    return x

def group(packages,adjustments,currency):
    if not isinstance(currency,str) or not re.fullmatch('[A-Z]{3}',currency):raise ValueError('Devise du dossier non définie')
    if not packages or len(packages)>200 or len(adjustments)>1000:raise ValueError('Périmètre absent ou trop volumineux')
    entities={};gross=dict.fromkeys(KEYS,0);elims={'balance':0,'income':0};used=defaultdict(int);refs=set()
    for row in packages:
        v=row['values'];k=v.get('entity_code')
        if not code(k) or k in entities or not label(v.get('entity_label')) or not label(v.get('source_reference')) or v.get('currency_code')!=currency:raise ValueError('Lot invalide, dupliqué ou devise différente')
        a={key:amt(v.get(key),key=='equity') for key in KEYS}
        if safe(safe(a['assets']-a['liabilities'])-a['equity'])!=0:raise ValueError('Bilan déséquilibré : '+k)
        if any(a[x]>a[y] for x,y in [('internal_receivables','assets'),('internal_payables','liabilities'),('internal_revenue','revenue'),('internal_expenses','expenses')]):raise ValueError('Montant intragroupe supérieur au total : '+k)
        for key in KEYS:gross[key]=safe(gross[key]+a[key])
        entities[k]=a
    for row in adjustments:
        v=row['values'];a,b=v.get('entity_a'),v.get('entity_b');kind=v.get('kind');ref=v.get('reference')
        if not code(a) or not code(b) or a not in entities or b not in entities or a==b or kind not in ('balance','income') or not label(ref) or ref.strip().upper() in refs:raise ValueError('Élimination invalide ou référence en double')
        refs.add(ref.strip().upper());n=amt(v.get('amount'))
        if n<=0:raise ValueError('Élimination strictement positive requise')
        keys=('internal_receivables','internal_payables') if kind=='balance' else ('internal_revenue','internal_expenses')
        for ent,key in zip((a,b),keys):
            used[(ent,key)]=safe(used[(ent,key)]+n)
            if used[(ent,key)]>entities[ent][key]:raise ValueError('Surallocation intragroupe : '+ent+' / '+key)
        elims[kind]=safe(elims[kind]+n)
    net=dict(gross)
    for key,kind in [('assets','balance'),('liabilities','balance'),('internal_receivables','balance'),('internal_payables','balance'),('revenue','income'),('expenses','income'),('internal_revenue','income'),('internal_expenses','income')]:net[key]=safe(net[key]-elims[kind])
    for v in (gross,net):v['result']=safe(v['revenue']-v['expenses'])
    net['balance_gap']=safe(safe(net['assets']-net['liabilities'])-net['equity'])
    return dict(valid=True,entities=len(entities),gross=gross,net=net,elims=elims)

def optional(v,k,lo=0,hi=1,integer=False):
    x=v.get(k)
    if blank(x):return None
    n=dec(x,lo,hi)
    if integer and n!=n.to_integral_value():raise ValueError('Entier requis : '+k)
    return n

def risk_summary(v):
    def field(k,lo,hi,integer=False):
        try:return optional(v,k,lo,hi,integer)
        except ValueError:return None
    def money(k):
        try:return None if blank(v.get(k)) else Decimal(amt(v[k]))/SCALE
        except ValueError:return None
    def level(p):return None if p is None else next((i for i in range(1,5) if p<=Decimal(i)/5),5)
    p,i,rp,ri=field('probability',0,1),field('impact_level',1,5,True),field('residual_probability',0,1),field('residual_impact_level',1,5,True)
    a,ra,app=money('impact_amount'),money('residual_impact_amount'),money('appetite_threshold')
    ex=None if p is None or a is None else float(p*a);rex=None if rp is None or ra is None else float(rp*ra)
    return dict(score=None if p is None or i is None else level(p)*int(i),residual=None if rp is None or ri is None else level(rp)*int(ri),exposure=ex,residual_exposure=rex,above_appetite=None if rp is None or ra is None or app is None else rp*ra>app)

def actual_date(x):
    if blank(x):return None
    if not isinstance(x,str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}',x):raise ValueError('Date invalide')
    return date.fromisoformat(x)

def reference(records,row,field,form,required=True,same_year=True):
    x=row['values'].get(field)
    if blank(x) and not required:return None
    pair=records.get(x) if isinstance(x,str) else None
    if not pair or pair[0]!=form or pair[1].get('deleted') or pair[1].get('company')!=row.get('company') or same_year and pair[1].get('year')!=row.get('year'):raise ValueError('Référence absente ou hors contexte : '+field)
    return pair[1]

def validate_review(previous,records):
    scopes=defaultdict(lambda:[[],[]]);currency={r['id']:r['values'].get('currency_code') for f,r in records.values() if f=='core.company' and not r.get('deleted')}
    risk_forms={'risk.register','risk.scorecard','risk.score_criterion','risk.mitigation','risk.control','risk.control_test','risk.incident'}
    fiscal_forms={'tax.return_header','tax.tax_payment','legal.compliance_obligation'}
    try:
        # Every group scope is checked after each transaction: deletion and changes cannot orphan an elimination.
        for f,r in records.values():
            if r.get('deleted') or f not in (PACK,ELIM):continue
            v=r['values'];p=reference(records,r,'period_id','core.period')
            if not code(v.get('group_code')) or p['values'].get('fiscal_year_id')!=r.get('year'):raise ValueError('Période/périmètre de groupe invalide')
            if not actual_date(p['values'].get('start_date')) or not actual_date(p['values'].get('end_date')) or p['values']['end_date']<p['values']['start_date']:raise ValueError('Dates de période de groupe invalides')
            scopes[(r['company'],r['year'],v['period_id'],v['group_code'])][f==ELIM].append(r)
        for (company,*_), (ps,es) in scopes.items():group(ps,es,currency.get(company))
        # Reject changed values only; legacy rows are readable and flagged by the view.
        for rid,(f,r) in records.items():
            if r.get('deleted') or f not in risk_forms|fiscal_forms:continue
            old=previous.get(rid)
            if old and old[1]['values']==r['values'] and old[1].get('deleted')==r.get('deleted') and old[1].get('status')==r.get('status'):continue
            v=r['values']
            if f in ('risk.register','risk.scorecard','risk.control_test','tax.return_header','tax.tax_payment'):reference(records,r,'period_id','core.period')
            if f=='risk.register':
                for k in ('probability','residual_probability'):optional(v,k)
                for k in ('impact_level','residual_impact_level'):optional(v,k,1,5,True)
                for k in ('impact_amount','residual_impact_amount','appetite_threshold'):
                    if not blank(v.get(k)):amt(v[k])
                if not all(label(v.get(k)) for k in ('code','category','label')):raise ValueError('Code, catégorie et libellé de risque requis')
            elif f=='risk.score_criterion':
                reference(records,r,'scorecard_id','risk.scorecard');dec(v.get('weight'),0,1);optional(v,'score_value',0,100)
                if not label(v.get('indicator_code')):raise ValueError('Code critère requis')
            elif f in ('risk.mitigation','risk.control','risk.incident'):
                reference(records,r,'risk_id','risk.register')
                if f=='risk.mitigation':optional(v,'progress');actual_date(v.get('due_on'))
            elif f=='risk.control_test':reference(records,r,'control_id','risk.control');actual_date(v.get('tested_on'))
            elif f=='tax.return_header':
                reference(records,r,'obligation_id','tax.obligation',same_year=False)
                if not actual_date(v.get('filing_due_date')):raise ValueError('Échéance de dépôt obligatoire')
                for k in ('payment_due_date','filed_on'):actual_date(v.get(k))
            elif f=='tax.tax_payment':
                reference(records,r,'obligation_id','tax.obligation',same_year=False)
                ref=reference(records,r,'return_id','tax.return_header',required=False)
                if ref and ref['values'].get('obligation_id')!=v.get('obligation_id'):raise ValueError('Déclaration et obligation incompatibles')
                if not actual_date(v.get('due_date')):raise ValueError('Échéance paiement obligatoire')
                paid_date=actual_date(v.get('paid_on'));amt(v.get('expected_amount'))
                paid=None if blank(v.get('paid_amount')) else amt(v['paid_amount'])
                if (paid and not paid_date) or (paid_date and paid is None):raise ValueError('Montant payé et date à renseigner ensemble')
            elif f=='legal.compliance_obligation':
                for k in ('issued_on','due_on','fulfilled_on'):actual_date(v.get(k))
        # Reject only new duplicate risk/criterion keys, or new overweight sets.
        def stats(rs):
            keys=Counter();weights=defaultdict(Decimal)
            for f,r in rs.values():
                if r.get('deleted'):continue
                v=r['values'];ctx=(r.get('company'),r.get('year'))
                if f=='risk.register':keys[(f,*ctx,str(v.get('period_id')),str(v.get('code','')).strip().upper())]+=1
                if f=='risk.score_criterion':
                    keys[(f,*ctx,str(v.get('scorecard_id')),str(v.get('indicator_code','')).strip().upper())]+=1
                    try:weights[(*ctx,str(v.get('scorecard_id')))]+=dec(v.get('weight'),0,1)
                    except ValueError:pass
            return keys,weights
        pk,pw=stats(previous);nk,nw=stats(records)
        if any(n>1 and n>pk[k] for k,n in nk.items()):raise ValueError('Code risque ou critère dupliqué')
        if any(n>1 and n>pw[k] for k,n in nw.items()):raise ValueError('Pondération de scoring supérieure à 100 %')
    except (ValueError,TypeError,InvalidOperation) as e:fail(str(e))


def review_summary(state,year_id,period_id,group_code):
    from .collaboration import record_map
    records=record_map(state)
    company_rows=[r for f,r in records.values() if f=='core.company' and not r.get('deleted')]
    if len(company_rows)!=1:fail('Société du dossier indisponible')
    co=company_rows[0];company=co['id'];currency=co['values'].get('currency_code')
    p=records.get(period_id)
    if not p or p[0]!='core.period' or p[1].get('company')!=company or p[1].get('year')!=year_id or p[1].get('deleted'):fail('Période hors dossier')
    in_scope=lambda r:not r.get('deleted') and r.get('company')==company and r.get('year')==year_id and r['values'].get('period_id')==period_id
    risks=[dict(id=r['id'],status=r['status'],**risk_summary(r['values'])) for f,r in records.values() if f=='risk.register' and in_scope(r)]
    result=None
    if group_code:
        if not code(group_code):fail('Code groupe invalide')
        ps=[r for f,r in records.values() if f==PACK and in_scope(r) and r['values'].get('group_code')==group_code];es=[r for f,r in records.values() if f==ELIM and in_scope(r) and r['values'].get('group_code')==group_code]
        try:result=group(ps,es,currency);result['all_approved']=all(r['status']=='approved' for r in ps+es)
        except ValueError as e:result={'valid':False,'errors':[str(e)]}
    return dict(currency=currency,risks=risks,group=result,engine='review-1.0-rc1',unit_scale=SCALE)
