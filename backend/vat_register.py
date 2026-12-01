"""V4 RC6: revision-bound documentary register, derived from existing invoices.
No tax eligibility inference, automatic posting, duplicate fiscal storage or filing.
"""
from collections import defaultdict, Counter
from decimal import Decimal
import csv
import io
import json
from typing import Literal

from fastapi import APIRouter, Depends
from fastapi.responses import Response
from pydantic import Field, StrictInt

from . import accounting_reference as ref, accounting_ledger as ledger
from . import business_cycle as cycle, collaboration as c, import_center as imports
from .bi_portfolio import csv_cell

router = APIRouter(prefix='/api/collab', tags=['vat-register'])
NOTE = ('Registre documentaire par date de facture, distinct de la TVA exigible ou deductible. '
        'Brouillons separes des pieces approuvees et coherentes ; avoirs signes negativement. '
        'Aucun taux legal, droit a deduction, regime ni solde fiscal presume. '
        'Les montants exclus ne sont pas remplaces par zero.')


class Request(ref.Strict):
    revision: StrictInt = Field(ge=0, le=2147483646)
    year_id: str = Field(min_length=1, max_length=128)
    start: str = Field(pattern=r'^\d{4}-\d{2}-\d{2}$')
    end: str = Field(pattern=r'^\d{4}-\d{2}-\d{2}$')


class Export(Request):
    expected_digest: str = Field(pattern=r'^[0-9a-f]{64}$')
    dataset: Literal['documents', 'lines', 'issues', 'json'] = 'documents'


def report(records, cid, q):
    if len(records) > 50000:
        ref.fail('Dossier trop volumineux pour le registre documentaire.', 413)
    # All joins stay inside the company even when called from other services.
    records = {rid: (form, row) for rid, (form, row) in records.items()
               if (rid == cid if form == ledger.COMPANY else row.get('company') == cid)}
    fy = ledger.row(ledger.FY, records, q.year_id, cid)
    start, end = cycle.iso(q.start), cycle.iso(q.end)
    ys, ye = (cycle.iso(ledger.val(fy, k)) for k in ('start_date', 'end_date'))
    if not all((start, end, ys, ye)) or not ys <= start <= end <= ye:
        ref.fail('Periode documentaire hors exercice ou invalide.')
    if ledger.val(ledger.row(ledger.COMPANY, records, cid, cid), 'currency_code') != 'MAD':
        ref.fail('Ce registre documentaire de recette requiert une devise de base MAD.')
    # Reuse the commercial analyzer and the original import receipts. No second register.
    source, _, active = cycle.analyze(records, end)
    receipts = imports.verify_receipts(records)
    provenance = {rid: (batch, receipt['source_reference'])
                  for batch, receipt in receipts.items() if receipt['kind'] == 'invoices'
                  for rid, item in receipt['created'].items() if item['form'] == cycle.INV}
    children = defaultdict(list)
    issues = []
    def issue(code, rid, message):
        issues.append({'code': code, 'record_id': rid, 'message': message})
    for rid, (form, row) in active.items():
        if form != cycle.LINE or row.get('year') != q.year_id:
            continue
        parent = active.get(cycle.sid(ledger.val(row, 'invoice_id')))
        if not parent or parent[0] != cycle.INV or parent[1].get('year') != q.year_id:
            issue('ORPHAN_LINE', rid, 'Ligne sans facture active du meme exercice.')
        else:
            children[parent[1]['id']].append(row)
    problems = defaultdict(list)
    for item in source['issues']:
        problems[item['record_id']].append(item)
    docs, lines = [], []
    totals = defaultdict(lambda: {'documents': 0, 'net': cycle.ZERO, 'vat': cycle.ZERO, 'gross': cycle.ZERO})
    for inv in sorted(source['invoices'], key=lambda x: (x['date'] or '', x['id'])):
        iid = inv['id']
        raw = records[iid][1]
        if raw.get('year') != q.year_id or (inv['date'] and not q.start <= inv['date'] <= q.end):
            continue
        related = children[iid]
        errors = problems[iid] + [x for child in related for x in problems[child['id']]]
        if inv['status'] in ('rejected', 'cancelled'):
            state = 'EXCLUDED'
        elif (errors or any(r['status'] in ('rejected', 'cancelled') for r in related) or not inv['date'] or inv['currency'] != 'MAD' or inv['kind'] not in ('invoice', 'credit_note')
              or inv['direction'] not in ('sale', 'purchase') or any(inv[k] is None for k in ('net', 'tax', 'gross'))):
            state = 'BLOCKED'
        elif inv['eligible']:
            state = 'APPROVED_DOCUMENT'
        elif inv['status'] in ('draft', 'submitted', 'reviewed') or any(r['status'] != 'approved' for r in related):
            state = 'PENDING_DOCUMENT'
        else:
            state = 'BLOCKED'
        if state == 'BLOCKED':
            issue('DOCUMENT_BLOCKED', iid, 'Piece incoherente ou non eligible au registre documentaire MAD.')
            issues.extend(errors)
        include = state in ('APPROVED_DOCUMENT', 'PENDING_DOCUMENT')
        sign = -1 if inv['kind'] == 'credit_note' else 1
        amounts = {k: cycle.fmt(Decimal(inv[src]) * sign) if include else None
                   for k, src in (('net', 'net'), ('vat', 'tax'), ('gross', 'gross'))}
        batch, reference = provenance.get(iid, (None, None))
        doc = dict(invoice_id=iid, number=inv['number'], date=inv['date'], direction=inv['direction'],
                   kind=inv['kind'], party_id=inv['party_id'], party=inv['party'], currency=inv['currency'],
                   status=inv['status'], control=state, **amounts, source_batch_id=batch,
                   source_reference=reference, line_count=len(related))
        docs.append(doc)
        if not include:
            continue
        total = totals[(inv['direction'], state)]
        total['documents'] += 1
        for k, v in amounts.items():
            total[k] += Decimal(v)
        for row in sorted(related, key=lambda r: r['id']):
            values = row['values']
            qty, price, discount, rate = (cycle.d(values.get(k)) for k in ('quantity', 'unit_price', 'discount_rate', 'tax_rate'))
            if any(v is None for v in (qty, price, discount, rate)):
                ref.fail('Ligne documentaire incoherente : actualiser la piece.', 409)
            net, vat, gross = cycle.invoice_amounts(qty, price, discount, rate)
            lines.append(dict(invoice_id=iid, line_id=row['id'], number=inv['number'], date=inv['date'],
                              direction=inv['direction'], control=state, label=cycle.sid(values.get('label')),
                              rate=cycle.fmt(rate), net=cycle.fmt(net*sign), vat=cycle.fmt(vat*sign), gross=cycle.fmt(gross*sign)))
    if len(lines) > 10000 or len(docs) > 5000:
        ref.fail('Registre trop volumineux : reduire la periode.', 413)
    result = dict(engine='diavifin.vat-register.v4rc6', company_id=cid, year_id=q.year_id,
                  start=q.start, end=q.end, revision=q.revision, currency='MAD', documents=docs, lines=lines,
                  totals=[dict(direction=direction, control=state, documents=values['documents'],
                               **{k: cycle.fmt(values[k]) for k in ('net', 'vat', 'gross')})
                          for (direction, state), values in sorted(totals.items())],
                  counts=dict(Counter(x['control'] for x in docs)),
                  issues=sorted(issues, key=lambda x: (x['record_id'], x['code'], x['message'])),
                  tax_return_eligible=False, legal_applicability_verified=False, note=NOTE)
    result['sha256'] = ref.digest(result)
    return result


