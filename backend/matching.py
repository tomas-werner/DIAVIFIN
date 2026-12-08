"""V4: conservative, revision-bound proposals; never auto-post or clear payments.

Use the existing workspace transaction and validators. A unique candidate is
only a proposal, not evidence of settlement. Existing active allocations
reserve their endpoints in exact mode; optional partial mode allows only
valid approved allocations at or before the cutoff.
"""
from collections import defaultdict
from datetime import datetime, timezone
from decimal import Decimal
import hashlib
import json
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt

from . import accounting_ledger as ledger
from . import annual_close
from . import business_cycle as cycle
from . import collaboration as c

router = APIRouter(prefix='/api/collab', tags=['matching'])
RECON = 'treasury.reconciliation'
TX = 'treasury.bank_transaction'
ST = 'treasury.bank_statement'
BANK = 'treasury.bank_account'
ZERO = Decimal(0)
MAX_RECORDS = 20000
MAX_COMMIT = 100


def ref(records, rid, code, cid, year=None):
    pair = records.get(cycle.sid(rid))
    if pair and pair[0] == code and pair[1].get('company') == cid:
        row = pair[1]
        if not row.get('deleted') and (year is None or row.get('year') == year):
            return row
    return None


def val(row, key):
    return row['values'].get(key)


def exact(value):
    # Whitespace at the edges is not significant, but case and leading zeros are.
    return value.strip() if isinstance(value, str) else ''


def signed(row, bank=False):
    debit, credit = (cycle.d(val(row, key), ZERO) for key in ('debit', 'credit'))
    if debit is None or credit is None or min(debit, credit) < 0 or (debit > 0) == (credit > 0):
        return None
    return credit - debit if bank else debit - credit


def open_on(records, cid, year, day, closed_periods=None):
    fy = ref(records, year, ledger.FY, cid)
    if not fy or cycle.truth(val(fy, 'closed')):
        return False
    start, end = cycle.iso(val(fy, 'start_date')), cycle.iso(val(fy, 'end_date'))
    if not start or not end or not start <= day <= end:
        return False
    if closed_periods is None:
        closed_periods = [(cycle.iso(val(r, 'start_date')), cycle.iso(val(r, 'end_date'))) for code, r in records.values()
                          if code == ledger.PERIOD and not r.get('deleted') and r.get('company') == cid and r.get('year') == year and cycle.truth(val(r, 'closed'))]
    return not any(a is None or b is None or a <= day <= b for a, b in closed_periods)


def proposal(kind, left, right, year, day, amount, currency, left_label, right_label, evidence, due=None):
    # Stable only within a specific current snapshot. Server never trusts IDs/amounts from client.
    data = dict(kind=kind, left_id=left, right_id=right, year_id=year, date=str(day),
                amount=cycle.fmt(amount), currency=currency, left_label=left_label,
                right_label=right_label, evidence=evidence, due_id=due)
    data['id'] = hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    return data


def pair_unique(left, right, predicate, build):
    """Group equality joins, not quadratic candidate scans. Never resolve ties.

    A key with multiple possible records is treated as ambiguous even if a date
    could narrow it. Multiple evidence keys for the same pair are deduplicated.
    A candidate with any ambiguous key is withheld completely.
    """
    blocked_l, blocked_r, pairs = set(), set(), {}
    ambiguity = 0
    for key in left.keys() & right.keys():
        ls, rs = left[key], right[key]
        if len(ls) != 1 or len(rs) != 1:
            ambiguity += 1
            blocked_l.update(x['id'] for x in ls)
            blocked_r.update(x['id'] for x in rs)
            continue
        a, b = ls[0], rs[0]
        if predicate(a, b):
            pair = (a['id'], b['id'])
            # Deterministic strongest evidence when both references match.
            evidence = key[-1] if isinstance(key[-1], str) else ''
            if pair not in pairs or evidence < pairs[pair][2]:
                pairs[pair] = (a, b, evidence)
    by_l, by_r = defaultdict(set), defaultdict(set)
    for a, b in pairs:
        by_l[a].add(b)
        by_r[b].add(a)
    result = []
    for (a, b), (lr, rr, evidence) in pairs.items():
        if a in blocked_l or b in blocked_r or len(by_l[a]) != 1 or len(by_r[b]) != 1:
            ambiguity += 1
            continue
        result.append(build(lr, rr, evidence))
    return result, ambiguity


