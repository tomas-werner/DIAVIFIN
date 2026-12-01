"""Explicit CSV intake of asset cards and documentary movements.

The existing asset register owns the schedule and the approval/ledger proposal
workflow. This adapter never creates depreciation postings or infers a disposal.
"""
from collections import Counter
import re

from . import accounting_ledger as ledger
from . import asset_register as assets
from .bank_controls import day

ASSET = assets.ASSET
MOVEMENT = assets.MOVEMENT
ASSET_HEADER = ('asset_code', 'name', 'category', 'account_code', 'supplier_code',
                'acquisition_date', 'commissioning_date', 'acquisition_cost',
                'residual_value', 'useful_life_months', 'depreciation_method',
                'opening_accumulated_depreciation', 'opening_impairment')
MOVEMENT_HEADER = ('asset_code', 'movement_date', 'movement_type', 'amount',
                   'sale_proceeds', 'reason')


def plan_assets(records, cid, request, fy, year_start, year_end):
    from .import_center import parse_csv, text, by_code, fmt, fail
    if any((request.bank_account_id, request.start_date, request.end_date,
            request.opening_balance, request.closing_balance)):
        fail('Parametres bancaires reserves aux releves.')
    planned = []

    def add(line, form, values):
        planned.append(dict(source_line=line, form=form, values=values,
                            action='create', existing_id=None))

    def asset_code(value):
        return text(value, 80)

    def monetary(value):
        # Explicit cent precision, consistent with the existing depreciation engine.
        from .import_center import money
        return ledger.amount(fmt(money(value)))

    if request.kind == 'assets':
        if request.period_id:
            fail('Le registre permanent des immobilisations ne depend pas d une periode.')
        used = {str(ledger.val(r, 'asset_code') or '').strip().casefold()
                for f, r in records.values() if f == ASSET and r.get('company') == cid}
        for line, v in parse_csv(request.csv_text, ASSET_HEADER):
            code = asset_code(v['asset_code'])
            if code.casefold() in used:
                fail(f'Code immobilisation deja utilise : {code}.', 409)
            used.add(code.casefold())
            account = by_code(records, ledger.ACCOUNT, cid, text(v['account_code'], 16))
            if account.get('year') not in ('', None):
                fail('Compte permanent requis.')
            supplier = None
            if v['supplier_code']:
                supplier = by_code(records, 'operations.party', cid, text(v['supplier_code'], 80))
                if supplier.get('year') not in ('', None) or not ledger.truth(ledger.val(supplier, 'is_supplier')):
                    fail('Fournisseur permanent explicite requis.')
            acquisition, commissioning = day(v['acquisition_date']), day(v['commissioning_date'])
            if not acquisition <= commissioning <= year_end:
                fail('Dates acquisition / mise en service incoherentes ou apres exercice.')
            cost, residual, opening, impairment = (monetary(v[k]) for k in (
                'acquisition_cost', 'residual_value', 'opening_accumulated_depreciation', 'opening_impairment'))
            if cost <= 0 or residual > cost or opening > cost - residual or opening + impairment > cost:
                fail('Cout, valeur residuelle ou amortissements d ouverture incoherents.')
            if not re.fullmatch(r'[1-9][0-9]{0,2}', v['useful_life_months']):
                fail('Duree de vie entiere positive requise.')
            if v['depreciation_method'] != 'linear_monthly':
                fail('Cette recette accepte uniquement la methode linear_monthly.')
            values = dict(asset_code=code, name=text(v['name'], 160), category=text(v['category'], 160),
                          account_id=account['id'], acquisition_date=v['acquisition_date'],
                          commissioning_date=v['commissioning_date'], acquisition_cost=fmt(cost),
                          residual_value=fmt(residual), useful_life_months=int(v['useful_life_months']),
                          depreciation_method=v['depreciation_method'],
                          opening_accumulated_depreciation=fmt(opening), opening_impairment=fmt(impairment),
                          source_type='import')
            if supplier:
                values['supplier_id'] = supplier['id']
            # Reuse the register's account / schedule checks rather than duplicating them.
            candidate = dict(id='preview', company=cid, year='', values=values, status='draft')
            summary, _ = assets.inspect_asset(records, cid, candidate, [], with_schedule=False)
            if summary['issues']:
                fail(f'Immobilisation {code} : ' + '; '.join(summary['issues']))
            add(line, ASSET, values)
    else:
        period = ledger.row(ledger.PERIOD, records, request.period_id, cid, fy['id'])
        ps, pe = day(ledger.val(period, 'start_date')), day(ledger.val(period, 'end_date'))
        if (ledger.val(period, 'fiscal_year_id') != fy['id'] or ledger.truth(ledger.val(period, 'closed'))
                or not year_start <= ps <= pe <= year_end):
            fail('Periode invalide ou cloturee.', 409)
        closed = [(day(ledger.val(r, 'start_date')), day(ledger.val(r, 'end_date')))
                  for f, r in records.values() if f == ledger.PERIOD and r.get('company') == cid
                  and r.get('year') == fy['id'] and ledger.active(r) and ledger.truth(ledger.val(r, 'closed'))]
        index = {}
        for f, r in records.values():
            if f == ASSET and r.get('company') == cid:
                index.setdefault(str(ledger.val(r, 'asset_code') or '').strip().casefold(), []).append(r)
        def identity(v):
            # Ignore the free-text reason: cosmetic changes must not bypass replay checks.
            return (v.get('asset_id'), v.get('movement_date'), v.get('movement_type'),
                    ledger.d(v.get('amount')))
        used = {identity(r['values']) for f, r in records.values()
                if f == MOVEMENT and r.get('company') == cid}
        for line, v in parse_csv(request.csv_text, MOVEMENT_HEADER):
            code = asset_code(v['asset_code'])
            candidates = index.get(code.casefold(), [])
            if (len(candidates) != 1 or not ledger.active(candidates[0])
                    or ledger.val(candidates[0], 'asset_code') != code
                    or candidates[0].get('year') not in ('', None)
                    or candidates[0]['status'] != 'approved'):
                fail(f'Immobilisation approuvee et unique requise : {code}.')
            asset = candidates[0]
            dt = day(v['movement_date'])
            if not ps <= dt <= pe or any(s <= dt <= e for s, e in closed):
                fail('Date hors periode ouverte.', 409)
            if dt < day(ledger.val(asset, 'acquisition_date')):
                fail('Mouvement anterieur a acquisition.')
            kind = v['movement_type']
            if kind not in ('addition', 'depreciation', 'impairment', 'reversal', 'disposal'):
                fail('Type de mouvement inconnu.')
            amount = monetary(v['amount'])
            if amount <= 0:
                fail('Montant strictement positif requis.')
            values = dict(asset_id=asset['id'], period_id=period['id'], movement_date=v['movement_date'],
                          movement_type=kind, amount=fmt(amount), reason=text(v['reason'], 2000), source_type='import')
            if kind == 'disposal':
                values['sale_proceeds'] = fmt(monetary(v['sale_proceeds']))
            elif v['sale_proceeds']:
                fail('Prix de cession reserve aux mouvements disposal.')
            key = identity(values)
            if key in used:
                fail('Mouvement identique deja present : rapprochement manuel requis.', 409)
            used.add(key)
            add(line, MOVEMENT, values)
    return planned, None


def validate_created(records, created, cid):
    """Re-read the actual candidate records before transactional commit."""
    movement_ids = {rid for rid, item in created.items() if item['form'] == MOVEMENT}
    if movement_ids:
        for item in assets.movement_review(records, cid):
            if item['id'] in movement_ids and set(item['issues']) - {'Mouvement non approuvé'}:
                ledger.fail('Mouvement importe incoherent.')
    codes = Counter(str(ledger.val(r, 'asset_code') or '').strip().casefold()
                    for f, r in records.values() if f == ASSET and r.get('company') == cid)
    for rid, item in created.items():
        if item['form'] == ASSET:
            r = records[rid][1]
            summary, _ = assets.inspect_asset(records, cid, r, [],
                duplicates=codes[str(ledger.val(r, 'asset_code')).casefold()] > 1, with_schedule=False)
            if summary['issues']:
                ledger.fail('Fiche immobilisation importee incoherente.')