def current(wid, q, user):
    with c.engine().begin() as conn:
        sp, _ = c.indexed_read(conn, wid, user)
        if sp['revision'] != q.revision:
            ref.fail('Dossier modifie : actualiser le registre TVA.', 409)
        return report(c.record_map(json.loads(sp['state'])), sp['company_id'], q)


@router.post('/workspaces/{wid}/accounting-reference/vat-register', dependencies=[Depends(c.write_guard)])
def register(wid: str, q: Request, user=Depends(c.require_user)):
    return current(wid, q, user)


FIELDS = {
    'documents': 'invoice_id number date direction kind party_id party currency status control net vat gross source_batch_id source_reference line_count'.split(),
    'lines': 'invoice_id line_id number date direction control label rate net vat gross'.split(),
    'issues': 'code record_id message'.split(),
}


@router.post('/workspaces/{wid}/accounting-reference/vat-register-export', dependencies=[Depends(c.write_guard)])
def export(wid: str, q: Export, user=Depends(c.require_user)):
    result = current(wid, q, user)
    if q.expected_digest != result['sha256']:
        ref.fail('Empreinte obsolete : actualiser le registre TVA.', 409)
    if q.dataset == 'json':
        return result
    meta = 'company_id year_id start end revision sha256 tax_return_eligible'.split()
    fields = FIELDS[q.dataset]
    buf = io.StringIO(newline='')
    writer = csv.writer(buf, delimiter=';', lineterminator='\r\n', quoting=csv.QUOTE_ALL)
    writer.writerow(meta + fields)
    for row in result[q.dataset]:
        writer.writerow([csv_cell(result[k]) for k in meta] +
                        [row[k] if k in ('net', 'vat', 'gross', 'rate', 'line_count') else csv_cell(row[k]) for k in fields])
    return Response('\ufeff' + buf.getvalue(), media_type='text/csv; charset=utf-8',
                    headers={'Content-Disposition': f'attachment; filename="DIAVIFIN_TVA_registre_{q.dataset}.csv"',
                             'Cache-Control': 'no-store'})
