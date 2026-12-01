"""Explicit commercial CSV intake. No inferred invoices, FX, posting or allocation."""
from decimal import Decimal
import re

from . import accounting_ledger as ledger
from .business_cycle import INV, LINE, DUE, PAY, PARTY, analyze, invoice_amounts, MAX
from .bank_controls import day

INVOICE_HEADER = ('direction', 'party_code', 'invoice_number', 'invoice_date', 'due_date',
                  'invoice_total', 'line_number', 'label', 'quantity', 'unit_price',
                  'discount_rate', 'tax_rate', 'account_code')
PAYMENT_HEADER = ('payment_reference', 'party_code', 'direction', 'payment_date',
                  'method', 'treasury_code', 'amount', 'cheque_number')
CASH = 'treasury.cash_account'
BANK = 'treasury.bank_account'


def plan_commercial(records, cid, request, company, fy, year_start, year_end):
    # Import shared validators lazily: the API owns CSV parsing and receipts.
    from .import_center import parse_csv, money, text, by_code, fmt, fail
    if any((request.bank_account_id, request.start_date, request.end_date,
            request.opening_balance, request.closing_balance)):
        fail('Parametres bancaires reserves aux releves.')
    period = ledger.row(ledger.PERIOD, records, request.period_id, cid, fy['id'])
    pv = period['values']
    currency = ledger.val(company, 'currency_code')
    if not re.fullmatch('[A-Z]{3}', str(currency)):
        fail('Devise de base invalide.')
    ps, pe = day(pv.get('start_date')), day(pv.get('end_date'))
    if (pv.get('fiscal_year_id') != fy['id'] or ledger.truth(pv.get('closed'))
            or not year_start <= ps <= pe <= year_end):
        fail('Periode invalide ou cloturee.', 409)
    closed = [(day(ledger.val(r, 'start_date')), day(ledger.val(r, 'end_date')))
              for f, r in records.values() if f == ledger.PERIOD and r.get('company') == cid
              and r.get('year') == fy['id'] and ledger.active(r) and ledger.truth(ledger.val(r, 'closed'))]

    def operation_date(value):
        dt = day(value)
        if not ps <= dt <= pe or any(s <= dt <= e for s, e in closed):
            fail('Date hors periode ouverte.', 409)
        return dt

    def party(code, customer):
        r = by_code(records, PARTY, cid, text(code, 80))
        if r.get('year') not in (None, '') or not ledger.truth(ledger.val(r, 'is_customer' if customer else 'is_supplier')):
            fail('Qualite du tiers incompatible avec le sens de la piece.')
        return r

    planned = []

    def add(line, form, values, **extra):
        planned.append(dict(source_line=line, form=form, values=values, action='create', existing_id=None, **extra))

    if request.kind == 'invoices':
        groups = {}
        existing = {(ledger.val(r, 'direction'), ledger.val(r, 'party_id'),
                     str(ledger.val(r, 'invoice_number') or '').strip().casefold())
                    for f, r in records.values() if f == INV and r.get('company') == cid}
        for line, v in parse_csv(request.csv_text, INVOICE_HEADER):
            direction = v['direction']
            if direction not in ('sale', 'purchase'):
                fail(f'Sens de facture invalide, ligne {line}.')
            p = party(v['party_code'], direction == 'sale')
            number = text(v['invoice_number'], 120)
            key = (direction, p['id'], number.casefold())
            if key in existing:
                fail(f'Facture deja presente : {number}.', 409)
            dt = operation_date(v['invoice_date'])
            due = day(v['due_date'])
            if due < dt:
                fail('Echeance anterieure a la facture.')
            total = money(v['invoice_total'])
            if total <= 0:
                fail('TTC strictement positif requis.')
            header = dict(party_id=p['id'], period_id=period['id'], direction=direction,
                          invoice_kind='invoice', invoice_number=number, invoice_date=v['invoice_date'],
                          due_date=v['due_date'], currency_code=currency, fx_rate_to_base='1', source_type='import')
            group = groups.setdefault(key, dict(header=header, total=total, lines=[], numbers=set(), source=line, gross=Decimal(0)))
            if group['header'] != header or group['total'] != total:
                fail(f'En-tete divergent pour la facture {number}.')
            if not re.fullmatch(r'[1-9]\d{0,8}', v['line_number']):
                fail('Numero de ligne entier positif requis.')
            num = int(v['line_number'])
            if num in group['numbers']:
                fail(f'Ligne de facture dupliquee : {number}/{num}.')
            group['numbers'].add(num)
            qty, price, disc, tax = (money(v[k]) for k in ('quantity', 'unit_price', 'discount_rate', 'tax_rate'))
            if qty <= 0 or disc > 1 or tax > 1:
                fail('Quantite positive; remise et TVA sous forme de taux entre 0 et 1.')
            net, vat, gross = invoice_amounts(qty, price, disc, tax)
            if gross > MAX:
                fail('Montant de ligne hors limites.')
            values = dict(line_number=num, label=text(v['label'], 250), quantity=fmt(qty),
                          unit_price=fmt(price), discount_rate=fmt(disc), tax_rate=fmt(tax), source_type='import')
            if v['account_code']:
                account = by_code(records, ledger.ACCOUNT, cid, text(v['account_code'], 16))
                if str(ledger.val(account, 'active')).lower() in ('false', '0') or account.get('year') not in (None, ''):
                    fail('Compte de ligne inactif ou annuel.')
                values['account_id'] = account['id']
            group['gross'] += gross
            group['lines'].append((line, values, gross))
        for index, g in enumerate(groups.values(), 1):
            if g['gross'] != g['total']:
                fail(f"TTC calcule different du TTC source : {g['header']['invoice_number']}.")
            key = f'invoice-{index}'
            add(g['source'], INV, g['header'], local_key=key, display_total=fmt(g['total']))
            for line, v, gross in g['lines']:
                add(line, LINE, v, parent_key=key, display_total=fmt(gross))
            add(g['source'], DUE, dict(sequence_no=1, due_date=g['header']['due_date'], amount=fmt(g['total']), source_type='import'), parent_key=key)
    else:
        used = {str(ledger.val(r, 'payment_reference') or '').strip().casefold()
                for f, r in records.values() if f == PAY and r.get('company') == cid}
        for line, v in parse_csv(request.csv_text, PAYMENT_HEADER):
            ref = text(v['payment_reference'], 120)
            if ref.casefold() in used:
                fail(f'Reference de reglement deja utilisee : {ref}.', 409)
            used.add(ref.casefold())
            direction, method = v['direction'], v['method']
            if direction not in ('incoming', 'outgoing') or method not in ('cheque', 'transfer', 'cash', 'card', 'other'):
                fail('Sens ou moyen de reglement invalide.')
            p = party(v['party_code'], direction == 'incoming')
            operation_date(v['payment_date'])
            form = CASH if method == 'cash' else BANK
            account = by_code(records, form, cid, text(v['treasury_code'], 80))
            if (ledger.val(account, 'currency_code') != currency or account.get('year') not in (None, '')
                    or str(ledger.val(account, 'active')).lower() in ('false', '0')):
                fail('Compte de tresorerie inactif ou devise incompatible.')
            amount = money(v['amount'])
            if amount <= 0:
                fail('Montant de reglement strictement positif.')
            cheque = text(v['cheque_number'], 80, optional=True)
            if (method == 'cheque') != bool(cheque):
                fail('Numero de cheque obligatoire et reserve aux cheques.')
            values = dict(party_id=p['id'], period_id=period['id'], direction=direction,
                          method=method, payment_date=v['payment_date'], payment_reference=ref,
                          currency_code=currency, fx_rate_to_base='1', amount=fmt(amount),
                          payment_state='pending', source_type='import')
            values['cash_account_id' if form == CASH else 'bank_account_id'] = account['id']
            if cheque:
                values['cheque_number'] = cheque
            add(line, PAY, values)
    return planned, None


def validate_created(records, created):
    """Run the existing commercial analyzer on prospective real IDs before commit."""
    from .import_center import fail
    result, _, _ = analyze(records)
    ids = set(created)
    issues = [i for i in result['issues'] if i['record_id'] in ids]
    if issues:
        fail('Controle commercial : ' + issues[0]['message'])
