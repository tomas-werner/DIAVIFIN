"""RC32.0: documented analytical workpapers, never a regulatory statement.
Only RN and operating result come from verified RC15. All other amounts are
explicit analyst assertions for the same scope, period and currency. No posting.
"""
from decimal import Decimal, localcontext
from typing import Literal
import csv, io, json
from fastapi import APIRouter, Depends
from fastapi.responses import Response
from pydantic import Field
from . import collaboration as c, financial_analysis as fa, statement_builder as sb
from .accounting_reference import Strict
from .bi_portfolio import csv_cell

router = APIRouter(prefix='/api/collab', tags=['advanced-finance'])
VERSION = 'diavifin.advanced-finance.rc320.v1'
# Explicit magnitudes. Negative CFADS and operating tax adjustments are not
# silently inferred; the latter (tax benefit) is outside the chosen ROIC model.
FIELDS = {
    'CAF': {
        'noncash_expenses': 'Charges calculees admissibles, hors VNC de cession',
        'noncash_income': 'Produits calcules admissibles, hors produits de cession et quote-part de subventions',
        'disposal_book_value': 'VNC des immobilisations cedees incluse dans le RN',
        'disposal_proceeds': 'Produits de cession inclus dans le RN',
        'grant_income': 'Quote-part de subventions d investissement incluse dans le RN',
    },
    'DSCR': {
        'cfads': 'Flux disponible pour le service de la dette, avant principal et interets (signe)',
        'principal': 'Principal contractuellement exigible sur la periode',
        'interest': 'Interets contractuellement exigibles sur la periode',
    },
    'ROIC': {
        'operating_tax': 'Impot attribuable au resultat operationnel (montant positif ou zero)',
        'capital_start': 'Capital investi operationnel au debut de la periode (signe)',
        'capital_end': 'Capital investi operationnel a la fin de la periode (signe)',
    },
}
SIGNED = {'cfads', 'capital_start', 'capital_end'}
NOTE = ('Papier de travail indicatif. Seuls RN et resultat d exploitation proviennent du recu RC15 recontrole. '
        'Les autres montants et references sont saisis par l analyste, sans verification independante des justificatifs. '
        'Meme societe, periode, devise et perimetre; aucune annualisation, publication, ecriture ou certification. '
        'CAF non reglementaire: verifier la ventilation CGNC applicable (notamment les dotations/reprises circulantes '
        'et de tresorerie), la realisation des cessions et l absence de double compte. '
        'DSCR sur service contractuel exigible, non sur paiements effectifs; aucune deduction de solvabilite automatique. '
        'ROIC sur resultat operationnel apres impot documente et moyenne arithmetique des capitaux investis; '
        'convention analytique, non comparable sans methodes homogenes.')

class Evidence(Strict):
    amount: str = Field(pattern=r'^-?(0|[1-9][0-9]{0,15})(\.[0-9]{1,4})?$', max_length=22)
    reference: str = Field(min_length=1, max_length=500)

class Request(Strict):
    revision: int = Field(ge=0, strict=True)
    receipt_id: str = Field(min_length=1, max_length=128)
    source_digest: str = Field(pattern=r'^[a-f0-9]{64}$')
    metric: Literal['CAF', 'DSCR', 'ROIC']
    inputs: dict[str, Evidence] = Field(max_length=5)
    scope_reference: str = Field(min_length=1, max_length=500)
    confirm_scope: bool = Field(strict=True)

class Export(Request):
    expected_digest: str = Field(pattern=r'^[a-f0-9]{64}$')


