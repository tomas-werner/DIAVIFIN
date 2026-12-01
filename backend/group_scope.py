"""RC32.4E: documentary ownership tree; not a legal control determination.
One direct shareholder per selected subsidiary, no cross/parallel holdings.
The calculated group interest is a product of capital percentages, not a
consolidation weight. No acquisition accounting or minority amounts.
"""
from datetime import date
from decimal import Decimal, localcontext
from typing import Literal
from fastapi import HTTPException
from pydantic import Field
from . import statement_builder as sb, bi_portfolio as bi

PCT=r'^\d{1,3}(\.\d{1,4})?$'
DAY=r'^\d{4}-\d{2}-\d{2}$'

class Holding(sb.StrictBody):
    owner_workspace:bi.Ident
    subsidiary_workspace:bi.Ident
    capital_pct:str=Field(pattern=PCT,max_length=8)
    voting_pct:str=Field(pattern=PCT,max_length=8)
    method:Literal['global','equity','excluded']
    effective_from:str=Field(pattern=DAY)
    effective_to:str|None=Field(default=None,pattern=DAY)
    evidence:str=Field(min_length=1,max_length=240)
    decision_reference:str=Field(min_length=1,max_length=500)

def fail(msg):raise HTTPException(422,msg)
def clean(s):
    s=' '.join(s.split())
    if not s:fail('Référence de participation ou de décision vide.')
    return s

def day(s):
    try:return date.fromisoformat(s)
    except (ValueError,TypeError):fail('Date de participation invalide.')

def pct(v):
    # Keep the complete decimal product; do not round a chain at each link.
    return format(v.normalize(),'f') if v else '0'

def review(parent,members,holdings):
    by_id={m['workspace_id']:m for m in members};ids=set(by_id)
    if parent not in ids or len(by_id)!=len(members):fail('Racine ou sociétés du périmètre invalides.')
    if len(holdings)!=len(ids)-1:fail('Une participation directe par société hors mère est requise.')
    edges={}
    for h in holdings:
        a,b=h.owner_workspace,h.subsidiary_workspace
        if a not in ids or b not in ids or a==b or b==parent or b in edges:fail('Participation hors périmètre, boucle directe, racine détenue ou filiale en double.')
        cap,vote=Decimal(h.capital_pct),Decimal(h.voting_pct)
        if not (0<cap<=100 and 0<=vote<=100):fail('Capital strictement positif et droits de vote compris entre 0 et 100 % requis.')
        start=day(h.effective_from);end=day(h.effective_to) if h.effective_to is not None else None
        if end is not None and end<start:fail('Fin de participation antérieure à son début.')
        edges[b]=(h,cap,vote,start,end,clean(h.evidence),clean(h.decision_reference))
    # Resolve each path independently and reject cycles or disconnected components.
    paths={parent:[parent]}
    for member in sorted(ids-{parent}):
        cur=member;seen=set();chain=[]
        while cur!=parent:
            if cur in seen or cur not in edges:fail('Cycle ou participation non rattachée à la société mère.')
            seen.add(cur);chain.append(cur);cur=edges[cur][0].owner_workspace
        paths[member]=[parent,*reversed(chain)]
    rows=[];blockers=[];warnings=[]
    # A full-period tree is required for our existing simple 100% aggregation.
    root=by_id[parent];period_start=day(root['period_start']);period_end=day(root['period_end'])
    if not root['full_year']:blockers.append({'workspace_id':parent,'code':'annual_source_required'})
    with localcontext() as ctx:
        ctx.prec=64
        for wid,path in sorted(paths.items(),key=lambda x:(len(x[1]),x[0])):
            m=by_id[wid]
            if not m['source_approved']:warnings.append({'workspace_id':wid,'code':'source_not_approved'})
            if wid==parent:
                rows.append({'workspace_id':wid,'company':m['company'],'entity_key':m['entity_key'],'owner_workspace':None,'owner_company':None,'depth':0,'path':path,'method':'parent','capital_pct':None,'voting_pct':None,'group_interest_pct':'100','outside_interest_pct':'0','period_covered':True,'effective_from':None,'effective_to':None,'evidence':m['scope_reference'],'decision_reference':None,'source_digest':m['source_digest'],'revision':m['revision']})
                continue
            h,cap,vote,start,end,evidence,decision=edges[wid]
            interest=Decimal(100);covered=True;global_path=True
            for child in path[1:]:
                ch,cc,_,cs,ce,_,_=edges[child]
                interest=interest*cc/100
                covered=covered and cs<=period_start and (ce is None or ce>=period_end)
                global_path=global_path and ch.method=='global'
            if not covered:blockers.append({'workspace_id':wid,'code':'ownership_period_not_covered'})
            if h.method!='global':blockers.append({'workspace_id':wid,'code':'method_not_supported_by_aggregation'})
            elif not global_path:blockers.append({'workspace_id':wid,'code':'non_global_ancestor'})
            if h.method=='global' and vote<=50:warnings.append({'workspace_id':wid,'code':'direct_votes_at_most_half_review_control_evidence'})
            rows.append({'workspace_id':wid,'company':m['company'],'entity_key':m['entity_key'],'owner_workspace':h.owner_workspace,'owner_company':by_id[h.owner_workspace]['company'],'depth':len(path)-1,'path':path,'method':h.method,'capital_pct':pct(cap),'voting_pct':pct(vote),'group_interest_pct':pct(interest),'outside_interest_pct':pct(100-interest),'period_covered':covered,'effective_from':h.effective_from,'effective_to':h.effective_to,'evidence':evidence,'decision_reference':decision,'source_digest':m['source_digest'],'revision':m['revision']})
    for row in rows:
        wid=row['workspace_id'];row['blocker_codes']=';'.join(x['code'] for x in blockers if x['workspace_id']==wid);row['warning_codes']=';'.join(x['code'] for x in warnings if x['workspace_id']==wid);row['scope_aggregation_eligible']=not blockers
    return {'version':'diavifin.group-scope.v1','model':'single_direct_owner_tree','eligible_for_aggregation':not blockers,'rows':rows,'blockers':blockers,'warnings':warnings,'note':'Pourcentages de capital déclarés, produits le long du chemin unique. Droits de vote directs distincts : aucune qualification juridique automatique du contrôle. Le complément à 100 % est un intérêt hors groupe indicatif, pas un montant d’intérêts minoritaires. Une seule chaîne de détention par société, sans détentions croisées ou parallèles. La méthode et les pièces sont déclarées, non certifiées. Seules les chaînes globales couvrant tout l’exercice autorisent le papier de préconsolidation à 100 %, sans retraitement d’acquisition, de titres ni d’intérêts minoritaires.'}
