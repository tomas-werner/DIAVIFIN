"""RC32.3C: annual documentary income-tax bridge, not a statutory tax engine.
RC15 is independently recomputed. All tax adjustments and selections are
assertions, not inferred eligibility. No posting, persistence or filing.
"""
from decimal import Decimal
from typing import Literal
import csv, io, json
from fastapi import APIRouter, Depends
from fastapi.responses import Response
from pydantic import Field
from . import collaboration as c, financial_analysis as fa, statement_builder as sb
from . import accounting_reference as ar, fiscal_reference as fr
from .bi_portfolio import csv_cell
from .vat_declaration_review import Amount, Reference, Digest

router = APIRouter(prefix='/api/collab', tags=['income-tax-review'])
ZERO = Decimal(0)
NOTE = ('Papier de travail IS en MAD, non reglementaire. Le resultat avant impot provient du CPC analytique RC15. '
        'Reintegrations, deductions et deficits imputes sont des assertions documentaires hors charge deja neutralisee. '
        'Le scenario a taux unique utilise une regle explicitement choisie, sans determiner son applicabilite legale. '
        'Cotisation minimale, selection de impot brut, acomptes et imputation sont declares, sans calcul legal ni '
        'choix automatique du regime. Un solde negatif ne prouve pas un droit au remboursement. '
        'Aucun depot, aucune ecriture, aucune sauvegarde du papier de travail.')

class Evidence(ar.Strict):
    amount: Amount
    reference: Reference

class Adjustment(Evidence):
    code: str = Field(pattern=r'^[A-Za-z0-9_-]{1,50}$')
    label: Reference
    kind: Literal['addback','deduction']
    account_id: str | None = Field(default=None, min_length=1, max_length=128)

class Request(ar.Strict):
    revision: int = Field(ge=0, le=2147483646, strict=True)
    receipt_id: str = Field(min_length=1,max_length=128)
    scope_reference: Reference
    confirm_scope: bool = Field(strict=True)
    adjustments: list[Adjustment] | None = Field(default=None,max_length=500)
    adjustment_reference: Reference | None = None
    loss_used: Evidence | None = None
    ordinary_rule_code: str | None = Field(default=None,pattern=r'^[A-Za-z0-9_-]{1,40}$')
    minimum_tax: Evidence | None = None
    gross_tax: Evidence | None = None
    gross_basis: Literal['ordinary','minimum','other'] | None = None
    advances: Evidence | None = None

class Export(Request):
    expected_digest: Digest
    dataset: Literal['summary','adjustments','json'] = 'summary'