def partial_allocations(records, cid, day, commercial, exact_matches, is_open):
    """One invoice per context, all eligible effective payments fit its remainder.

    Never split a payment, select subsets to solve an overpayment, or guess which
    of several invoices is intended. Existing approved allocations are consumed
    only when valid and dated on/before cutoff; every other reservation blocks.
    Exact mode is unchanged. No overlap with its candidates is allowed.
    """
    blocked = {rid for a in commercial['allocations']
               if not a['valid'] or a['status'] != 'approved' or not a['date'] or cycle.iso(a['date']) > day
               for rid in (a['invoice_id'], a['source_id'])}
    used = {rid for a in exact_matches for rid in (a['left_id'], a['right_id'])}
    invoices, payments = defaultdict(list), defaultdict(list)
    for inv in commercial['invoices']:
        row = ref(records, inv['id'], cycle.INV, cid)
        if not row or inv['kind'] != 'invoice' or cycle.d(inv['open']) == ZERO:
            continue
        key = (row['year'], inv['party_id'], inv['direction'], inv['currency'])
        # Include open/uncertain invoices in the ambiguity check, even drafts.
        invoices[key].append(inv)
    for pay in commercial['payments']:
        row = ref(records, pay['id'], cycle.PAY, cid)
        if not row or pay['state'] != 'cleared' or cycle.d(pay['unallocated']) == ZERO:
            continue
        key = (row['year'], pay['party_id'], 'sale' if pay['direction']=='incoming' else 'purchase', pay['currency'])
        payments[key].append(pay)
    result, ambiguous = [], 0
    for key in sorted(invoices.keys() & payments.keys(), key=str):
        year, party, direction, currency = key
        invs, pays = invoices[key], payments[key]
        if any(x['id'] in used for x in invs+pays):
            continue
        if len(invs) != 1 or len(pays)>MAX_COMMIT:
            ambiguous += 1
            continue
        inv = invs[0]
        remaining = cycle.d(inv['open'])
        if (not party or not currency or direction not in ('sale','purchase') or not is_open(year)
                or not inv['eligible'] or not remaining or remaining <= ZERO
                or inv['id'] in blocked or len(inv['dues']) > 1
                or (inv['dues'] and cycle.d(inv['dues'][0]['open']) != remaining)):
            ambiguous += 1
            continue
        amounts = [cycle.d(pay['unallocated']) for pay in pays]
        references = [exact(pay['reference']) for pay in pays]
        if (not all(pay['eligible'] and pay['id'] not in blocked and cycle.iso(inv['date']) <= cycle.iso(pay['cleared_on']) <= day for pay in pays)
                or any(a is None or a <= ZERO for a in amounts)
                or not all(references) or len(set(references)) != len(references)
                or sum(amounts, ZERO) > remaining):
            ambiguous += 1
            continue
        for pay, amount in zip(pays, amounts):
            evidence = ('RC18 : facture unique; règlement effectif; reste disponible et références distinctes; '
                        + ('groupe de règlements' if len(pays)>1 else 'affectation du solde disponible'))
            result.append(proposal('allocation', inv['id'], pay['id'], year, day, amount, currency,
                                   inv['number']+' · '+inv['party'], pay['reference'], evidence,
                                   inv['dues'][0]['id'] if inv['dues'] else None))
    return result, ambiguous


