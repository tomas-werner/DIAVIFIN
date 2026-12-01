"""RC29.3: read-only multi-workspace group working paper, not statutory consolidation.
All sources are RC15 receipts revalidated under the caller's full read rights.
No FX, NCI, acquisition accounting, equity eliminations or posting.
"""
from collections import defaultdict
from decimal import Decimal
from typing import Literal
import csv, io, json, re
from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import Field
from . import collaboration as c, statement_builder as sb, financial_analysis as fa, bi_portfolio as bi, group_scope as gs
from .accounting_review import LIMIT

router=APIRouter(prefix='/api/collab/group-review',tags=['group-review'])
VERSION='diavifin.group-review.v1'
Z=Decimal(0)
# Only symmetric, explicitly documented pairs of these RC15 account categories.
PAIRS={'balance':({'CLIENT','OCA','NOCA'},{'SUPPLIER','OCL','NOCL'}), 'sales':({'MERCH_SALES','PROD_SALES'},{'MERCH_COST','CONSUMPTION'}), 'financial':({'FIN_IN'},{'FIN_OUT'})}

def fail(msg,status=422):raise HTTPException(status,msg)
class Member(sb.StrictBody):
    workspace_id:bi.Ident
    receipt_id:bi.Ident
    entity_key:str=Field(min_length=1,max_length=128)
    scope_reference:str=Field(min_length=1,max_length=240)
class Match(sb.StrictBody):
    reference:str=Field(min_length=1,max_length=128)
    kind:Literal['balance','sales','financial']
    a_workspace:bi.Ident
    a_account:bi.Ident
    b_workspace:bi.Ident
    b_account:bi.Ident
    a_amount:str=Field(pattern=r'^\d{1,12}(\.\d{1,4})?$',max_length=17)
    b_amount:str=Field(pattern=r'^\d{1,12}(\.\d{1,4})?$',max_length=17)
    evidence_a:str=Field(min_length=1,max_length=240)
    evidence_b:str=Field(min_length=1,max_length=240)
class Request(sb.StrictBody):
    group_label:str=Field(min_length=1,max_length=160)
    parent_workspace:bi.Ident
    scope_note:str=Field(min_length=1,max_length=500)
    confirm_scope:bool=False
    confirm_policies:bool=False
    members:list[Member]=Field(min_length=2,max_length=6)
    matches:list[Match]=Field(default_factory=list,max_length=200)
    ownership:list[gs.Holding]|None=Field(default=None,min_length=1,max_length=5)
class Export(Request):
    expected_digest:str=Field(pattern=r'^[a-f0-9]{64}$')
    view:Literal['statements','matches','accounts','members','ownership']='statements'

def clean(x):return ' '.join(x.split())
def key(x):return clean(x).casefold()
def fmt(x):return fa.fmt(x)
def text_required(x):
    x=clean(x)
    if not x:fail('Référence ou justification vide.')
    return x

def identity_keys(company):
    v=company['values'];country=key(str(v.get('country_code') or ''))
    out=[]
    for k in ('ice','tax_identifier'):
        val=re.sub(r'[^a-z0-9]','',str(v.get(k) or '').lower())
        if val:out.append((country,k,val))
    reg=key(str(v.get('trade_register') or ''));city=key(str(v.get('trade_register_city') or ''))
    if reg and city:out.append((country,'register',city,reg))
    return out

