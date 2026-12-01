"""RC32.3B: read-only reconciliation of a documented VAT worksheet.
Never a tax return. The timing engine is explicitly partial; neither missing
amounts nor unresolved events are treated as zero or legally deductible tax.
"""
from datetime import timedelta
from decimal import Decimal
from typing import Literal, Annotated
import csv
import io
import json
from fastapi import APIRouter, Depends
from fastapi.responses import Response
from pydantic import Field
from . import collaboration as c, accounting_reference as ref, business_cycle as b, vat_timing as vt
from .bi_portfolio import csv_cell

router = APIRouter(prefix='/api/collab', tags=['vat-declaration-review'])
Amount = Annotated[str, Field(pattern=r'^\d{1,12}(\.\d{1,4})?$', max_length=17)]
SignedAmount = Annotated[str, Field(pattern=r'^-?\d{1,12}(\.\d{1,4})?$', max_length=18)]
Reference = Annotated[str, Field(min_length=1, max_length=500)]
Digest = Annotated[str, Field(pattern=r'^[0-9a-f]{64}$')]
NOTE = ('Controle arithmetique documentaire, non reglementaire. Les montants candidats TVA restent partiels ; '
        'une concordance ne prouve pas le droit a deduction, le credit anterieur ni le montant a declarer. '
        'Aucun enregistrement, aucune ecriture et aucun depot fiscal.')

class Declared(ref.Strict):
    reference: Reference
    sales_vat: Amount | None = None
    purchase_vat: Amount | None = None
    prior_credit: Amount | None = None
    credit_as_of: str | None = Field(default=None, pattern=r'^\d{4}-\d{2}-\d{2}$')
    credit_reference: Reference | None = None
    net_adjustments: SignedAmount | None = None
    adjustment_reference: Reference | None = None
    payable: Amount | None = None
    closing_credit: Amount | None = None

class Request(ref.Strict):
    timing: vt.Request
    timing_digest: Digest
    declaration: Declared

class Export(Request):
    expected_digest: Digest
    dataset: Literal['comparison', 'issues', 'json'] = 'json'


def report(rec, cid, q):
    timing = vt.report(rec, cid, q.timing)
    if timing['sha256'] != q.timing_digest:
        ref.fail('Simulation TVA modifiee : recalculer avant rapprochement.', 409)
    d = q.declaration
    fields = ('sales_vat', 'purchase_vat', 'prior_credit', 'net_adjustments', 'payable', 'closing_credit')
    amounts = {key: b.d(getattr(d, key)) for key in fields}
    for key in fields:
        if getattr(d, key) is not None and amounts[key] is None:
            ref.fail('Montant hors limites : ' + key)
    if d.prior_credit is not None:
        expected = b.iso(timing['start']) - timedelta(days=1)
        if b.iso(d.credit_as_of) != expected or not d.credit_reference:
            ref.fail('Documenter le credit anterieur a la veille de la periode, meme nul.')
    elif d.credit_as_of is not None or d.credit_reference is not None:
        ref.fail('Montant du credit anterieur manquant.')
    if amounts['net_adjustments'] not in (None, b.ZERO) and not d.adjustment_reference:
        ref.fail('Justifier les regularisations nettes non nulles.')
    if d.net_adjustments is None and d.adjustment_reference is not None:
        ref.fail('Montant des regularisations manquant.')
    issues = [{'scope':'timing', **x} for x in timing['issues']]
    def issue(code, key, message):
        issues.append({'scope':'declaration', 'code':code, 'record_id':key, 'message':message})
    for key, amount in amounts.items():
        if amount is None:
            issue('DECLARED_AMOUNT_MISSING', key, 'Montant non renseigne ; aucun zero presume.')
    rows = []
    candidates = {t['direction']:t['candidate_vat'] for t in timing['totals']}
    for key, direction in (('sales_vat','sale'), ('purchase_vat','purchase')):
        amount, candidate = amounts[key], b.d(candidates[direction])
        if candidates[direction] is not None and candidate is None:
            ref.fail('Total candidat hors limite du papier de travail.', 413)
        gap = amount-candidate if amount is not None and candidate is not None else None
        control = ('DECLARED_MISSING' if amount is None else 'CANDIDATE_MISSING' if candidate is None else
                   'MATCH_PARTIAL' if gap == 0 else 'GAP_PARTIAL')
        if candidate is None:
            issue('CANDIDATE_MISSING', key, 'Aucun montant candidat calculable ; comparaison impossible.')
        elif gap is not None and gap != 0:
            issue('CANDIDATE_GAP', key, 'Ecart declaration moins montant candidat partiel ; a justifier.')
        rows.append({'field':key, 'declared':b.fmt(amount), 'candidate':b.fmt(candidate), 'difference':b.fmt(gap), 'control':control})
    # This is an identity over the user's own worksheet, not a liquidation
    # from the candidate VAT totals and not a statutory declaration formula.
    net_inputs = [amounts[k] for k in fields[:4]]
    net = None if any(x is None for x in net_inputs) else net_inputs[0]-net_inputs[1]-net_inputs[2]+net_inputs[3]
    payable, credit = amounts['payable'], amounts['closing_credit']
    reported_net = payable-credit if payable is not None and credit is not None else None
    exclusive = payable is not None and credit is not None and not (payable>0 and credit>0)
    if payable is not None and credit is not None and not exclusive:
        issue('CONFLICTING_BALANCES', 'closing_credit', 'Montants a payer et a reporter simultanement positifs.')
    gap = reported_net-net if reported_net is not None and net is not None else None
    if gap is not None and gap != 0:
        issue('BALANCE_GAP','net','Solde renseigne different de la somme algebrique des rubriques documentees.')
    arithmetic = 'INCOMPLETE' if gap is None else 'INCONSISTENT' if gap != 0 or not exclusive else 'MATCH'
    rows.append({'field':'net', 'declared':b.fmt(reported_net), 'candidate':b.fmt(net), 'difference':b.fmt(gap), 'control':arithmetic})
    out = {k:timing[k] for k in ('company_id','year_id','profile_id','profile_version','profile_sha256','revision','start','end','currency','frequency','sales_regime','regime_reference','scope_reference')}
    out.update({'engine':'diavifin.vat-declaration-review.rc323b.v1', 'timing_sha256':timing['sha256'],
                'declaration':{**d.model_dump(), **{k:b.fmt(v) for k,v in amounts.items()}}, 'comparison':rows,
                'declared_arithmetic':{'calculated_net':b.fmt(net),'reported_net':b.fmt(reported_net),'difference':b.fmt(gap),'control':arithmetic},
                'issues':sorted(issues,key=lambda x:(x['scope'],x['code'],x['record_id'])),
                'timing_event_count':len(timing['events']), 'timing_issue_count':len(timing['issues']),
                'workpaper_complete':False,'tax_return_eligible':False,'legal_applicability_verified':False,'note':NOTE})
    out['sha256'] = ref.digest(out)
    return out