def report(rec, source, q):
    meta, statements, accounts = source
    if not meta['full_year'] or meta['currency'] != 'MAD':
        fa.fail('Exercice annuel complet en MAD requis.')
    if not q.confirm_scope:
        fa.fail('Confirmer le perimetre et absence de double compte.')
    vals={x['line_code']:Decimal(x['amount']) for x in statements}
    net=vals['RC15_NET_RESULT']; tax=vals['DF_TAX']
    before=sum((vals[k] for k in ('RC15_OP_RESULT','RC15_FIN_RESULT','RC15_NC_RESULT')), ZERO)
    if net+tax != before:fa.fail('CPC incoherent : resultat avant impot.',409)
    issues=[]; rows=[]
    def issue(code,message):issues.append({'code':code,'message':message})
    def row(code,label,amount,origin,reference=None):
        rows.append({'code':code,'label':label,'amount':fa.fmt(amount),'origin':origin,'reference':reference})
    def amount(e):return Decimal(e.amount) if e is not None else None
    def evrow(code,label,e):
        row(code,label,amount(e),'analyst_assertion',e.reference if e else None)
        if e is None:issue(code+'_MISSING',label+' : montant non renseigne, aucun zero presume.')
    row('NET','Resultat net comptable',net,'verified_rc15','RC15_NET_RESULT')
    row('BOOK_TAX','Impots sur les resultats comptabilises (rubrique globale)',tax,'verified_rc15','DF_TAX')
    row('PRE_TAX','Resultat comptable avant impot',before,'verified_rc15','RC15_OP_RESULT + RC15_FIN_RESULT + RC15_NC_RESULT')
    if not meta['source_approved']:issue('SOURCE_DRAFT','La balance source n est pas entierement approuvee.')
    ar.verify_profiles(rec)
    selected=ar.require_general_model(rec,meta['company_id'],meta['year_id'],meta['fiscal_start'],meta['fiscal_end'])
    rule=None
    if q.ordinary_rule_code:
        rule=fr.resolve(rec,meta['company_id'],meta['year_id'],meta['fiscal_end'],'IS',q.ordinary_rule_code)
        if selected is None or rule['profile_id']!=selected[0]['id'] or rule['rule']['valid_from']>meta['fiscal_start'] or rule['rule']['valid_until']<meta['fiscal_end']:
            fa.fail('Une seule version et une regle couvrant tout exercice sont requises.',409)
        if rule['rule']['mode']!='rate':issue('RATE_DOCUMENTARY','Regle documentaire sans taux : scenario non calculable.')
    else:issue('RATE_MISSING','Aucune regle IS a taux unique selectionnee.')
    detail=[]; adds=deducts=None
    if q.adjustments is None:
        if q.adjustment_reference is not None:fa.fail('Liste des ajustements manquante.')
        issue('ADJUSTMENTS_MISSING','Liste des reintegrations/deductions non documentee.')
    else:
        if not q.adjustment_reference:fa.fail('Documenter la liste des ajustements, meme vide.')
        codes=set(); account_map={a['account_id']:a for a in accounts}
        adds=deducts=ZERO
        for a in q.adjustments:
            if a.code.casefold() in codes:fa.fail('Code ajustement duplique.')
            codes.add(a.code.casefold())
            acc=account_map.get(a.account_id) if a.account_id is not None else None
            if a.account_id is not None and acc is None:fa.fail('Compte absent du CPC/bilan source.')
            if acc is not None and acc['bucket']=='TAX':fa.fail('Impots sur les resultats deja neutralises : ne pas les reintegrer une seconde fois.')
            n=amount(a)
            if a.kind=='addback':adds+=n
            else:deducts+=n
            detail.append({**a.model_dump(),'amount':fa.fmt(n),'account_code':acc['account_code'] if acc else None})
    row('ADDBACKS','Reintegrations documentees',adds,'analyst_assertion',q.adjustment_reference)
    row('DEDUCTIONS','Deductions documentees',deducts,'analyst_assertion',q.adjustment_reference)
    adjusted=before+adds-deducts if adds is not None else None
    row('FISCAL_BEFORE_LOSS','Resultat fiscal documentaire avant deficits',adjusted,'calculated')
    evrow('LOSS_USED','Deficits anterieurs imputes (assertion)',q.loss_used)
    loss=amount(q.loss_used)
    if loss is not None and adjusted is not None and loss>max(adjusted,ZERO):fa.fail('Imputation superieure au resultat fiscal positif du scenario.')
    remaining=adjusted-loss if adjusted is not None and loss is not None else None
    row('FISCAL_AFTER_LOSS','Resultat fiscal documentaire apres imputation',remaining,'calculated')
    rate=Decimal(rule['rule']['rate']) if rule and rule['rule']['rate'] is not None else None
    ordinary=max(remaining,ZERO)*rate if remaining is not None and rate is not None else None
    # The receipt convention is 4 decimal places; compare on that same convention.
    ordinary=Decimal(fa.fmt(ordinary)) if ordinary is not None else None
    row('ORDINARY_SCENARIO','Scenario IS a taux unique (non legal)',ordinary,'documented_hypothesis',rule['rule']['legal_reference'] if rule else None)
    evrow('MINIMUM_TAX','Cotisation minimale declaree',q.minimum_tax)
    evrow('GROSS_TAX','Impot brut retenu par analyste',q.gross_tax)
    gross=amount(q.gross_tax)
    if (gross is None)!=(q.gross_basis is None):fa.fail('Documenter le montant brut et le choix de comparaison ensemble.')
    expected={'ordinary':ordinary,'minimum':amount(q.minimum_tax),'other':None}.get(q.gross_basis)
    selection_gap=gross-expected if gross is not None and expected is not None else None
    if gross is not None and expected is None:issue('GROSS_NOT_COMPARED','Montant brut retenu sans candidat comparable.')
    if selection_gap is not None and selection_gap!=0:issue('GROSS_GAP','Ecart entre impot brut retenu et candidat selectionne.')
    row('GROSS_GAP','Ecart brut retenu moins candidat choisi',selection_gap,'calculated',q.gross_basis)
    minimum=amount(q.minimum_tax)
    if gross is not None and minimum is not None and gross<minimum:
        issue('GROSS_BELOW_DOCUMENTED_MINIMUM','Le brut retenu est inferieur a la cotisation minimale declaree : justifier le choix, sans inference legale.')
    if gross is not None and gross!=tax:
        issue('BOOK_TAX_GAP','Ecart avec la rubrique globale des impots sur les resultats : analyser avant toute ecriture.')
    row('BOOK_GAP','Ecart brut retenu moins rubrique comptable globale',gross-tax if gross is not None else None,'calculated','Comparaison indicative, pas une proposition de regularisation')
    evrow('ADVANCES','Acomptes et imputations declares',q.advances)
    advances=amount(q.advances)
    row('NET_SETTLEMENT','Solde documentaire brut moins imputations',gross-advances if gross is not None and advances is not None else None,'calculated')
    result={'engine':'diavifin.income-tax-review.rc323c.v1','revision':q.revision,'source':meta,'scope_reference':q.scope_reference,
            'adjustment_reference':q.adjustment_reference,'adjustments':detail if q.adjustments is not None else None,
            'ordinary_rule':rule,'gross_basis':q.gross_basis,'rows':rows,'issues':issues,
            'arithmetic_complete':all(x is not None for x in (adds,loss,ordinary,minimum,gross,advances)),
            'selected_candidate_matches':selection_gap==0 if selection_gap is not None else None,
            'legal_applicability_verified':False,'tax_return_eligible':False,'published':False,'note':NOTE}
    result['digest']=sb.digest(result)
    return result