def report(meta, statements, q):
    if not q.confirm_scope:
        fa.fail('Confirmer le perimetre, les compléments et l absence de double compte.')
    if meta['source_digest'] != q.source_digest:
        fa.fail('Source modifiee : recalculer le rapport analytique.', 409)
    keys = FIELDS[q.metric]
    if set(q.inputs) != set(keys):
        fa.fail('Tous les complements du calcul selectionne sont requis, zero explicite compris.')
    vals = {k: Decimal(q.inputs[k].amount) for k in keys}
    if any(v < 0 and k not in SIGNED for k, v in vals.items()):
        fa.fail('Un montant a saisir en valeur positive est negatif.')
    # Reject invisible/empty documentary assertions; these are not verified documents.
    if any(not x.reference.strip() or any(ord(ch)<32 for ch in x.reference) for x in q.inputs.values()) or any(ord(ch)<32 for ch in q.scope_reference):
        fa.fail('Reference documentaire invalide.')
    s = {x['line_code']: Decimal(x['amount']) for x in statements}
    source_lines = []
    denom = None
    components = []
    with localcontext() as ctx:
        ctx.prec = 50
        if q.metric == 'CAF':
            rn = s['RC15_NET_RESULT']
            source_lines = [{'code':'RC15_NET_RESULT','amount':fa.fmt(rn)}]
            correction = vals['noncash_expenses'] - vals['noncash_income'] + vals['disposal_book_value'] - vals['disposal_proceeds'] - vals['grant_income']
            num = rn + correction
            components = [{'code':'net_adjustments','amount':fa.fmt(correction)}]
            result = num
            formula = 'RN + charges calculees - produits calcules + VNC cessions - produits cessions - quote-part subventions'
            unit = meta['currency']
        elif q.metric == 'DSCR':
            num = vals['cfads']; denom = vals['principal'] + vals['interest']
            result = num / denom if denom > 0 else None
            formula = 'CFADS / (principal exigible + interets exigibles)'
            unit = 'x'
        else:
            op = s['RC15_OP_RESULT']
            source_lines = [{'code':'RC15_OP_RESULT','amount':fa.fmt(op)}]
            num = op - vals['operating_tax']
            denom = (vals['capital_start'] + vals['capital_end']) / 2
            result = num / denom * 100 if min(vals['capital_start'],vals['capital_end']) > 0 else None
            formula = '(resultat exploitation - impot operationnel) / capital investi moyen x 100'
            unit = 'pct'
        reason = None
        if result is None:
            reason = ('Service de la dette nul : ratio non calculable.' if q.metric == 'DSCR' else
                      'Capital investi non strictement positif a une borne : ratio non interpretable.')
        result = {
            'engine': VERSION, 'revision': q.revision, 'source': meta,
            'metric': q.metric, 'unit': unit, 'formula': formula, 'value': fa.fmt(result),
            'numerator': fa.fmt(num), 'denominator': (format(denom, 'f') if denom is not None and Decimal(fa.fmt(denom)) != denom else fa.fmt(denom)), 'reason': reason,
            'source_lines': source_lines, 'components': components,
            'inputs': [{'code':k,'label':keys[k], 'amount':fa.fmt(vals[k]), 'reference':q.inputs[k].reference,
                        'origin':'analyst_assertion'} for k in keys],
            'scope_reference':q.scope_reference, 'confirm_scope':True,
            'source_approved':meta['source_approved'], 'evidence_independently_verified':False,
            'published':False, 'note':NOTE,
        }
    result['digest'] = sb.digest(result)
    return result


def snapshot(wid, q, user):
    with c.engine().begin() as conn:
        space,_ = c.indexed_read(conn,wid,user)
        if space['revision'] != q.revision:
            fa.fail('Dossier modifie : recalculer avant consultation.',409)
        state = json.loads(space['state'])
        meta,statements,_ = fa.read_source(state,c.record_map(state),q.receipt_id)
        if meta['company_id'] != space['company_id']:
            fa.fail('Source hors societe.',404)
        return report(meta, statements, q)


@router.post('/workspaces/{wid}/financial-analysis/advanced', dependencies=[Depends(c.write_guard)])
def preview(wid:str, q:Request, user=Depends(c.require_user)):
    return Response(json.dumps(snapshot(wid,q,user),ensure_ascii=False),media_type='application/json',headers={'Cache-Control':'no-store'})


@router.post('/workspaces/{wid}/financial-analysis/advanced-export', dependencies=[Depends(c.write_guard)])
def export(wid:str, q:Export, user=Depends(c.require_user)):
    d = snapshot(wid,q,user)
    if d['digest'] != q.expected_digest:
        fa.fail('Selection ou complements modifies : recalculer avant export.',409)
    s = d['source']; buf = io.StringIO(newline='')
    writer = csv.writer(buf,delimiter=';',quoting=csv.QUOTE_ALL,lineterminator='\r\n')
    common = ['revision','digest','receipt_id','source_sha256','company_id','period_start','period_end','currency','source_approved','metric','scope_reference','formula','unit','reason','evidence_independently_verified','note']
    writer.writerow(common+['kind','code','amount','reference'])
    prefix = [d['revision'],d['digest'],s['receipt_id'],s['source_digest'],s['company_id'],s['period_start'],s['period_end'],s['currency'],d['source_approved'],d['metric'],d['scope_reference'],d['formula'],d['unit'],d['reason'],False,d['note']]
    prefix = [csv_cell(x) for x in prefix]
    for key in ('value','numerator','denominator'):
        writer.writerow(prefix+['result',key,d[key],''])
    for r in d['source_lines']:
        writer.writerow(prefix+['verified_rc15',r['code'],r['amount'],csv_cell(s['receipt_id'])])
    for r in d['components']:
        writer.writerow(prefix+['calculated',r['code'],r['amount'],''])
    for r in d['inputs']:
        writer.writerow(prefix+['analyst_assertion',r['code'],r['amount'],csv_cell(r['reference'])])
    return Response('\ufeff'+buf.getvalue(),media_type='text/csv; charset=utf-8',headers={'Content-Disposition':f'attachment; filename="DIAVIFIN_{d["metric"]}_workpaper.csv"','Cache-Control':'no-store'})