def dataset(body,user,scope_only=False):
    if scope_only and (body.ownership is None or body.matches):fail('Le contrôle du périmètre exige les participations et aucun rapprochement.')
    if not body.confirm_scope or not body.confirm_policies:fail('Confirmer le périmètre, les méthodes comparables et la convention à 100 % si agrégation.')
    label=text_required(body.group_label);note=text_required(body.scope_note)
    sels=sorted(body.members,key=lambda x:x.workspace_id)
    ids={s.workspace_id for s in sels}
    if len(ids)!=len(sels) or body.parent_workspace not in ids:fail('Une seule version par dossier et une société mère sélectionnée.')
    entity_keys=[key(text_required(s.entity_key)) for s in sels]
    if len(set(entity_keys))!=len(sels):fail('Identifiant juridique déclaré en double.')
    with c.engine().begin() as conn:
        # Lock every authorized source before computing, sorted to avoid lock inversion.
        spaces=[c.indexed_read(conn,s.workspace_id,user)[0] for s in sels]
        members=[];accounts={};gross=defaultdict(lambda:Z);used=defaultdict(lambda:Z);applied=defaultdict(lambda:Z);refs=set();evidence=set();identities=set();baseline=None;template=None
        for s,sp in zip(sels,spaces):
            state=json.loads(sp['state']);rec=c.record_map(state);meta,lines,acc=fa.read_source(state,rec,s.receipt_id)
            if meta['company_id']!=sp['company_id']:fail('Source hors société du dossier.',404)
            co=rec[meta['company_id']][1]
            for k in identity_keys(co):
                if k in identities:fail('Identifiant fiscal/juridique identique dans deux dossiers : vérifier le doublon.')
                identities.add(k)
            dates=tuple(meta[k] for k in ('period_start','period_end','fiscal_start','fiscal_end','full_year','currency'))
            if baseline is None:baseline=dates;template=lines
            elif dates!=baseline:fail('Dates, durée d’exercice ou devise différentes : retraitement nécessaire.')
            if {r['line_code'] for r in lines}!={r['line_code'] for r in template}:fail('Rubriques RC15 incompatibles.',409)
            for r in lines:gross[r['line_code']]+=Decimal(r['amount'])
            members.append({**meta,'workspace_id':s.workspace_id,'workspace_label':sp['label'],'revision':sp['revision'],'entity_key':text_required(s.entity_key),'scope_reference':text_required(s.scope_reference),'role':'parent' if s.workspace_id==body.parent_workspace else 'member','aggregation_weight':'1.0000','accounting_standard':co['values'].get('accounting_standard')})
            for r in acc:
                accounts[(s.workspace_id,r['account_id'])]={**r,'workspace_id':s.workspace_id,'entity_key':text_required(s.entity_key),'receipt_id':s.receipt_id,'source_digest':meta['source_digest']}
        ownership=gs.review(body.parent_workspace,members,body.ownership) if body.ownership is not None else None
        if scope_only:
            data={'version':'diavifin.group-scope-paper.v1','state':'documentary_scope_only','group_label':label,'scope_note':note,'scope_confirmed':True,'policies_confirmed':True,'parent_workspace':body.parent_workspace,'currency':baseline[-1],'period_start':baseline[0],'period_end':baseline[1],'members':[{**m,'aggregation_weight':None} for m in members],'scope_review':ownership,'ownership':ownership['rows']}
            data['digest']=sb.digest(data);return data
        if ownership is not None and not ownership['eligible_for_aggregation']:fail('Périmètre incompatible avec le papier à 100 % : consulter les blocages du contrôle des participations.')
        net=dict(gross);matches=[]
        # Accept declared mismatches as review items; never silently eliminate min(a,b).
        for m in sorted(body.matches,key=lambda x:key(x.reference)):
            ref=text_required(m.reference);refkey=key(ref)
            if refkey in refs:fail('Référence de rapprochement en double.')
            refs.add(refkey)
            if m.a_workspace==m.b_workspace:fail('Une élimination exige deux dossiers distincts.')
            ka=(m.a_workspace,m.a_account);kb=(m.b_workspace,m.b_account);a=accounts.get(ka);b=accounts.get(kb)
            if not a or not b:fail('Compte source absent du périmètre sélectionné.',422)
            if a['bucket'] not in PAIRS[m.kind][0] or b['bucket'] not in PAIRS[m.kind][1]:fail('Sens ou catégories de comptes incompatibles avec l’élimination.')
            va,vb=Decimal(m.a_amount),Decimal(m.b_amount);ea,eb=text_required(m.evidence_a),text_required(m.evidence_b)
            for k,r,n,proof in ((ka,a,va,ea),(kb,b,vb,eb)):
                # Conservative: each source-account evidence reference may be used once.
                ek=(*k,key(proof))
                if ek in evidence:fail('Justificatif déjà utilisé sur ce compte source.')
                evidence.add(ek)
                used[k]+=n
                if n<=0 or n>LIMIT or used[k]>Decimal(r['amount']):fail('Montant nul ou surallocation du compte source.')
            amount=va if va==vb else Z
            if amount:
                for k,r in ((ka,a),(kb,b)):
                    applied[k]+=amount;net[fa.B[r['bucket']]]-=amount
            matches.append({**m.model_dump(),'reference':ref,'evidence_a':ea,'evidence_b':eb,'a_bucket':a['bucket'],'b_bucket':b['bucket'],'a_amount':fmt(va),'b_amount':fmt(vb),'difference':fmt(va-vb),'eliminated':fmt(amount),'status':'matched_declared' if amount else 'difference_not_eliminated'})
        # All derived RC15 lines are linear sums. Recalculate explicitly from adjusted
        # primitive buckets (never aggregate company ratios or double-count totals).
        v={k:net[fa.B[k]] for k in sb.BUCKETS}
        sales=v['MERCH_SALES']+v['PROD_SALES'];margin=v['MERCH_SALES']-v['MERCH_COST'];production=v['PROD_SALES']+v['PROD_STOCK']+v['PROD_CAP'];va=margin+production-v['CONSUMPTION'];ebe=va+v['OP_SUBSIDIES']-v['OP_TAX']-v['PERSONNEL'];op=ebe+v['OP_OTHER_IN']-v['OP_OTHER_OUT']+v['OP_REVERSALS']-v['OP_DEPR'];fin=v['FIN_IN']-v['FIN_OUT'];nc=v['NC_IN']-v['NC_OUT'];rn=op+fin+nc-v['TAX'];equity=v['EQUITY_BASE']+rn;assets=sum(v[k] for k in sb.ASSET);liabs=sum(v[k] for k in sb.LIAB)+equity
        net.update(DF_SALES=sales,DF_TRADE_MARGIN=margin,DF_PRODUCTION=production,DF_EQUITY=equity,RC15_VA=va,RC15_EBE=ebe,RC15_OP_RESULT=op,RC15_FIN_RESULT=fin,RC15_NC_RESULT=nc,RC15_NET_RESULT=rn,RC15_TOTAL_ASSETS=assets,RC15_TOTAL_LIABS=liabs)
        if any(abs(x)>LIMIT for x in [*gross.values(),*net.values()]):fail('Agrégat hors limite de précision du pilote.')
        if assets!=liabs or assets<0 or any(v[k]<0 for k,spec in sb.BUCKETS.items() if not spec[4]) or rn!=gross['RC15_NET_RESULT']:fail('Éliminations incompatibles avec l’équilibre ou les rubriques du groupe.')
        statements=[{**r,'origin':'group_working_paper','amount':fmt(net[r['line_code']]),'gross':fmt(gross[r['line_code']]),'adjustment':fmt(net[r['line_code']]-gross[r['line_code']])} for r in template]
        account_rows=[{**r,'declared':fmt(used[k]),'eliminated':fmt(applied[k]),'remaining_account_amount':fmt(Decimal(r['amount'])-applied[k])} for k,r in sorted(accounts.items())]
        data={'version':VERSION,'state':'management_working_paper','group_label':label,'scope_note':note,'scope_confirmed':True,'policies_confirmed':True,'parent_workspace':body.parent_workspace,'currency':baseline[-1],'period_start':baseline[0],'period_end':baseline[1],'members':members,'matches':matches,'statements':statements,'accounts':account_rows,'metrics':fa.metrics(statements),'summary':{'entities':len(members),'matches':len(matches),'differences':sum(x['status']!='matched_declared' for x in matches),'assets':fmt(assets),'sales':fmt(sales),'net_result':fmt(rn),'balance_gap':fmt(assets-liabs),'balance_eliminated':fmt(sum((Decimal(x['eliminated']) for x in matches if x['kind']=='balance'),Z)),'income_eliminated':fmt(sum((Decimal(x['eliminated']) for x in matches if x['kind']!='balance'),Z))},'note':'Somme arithmétique à 100 % sur périmètre déclaré, pas une méthode de consolidation réglementaire. Les pièces réciproques et la détention sont attestées par le demandeur, non vérifiées juridiquement. Les comptes non éliminés ne sont pas assimilés à des encours intragroupe. Pas de retraitement des titres de participation, goodwill, intérêts minoritaires, marges sur stocks, fiscalité différée ni conversion. Aucun enregistrement comptable.'}
        if ownership is not None:data.update(scope_review=ownership,ownership=ownership['rows'])
        data['digest']=sb.digest(data);return data