def snapshot(wid,q,user):
    with c.engine().begin() as conn:
        sp,_=c.indexed_read(conn,wid,user)
        if sp['revision']!=q.revision:fa.fail('Dossier modifie : actualiser et recalculer.',409)
        state=json.loads(sp['state']);rec=c.record_map(state);source=fa.read_source(state,rec,q.receipt_id)
        if source[0]['company_id']!=sp['company_id']:fa.fail('Source hors societe.',404)
        return report(rec,source,q)

@router.post('/workspaces/{wid}/financial-analysis/income-tax',dependencies=[Depends(c.write_guard)])
def preview(wid:str,q:Request,user=Depends(c.require_user)):
    return Response(json.dumps(snapshot(wid,q,user),ensure_ascii=False),media_type='application/json',headers={'Cache-Control':'no-store'})

@router.post('/workspaces/{wid}/financial-analysis/income-tax-export',dependencies=[Depends(c.write_guard)])
def export(wid:str,q:Export,user=Depends(c.require_user)):
    d=snapshot(wid,q,user)
    if d['digest']!=q.expected_digest:fa.fail('Papier de travail modifie : recalculer.',409)
    if q.dataset=='json':return Response(json.dumps(d,ensure_ascii=False),media_type='application/json',headers={'Cache-Control':'no-store'})
    meta=d['source'];rule=d['ordinary_rule'] or {};keys='code label amount origin reference'.split() if q.dataset=='summary' else 'code label kind amount reference account_id account_code'.split()
    common={'revision':d['revision'],'digest':d['digest'],'company_id':meta['company_id'],'receipt_id':meta['receipt_id'],'source_digest':meta['source_digest'],'year_id':meta['year_id'],'currency':meta['currency'],'period_start':meta['period_start'],'period_end':meta['period_end'],'source_approved':meta['source_approved'],'profile_id':rule.get('profile_id'),'profile_version':rule.get('profile_version'),'profile_sha256':rule.get('profile_sha256'),'rule_code':rule.get('code'),'rule_sha256':rule.get('rule_sha256'),'documented_rate':(rule.get('rule') or {}).get('rate'),'scope_reference':d['scope_reference'],'adjustment_reference':d['adjustment_reference'],'gross_basis':d['gross_basis'],'arithmetic_complete':d['arithmetic_complete'],'selected_candidate_matches':d['selected_candidate_matches'],'tax_return_eligible':False,'note':d['note']}
    buf=io.StringIO(newline='');w=csv.writer(buf,delimiter=';',lineterminator='\r\n',quoting=csv.QUOTE_ALL);w.writerow(list(common)+keys)
    for r in (d['rows'] if q.dataset=='summary' else (d['adjustments'] or [])):
        w.writerow([csv_cell(v) for v in common.values()]+[r.get(k) if k=='amount' else csv_cell(r.get(k)) for k in keys])
    return Response('\ufeff'+buf.getvalue(),media_type='text/csv; charset=utf-8',headers={'Content-Disposition':f'attachment; filename="DIAVIFIN_IS_{q.dataset}.csv"','Cache-Control':'no-store'})