def current(wid, q, user):
    with c.engine().begin() as conn:
        space,_ = c.indexed_read(conn,wid,user)
        if q.timing.revision != space['revision']:
            ref.fail('Dossier modifie : recalculer la simulation TVA.',409)
        return report(c.record_map(json.loads(space['state'])),space['company_id'],q)

@router.post('/workspaces/{wid}/accounting-reference/vat-declaration-review',dependencies=[Depends(c.write_guard)])
def review(wid:str,q:Request,user=Depends(c.require_user)):
    return current(wid,q,user)

@router.post('/workspaces/{wid}/accounting-reference/vat-declaration-export',dependencies=[Depends(c.write_guard)])
def export(wid:str,q:Export,user=Depends(c.require_user)):
    result = current(wid,q,user)
    if result['sha256'] != q.expected_digest:
        ref.fail('Rapprochement obsolete : recalculer.',409)
    if q.dataset == 'json':
        return result
    meta = 'company_id year_id profile_id profile_version revision start end currency frequency sales_regime timing_sha256 sha256 tax_return_eligible'.split()
    keys = ('field declared candidate difference control' if q.dataset=='comparison' else 'scope code record_id message').split()
    dec = result['declaration']
    documentary = ['reference','prior_credit','credit_as_of','credit_reference','net_adjustments','adjustment_reference','payable','closing_credit']
    numeric = {'declared','candidate','difference','prior_credit','net_adjustments','payable','closing_credit'}
    buf=io.StringIO(newline='');w=csv.writer(buf,delimiter=';',lineterminator='\r\n',quoting=csv.QUOTE_ALL)
    w.writerow(meta+['document_'+k for k in documentary]+keys)
    def cell(key,value):return value if key in numeric else csv_cell(value)
    for row in result[q.dataset]:
        w.writerow([csv_cell(result[k]) for k in meta]+[cell(k,dec[k]) for k in documentary]+[cell(k,row.get(k)) for k in keys])
    return Response('\ufeff'+buf.getvalue(),media_type='text/csv; charset=utf-8',headers={'Content-Disposition':f'attachment; filename="DIAVIFIN_TVA_REVIEW_{q.dataset}.csv"','Cache-Control':'no-store'})