def analyze(records, cid, day, include_partial=False):
    if len(records) > MAX_RECORDS:
        raise HTTPException(413, 'Dossier trop volumineux pour le rapprochement de recette.')
    records = {rid: (code, r) for rid, (code, r) in records.items() if not r.get('deleted')}
    company = records.get(cid)
    currency = val(company[1], 'currency_code') if company and company[0] == ledger.COMPANY else None
    sealed_years = {r.get('year') for code, r in records.values() if code == annual_close.BATCH and r.get('company') == cid and val(r, 'target_code') == annual_close.TARGET}
    closed = defaultdict(list)
    for code, r in records.values():
        if code == ledger.PERIOD and r.get('company') == cid and cycle.truth(val(r, 'closed')):
            closed[r.get('year')].append((cycle.iso(val(r, 'start_date')), cycle.iso(val(r, 'end_date'))))
    def is_open(year):
        return year not in sealed_years and open_on(records, cid, year, day, closed[year])
    commercial, _, _ = cycle.analyze(records, day)
    # Any allocation, even one outside the cutoff or invalid, blocks automatic full settlement.
    inv_reserved, pay_reserved, bank_reserved, book_reserved, bank_payment = set(), set(), set(), set(), set()
    for code, r in records.values():
        if code in (cycle.ALLOC, cycle.CREDIT):
            inv_reserved.add(cycle.sid(val(r, 'invoice_id')))
            if code == cycle.ALLOC:
                pay_reserved.add(cycle.sid(val(r, 'payment_id')))
        elif code == RECON:
            bank_reserved.add(cycle.sid(val(r, 'bank_transaction_id')))
            book_reserved.add(cycle.sid(val(r, 'journal_line_id')))
        elif code == cycle.PAY:
            bank_payment.add(cycle.sid(val(r, 'bank_transaction_id')))
    issues = {x['record_id'] for x in commercial['issues']}
    left, right = defaultdict(list), defaultdict(list)
    for inv in commercial['invoices']:
        r = ref(records, inv['id'], cycle.INV, cid)
        amount = cycle.d(inv['open'])
        if not r or not inv['eligible'] or inv['kind'] != 'invoice' or inv['id'] in inv_reserved or not amount or amount <= 0 or len(inv['dues']) > 1 or not is_open(r.get('year')):
            continue
        if inv['dues'] and cycle.d(inv['dues'][0]['open']) != amount:
            continue
        key = (r['year'], inv['party_id'], inv['direction'], inv['currency'], amount)
        left[key].append({**inv, 'year': r['year']})
    for pay in commercial['payments']:
        r = ref(records, pay['id'], cycle.PAY, cid)
        amount = cycle.d(pay['unallocated'])
        if not r or not pay['eligible'] or pay['id'] in pay_reserved or not amount or amount <= 0 or not is_open(r.get('year')):
            continue
        key = (r['year'], pay['party_id'], 'sale' if pay['direction'] == 'incoming' else 'purchase', pay['currency'], amount)
        right[key].append({**pay, 'year': r['year']})
    lettrage, amb_l = pair_unique(left, right,
        lambda a, b: cycle.iso(a['date']) <= cycle.iso(b['cleared_on']) <= day,
        lambda a, b, _: proposal('allocation', a['id'], b['id'], a['year'], day, cycle.d(a['open']), a['currency'], a['number']+' · '+a['party'], b['reference'] or b['id'], 'Tiers, devise, sens et montant entier exacts; pièces approuvées, règlement effectif', a['dues'][0]['id'] if a['dues'] else None))
    if include_partial:
        extra, ambiguous = partial_allocations(records, cid, day, commercial, lettrage, is_open)
        lettrage.extend(extra)
        amb_l += ambiguous
    # Approved statements and posted, controlled accounting lines only. Account, sign,
    # amount, year and explicit reference must all agree. No inferred label parsing.
    bank_rows, book_rows, cheque_rows, payment_rows = (defaultdict(list) for _ in range(4))
    bank_contexts = {}
    for rid, (code, r) in records.items():
        if code != TX or r.get('company') != cid or not cycle.approved(r):
            continue
        year, when, movement = r.get('year'), cycle.iso(val(r, 'operation_date')), signed(r, True)
        st = ref(records, val(r, 'statement_id'), ST, cid, year)
        account = ref(records, val(st, 'bank_account_id'), BANK, cid) if st else None
        start, end = (cycle.iso(val(st, k)) for k in ('start_date', 'end_date')) if st else (None, None)
        if not st or not cycle.approved(st) or not account or val(account, 'currency_code') != currency or not currency or not when or not start or not end or not start <= when <= end or when > day or not movement:
            continue
        bank_contexts[rid] = (account, r, when, movement)
        if rid not in bank_payment and exact(val(r, 'cheque_number')):
            key = (year, account['id'], movement, exact(val(r, 'cheque_number')))
            cheque_rows[key].append(r)
        if rid in bank_reserved or not is_open(year) or not ref(records, val(account, 'account_id'), ledger.ACCOUNT, cid):
            continue
        for field, tag in (('cheque_number', 'cheque'), ('bank_reference', 'reference')):
            number = exact(val(r, field))
            if number:
                bank_rows[(year, val(account, 'account_id'), movement, number, tag)].append(r)
    entries, lines = ledger.group(records)
    reversed_ids = {e.get('ledger_reversal_of') for e in entries.values() if cycle.approved(e)}
    for eid, entry in entries.items():
        year = entry.get('year')
        when = cycle.iso(val(entry, 'accounting_date'))
        if entry.get('company') != cid or not cycle.approved(entry) or not when or when > day or not is_open(year) or eid in reversed_ids or entry.get('ledger_reversal_of'):
            continue
        try:
            _, opening, _ = ledger.validate_entry(records, entry, lines[eid])
        except HTTPException:
            continue
        if opening:
            continue
        for r in lines[eid]:
            movement = signed(r)
            if r['id'] in book_reserved or not movement or val(r, 'foreign_currency_code') not in (None, '', currency):
                continue
            for field, tag in (('cheque_number', 'cheque'), ('payment_reference', 'reference')):
                number = exact(val(r, field))
                if number:
                    book_rows[(year, val(r, 'account_id'), movement, number, tag)].append(r)
    def bank_pair(a, b):
        bank_date = bank_contexts[a['id']][2]
        book_date = cycle.iso(val(entries[val(b, 'entry_id')], 'accounting_date'))
        # Refuse inconsistent explicit cheque numbers even when another reference agrees.
        ac, bc = exact(val(a, 'cheque_number')), exact(val(b, 'cheque_number'))
        return abs((bank_date-book_date).days) <= 7 and not (ac and bc and ac != bc)
    bank, amb_b = pair_unique(bank_rows, book_rows, bank_pair,
        lambda a, b, evidence: proposal('bank', a['id'], b['id'], a['year'], day, abs(bank_contexts[a['id']][3]), currency, str(val(a, 'operation_date'))+' · '+str(val(a, 'original_label')), str(val(entries[val(b, 'entry_id')], 'entry_number'))+' · '+str(val(b, 'label')), 'Référence '+evidence+' exacte; compte, montant et sens; dates ±7 jours'))
    # Cheque identification is evidence for a human, not a change to payment state.
    for pay in commercial['payments']:
        r = ref(records, pay['id'], cycle.PAY, cid)
        if not r or r['id'] in issues or val(r, 'method') != 'cheque' or pay['state'] not in ('pending', 'cleared') or val(r, 'bank_transaction_id') or not exact(val(r, 'cheque_number')) or pay['currency'] != currency:
            continue
        amount = cycle.d(pay['amount'])
        if not amount or amount <= 0 or not cycle.iso(pay['date']) or not ref(records, val(r, 'bank_account_id'), BANK, cid):
            continue
        movement = amount if pay['direction'] == 'incoming' else -amount
        key = (r['year'], val(r, 'bank_account_id'), movement, exact(val(r, 'cheque_number')))
        payment_rows[key].append(r)
    def cheque_pair(a, b):
        when = bank_contexts[a['id']][2]
        paid = cycle.iso(val(b, 'payment_date'))
        cleared = cycle.iso(val(b, 'cleared_on'))
        return 0 <= (when-paid).days <= 90 and (not cleared or cleared == when) and (not val(a, 'party_id') or val(a, 'party_id') == val(b, 'party_id'))
    cheques, amb_c = pair_unique(cheque_rows, payment_rows, cheque_pair,
        lambda a, b, _: proposal('cheque', a['id'], b['id'], a['year'], bank_contexts[a['id']][2], abs(bank_contexts[a['id']][3]), currency, exact(val(a, 'cheque_number'))+' · '+str(val(a, 'operation_date')), exact(val(b, 'payment_reference')) or b['id'], 'Numéro de chèque exact, montant, sens, compte et date; identification à contrôler'))
    items = sorted(lettrage + bank + cheques, key=lambda x: (x['kind'], x['left_id'], x['right_id']))
    return dict(items=items, counts={'allocation':len(lettrage), 'bank':len(bank), 'cheque':len(cheques)},
                ambiguous={'allocation':amb_l, 'bank':amb_b, 'cheque':amb_c}, as_of=str(day),
                include_partial=include_partial,
                note=('Propositions exactes et mode partiel/groupé sur facture unique. ' if include_partial else 'Propositions exactes et uniques uniquement. ')+'Les chèques ne sont pas modifiés. Les brouillons ne sont ni approuvés ni comptabilisés.')