@router.get('/workspaces')
def options(user=Depends(c.require_user)):return bi.workspaces(user)
@router.post('/scope',dependencies=[Depends(c.write_guard)])
def scope(body:Request,user=Depends(c.require_user)):return dataset(body,user,scope_only=True)

@router.post('/report',dependencies=[Depends(c.write_guard)])
def report(body:Request,user=Depends(c.require_user)):return dataset(body,user)

FIELDS={
 'statements':['line_code','statement_type','side','line_label','unit','gross','adjustment','amount','origin'],
 'matches':['reference','kind','a_workspace','a_account','b_workspace','b_account','a_bucket','b_bucket','a_amount','b_amount','difference','eliminated','status','evidence_a','evidence_b'],
 'accounts':['workspace_id','entity_key','receipt_id','source_digest','record_id','account_id','account_code','account_name','bucket','amount','rule_id','declared','eliminated','remaining_account_amount'],
 'ownership':['workspace_id','company','entity_key','owner_workspace','owner_company','depth','path','method','capital_pct','voting_pct','group_interest_pct','outside_interest_pct','period_covered','effective_from','effective_to','evidence','decision_reference','source_digest','revision','blocker_codes','warning_codes','scope_aggregation_eligible'],
 'members':['workspace_id','workspace_label','revision','company_id','company','entity_key','role','aggregation_weight','scope_reference','receipt_id','balance_snapshot_id','mapping_version','source_digest','source_approved','accounting_standard']}
NUM={'gross','adjustment','amount','a_amount','b_amount','difference','eliminated','declared','remaining_account_amount','aggregation_weight','revision','mapping_version','depth','capital_pct','voting_pct','group_interest_pct','outside_interest_pct'}
@router.post('/export',dependencies=[Depends(c.write_guard)])
def export(body:Export,user=Depends(c.require_user)):
    data=dataset(body,user)
    return export_data(body,data)

@router.post('/scope-export',dependencies=[Depends(c.write_guard)])
def scope_export(body:Export,user=Depends(c.require_user)):
    if body.view!='ownership':fail('Seul le périmètre est exportable depuis ce contrôle.')
    return export_data(body,dataset(body,user,scope_only=True))

def export_data(body,data):
    if body.view not in data:fail('Vue non disponible : renseigner les participations.')
    if data['digest']!=body.expected_digest:fail('Sélection, sources ou révision modifiées : recalculer avant export.',409)
    out=io.StringIO(newline='');w=csv.writer(out,delimiter=';',lineterminator='\r\n',quoting=csv.QUOTE_ALL);fields=FIELDS[body.view];prefix=['digest','group_label','scope_note','scope_confirmed','policies_confirmed','parent_workspace','period_start','period_end','currency','state'];w.writerow(prefix+fields)
    for row in data[body.view]:w.writerow([bi.csv_cell(data[k]) for k in prefix]+[row.get(k) if k in NUM else bi.csv_cell(row.get(k)) for k in fields])
    return Response('\ufeff'+out.getvalue(),media_type='text/csv; charset=utf-8',headers={'Content-Disposition':f'attachment; filename="DIAVIFIN_group_{body.view}.csv"','Cache-Control':'no-store'})