class Commit(BaseModel):
    model_config = ConfigDict(extra='forbid')
    revision: StrictInt = Field(ge=0, le=2147483646)
    as_of: str = Field(min_length=10, max_length=10)
    ids: list[str] = Field(min_length=1, max_length=MAX_COMMIT)
    include_partial: StrictBool = False


def date_arg(value):
    day = cycle.iso(value)
    if not day:
        raise HTTPException(422, 'Date de rapprochement invalide.')
    return day


@router.get('/workspaces/{wid}/matching')
def preview(wid: str, as_of: str = Query(min_length=10, max_length=10), include_partial: bool = False, user=Depends(c.require_user)):
    day = date_arg(as_of)
    with c.engine().begin() as conn:
        sp, role = c.indexed_read(conn, wid, user)
        result = analyze(c.record_map(json.loads(sp['state'])), sp['company_id'], day, include_partial)
        result.update(revision=sp['revision'], label=sp['label'], can_create=role in ('editor','reviewer'))
        return result


@router.post('/workspaces/{wid}/matching/commit', dependencies=[Depends(c.write_guard)])
def commit(wid: str, body: Commit, user=Depends(c.require_user)):
    day = date_arg(body.as_of)
    if len(set(body.ids)) != len(body.ids) or any(len(i) != 64 or any(ch not in '0123456789abcdef' for ch in i) for i in body.ids):
        raise HTTPException(422, 'Sélection invalide ou dupliquée.')
    with c.engine().begin() as conn:
        sp, role = c.lock_workspace(conn, wid, user)
        if role not in ('editor', 'reviewer'):
            raise HTTPException(403, 'Lecture seule.')
        if body.revision != sp['revision']:
            raise HTTPException(409, 'Révision modifiée : recalculer les propositions.')
        state = json.loads(sp['state'])
        records = c.record_map(state)
        eligible = {x['id']: x for x in analyze(records, sp['company_id'], day, body.include_partial)['items'] if x['kind'] != 'cheque'}
        if not set(body.ids) <= eligible.keys():
            raise HTTPException(409, 'Proposition indisponible : recalculer.')
        stamp = datetime.now(timezone.utc).isoformat()
        created = []
        for pid in body.ids:
            p = eligible[pid]
            rid = str(uuid4())
            if p['kind'] == 'allocation':
                code = cycle.ALLOC
                values = dict(invoice_id=p['left_id'], payment_id=p['right_id'], invoice_due_id=p['due_id'], allocated_on=str(day), invoice_amount=p['amount'], payment_amount=p['amount'], source_type='matching_v4', comment='Proposition partielle/groupée RC18 confirmée par opérateur' if p['evidence'].startswith('RC18') else 'Proposition exacte RC4 confirmée par opérateur')
            else:
                code = RECON
                values = dict(bank_transaction_id=p['left_id'], journal_line_id=p['right_id'], matched_on=str(day), matched_amount_base=p['amount'], method='suggested', source_type='matching_v4', comment='Proposition exacte RC4 confirmée par opérateur')
            row = dict(id=rid, company=sp['company_id'], year=p['year_id'], values=values, status='draft', version=1, created=stamp, updated=stamp)
            if not open_on(records, sp['company_id'], p['year_id'], day):
                raise HTTPException(409, 'Exercice ou période fermé.')
            state['rows'].setdefault(code, []).append(row)
            created.append(dict(id=rid, form=code, proposal_id=pid, status='draft'))
        result = c.commit_workspace(conn, sp, role, user, state)
        return dict(revision=result['revision'], created=created, status='draft')
