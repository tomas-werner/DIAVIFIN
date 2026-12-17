"""V4 additive, server-side CSV imports into the existing pilot register.
Explicit source data only. No automatic posting, matching or overwrite.
Receipts are server-only and immutable. The RC2 receipt identity is retained.
"""
import csv
import io
import json
import re
from collections import Counter
from decimal import Decimal
from hashlib import sha256
from typing import Literal
from types import SimpleNamespace
from uuid import uuid4

from fastapi import APIRouter, Depends, Response, Request as HttpRequest
from pydantic import Field, StrictBool, StrictInt, StrictStr
from sqlalchemy import select

from . import accounting_ledger as ledger, collaboration as c
from .annual_close import locks
from .bank_controls import day
from .statement_builder import digest
from .write_access import enforce_special
from .commercial_import import INV, LINE, DUE, PAY, plan_commercial, validate_created
from . import asset_import
from . import source_formats as sources, scan_transcription as scans

PERMANENT_IMPORT_FORMS = {'accounting.account', 'operations.party', asset_import.ASSET}
PERIOD_IMPORT_KINDS = {'bank', 'invoices', 'payments', 'asset_movements'}
ASSET_IMPORT_KINDS = {'assets', 'asset_movements'}

router = APIRouter(prefix='/api/collab', tags=['import-center'])
ENGINE = 'diavifin.import-center.v4.rc2'
BATCH = 'imports.batch'
TARGET = 'integration.import_center.v4rc2'
PARTY = 'operations.party'
BANK = 'treasury.bank_account'
STATEMENT = 'treasury.bank_statement'
TRANSACTION = 'treasury.bank_transaction'
ACCOUNT_HEADER = ('code', 'name', 'account_class', 'nature', 'expected_side', 'auxiliary_type', 'active')
PARTY_HEADER = ('code', 'legal_name', 'is_customer', 'is_supplier', 'ice', 'account_code')
BANK_HEADER = ('operation_date', 'value_date', 'original_label', 'bank_reference', 'cheque_number', 'debit', 'credit', 'reported_balance', 'party_code')
MAX_ROWS = 2000
MAX_BYTES = 750000


class Preview(ledger.StrictModel):
    revision: StrictInt = Field(ge=0, le=2147483646)
    kind: Literal['accounts', 'sage_parties', 'parties', 'bank', 'invoices', 'payments', 'assets', 'asset_movements']
    year_id: StrictStr = Field(min_length=1, max_length=128)
    source_reference: StrictStr = Field(min_length=1, max_length=250)
    csv_text: StrictStr = Field(min_length=1, max_length=MAX_BYTES)
    period_id: StrictStr = Field(default='', max_length=128)
    bank_account_id: StrictStr = Field(default='', max_length=128)
    start_date: StrictStr = Field(default='', max_length=10)
    end_date: StrictStr = Field(default='', max_length=10)
    opening_balance: StrictStr = Field(default='', max_length=32)
    closing_balance: StrictStr = Field(default='', max_length=32)
    source_file: sources.SourceFile | None = None


class Commit(Preview):
    preview_sha256: StrictStr = Field(pattern=r'^[a-f0-9]{64}$')
    confirm_source: StrictBool


def fail(message, code=422):
    ledger.fail(message, code)


def money(value, signed=False, optional=False):
    if not value and optional:
        return None
    if not isinstance(value, str) or not re.fullmatch(r'-?\d{1,12}(?:[.,]\d{1,4})?', value):
        fail('Montant decimal invalide (sans separateur de milliers).')
    n = Decimal(value.replace(',', '.'))
    if (not signed and n < 0) or abs(n) > Decimal('900719925474.0991'):
        fail('Montant hors limites.')
    return n


def fmt(n):
    return format(n.quantize(Decimal('0.0001')), 'f') if n is not None else None


def text(value, limit, optional=False):
    if optional and value == '':
        return value
    if not ledger.text(value, limit):
        fail('Champ texte absent ou invalide.')
    return value


def boolean(value):
    if value not in ('0', '1'):
        fail('Les colonnes booleennes doivent contenir 0 ou 1.')
    return value == '1'


def parse_csv(raw, header):
    if len(raw.encode('utf-8')) > MAX_BYTES:
        fail('Fichier CSV trop volumineux.', 413)
    try:
        rows = csv.reader(io.StringIO(raw.removeprefix('\ufeff'), newline=''), delimiter=';', strict=True)
        if next(rows, None) != list(header):
            fail('Entete CSV exacte requise : ' + ';'.join(header))
        result = []
        for fields in rows:
            if not fields or not any(x.strip() for x in fields):
                continue
            if len(fields) != len(header):
                fail(f'Nombre de colonnes invalide, ligne CSV {rows.line_num}.')
            result.append((rows.line_num, dict(zip(header, (x.strip() for x in fields)))))
            if len(result) > MAX_ROWS:
                fail(f'Maximum {MAX_ROWS} lignes par lot.', 413)
        if not result:
            fail('Fichier sans donnees.')
        return result
    except csv.Error:
        fail('CSV invalide.')


def by_code(records, form, cid, code, allow_missing=False):
    # Include retired references to prevent silently creating duplicate identities.
    matches = [r for f, r in records.values() if f == form and r.get('company') == cid
               and str(ledger.val(r, 'code') or '').casefold() == code.casefold()]
    if not matches and allow_missing:
        return None
    if len(matches) != 1 or not ledger.active(matches[0]) or ledger.val(matches[0], 'code') != code:
        fail(f'Reference {form} absente, retiree ou ambigue : {code}.')
    return matches[0]


def context(records, cid, request):
    company = ledger.row(ledger.COMPANY, records, cid, cid)
    fy = ledger.row(ledger.FY, records, request.year_id, cid)
    start, end = day(ledger.val(fy, 'start_date')), day(ledger.val(fy, 'end_date'))
    if start > end or ledger.truth(ledger.val(fy, 'closed')) or locks(records, cid, fy['id']):
        fail('Exercice invalide ou verrouille.', 409)
    text(request.source_reference, 250)
    return company, fy, start, end


def ten_digit_code(value, line, field='Compte'):
    if not isinstance(value, str) or re.fullmatch(r'[0-9]{10}', value) is None:
        fail(f'{field} : exactement 10 chiffres requis, ligne {line}.')
    return value


def account_plan(records, cid, request):
    """Explicit, additive general-account import; no silent renumbering."""
    if any((request.period_id, request.bank_account_id, request.start_date,
            request.end_date, request.opening_balance, request.closing_balance)):
        fail('Les paramètres bancaires ne concernent pas le plan comptable.')
    planned, seen = [], set()
    for line, v in parse_csv(request.csv_text, ACCOUNT_HEADER):
        code = ten_digit_code(v['code'], line, 'Compte général')
        cls, nature = v['account_class'], v['nature']
        side, auxiliary = v['expected_side'] or None, v['auxiliary_type'] or None
        if code in seen:
            fail(f'Compte général dupliqué, ligne {line}.')
        seen.add(code)
        if cls != code[0] or cls not in '12345678' or nature not in ('asset','liability','equity','expense','income','other'):
            fail(f'Classe ou nature du compte incompatible, ligne {line}.')
        if side not in (None,'debit','credit','mixed') or auxiliary not in (None,'customer','supplier','other'):
            fail(f'Sens ou type auxiliaire invalide, ligne {line}.')
        values = dict(code=code, name=text(v['name'], 160), account_class=cls,
                      nature=nature, active=boolean(v['active']), source_type='import')
        if side:
            values['expected_side'] = side
        if auxiliary:
            values['auxiliary_type'] = auxiliary
        old = by_code(records, ledger.ACCOUNT, cid, code, allow_missing=True)
        if old:
            prior = old['values']
            current = {k: prior.get(k) for k in ('code','name','account_class','nature','expected_side','auxiliary_type')}
            current.update(active=ledger.truth(prior.get('active')))
            current['expected_side'] = current['expected_side'] or None
            current['auxiliary_type'] = current['auxiliary_type'] or None
            if current != {k: values.get(k) for k in current} or old.get('year') not in ('', None):
                fail(f'Compte général existant divergent, ligne {line}. Aucun écrasement automatique.', 409)
        planned.append(dict(source_line=line, form=ledger.ACCOUNT, values=values,
                            action='match' if old else 'create', existing_id=old['id'] if old else None))
    return planned, None


def party_plan(records, cid, request):
    if any((request.period_id, request.bank_account_id, request.start_date, request.end_date,
            request.opening_balance, request.closing_balance)):
        fail('Les parametres bancaires ne concernent pas le referentiel tiers.')
    planned = []
    seen = set()
    for line, v in parse_csv(request.csv_text, PARTY_HEADER):
        code = text(v['code'], 80)
        if request.kind == 'sage_parties':
            ten_digit_code(code, line, 'Compte tiers')
            ten_digit_code(v['account_code'], line, 'Compte général de rattachement')
            if v['ice'] and re.fullmatch(r'[0-9]{15}', v['ice']) is None:
                fail(f'ICE sur 15 chiffres requis, ligne {line}.')
        if code.casefold() in seen:
            fail(f'Code tiers duplique, ligne {line}.')
        seen.add(code.casefold())
        name = text(v['legal_name'], 250)
        customer, supplier = boolean(v['is_customer']), boolean(v['is_supplier'])
        if not customer and not supplier:
            fail(f'Au moins une qualite client/fournisseur est requise, ligne {line}.')
        ice = text(v['ice'], 40, optional=True)
        account = None
        if v['account_code']:
            account = by_code(records, ledger.ACCOUNT, cid, text(v['account_code'], 16))
            if str(ledger.val(account, 'active')).lower() in ('false', '0'):
                fail(f'Compte inactif, ligne {line}.')
            if request.kind == 'sage_parties' and (not ledger.truth(ledger.val(account, 'active')) or account.get('year') not in (None, '')):
                fail(f'Compte général actif et permanent requis, ligne {line}.')
        values = dict(code=code, legal_name=name, is_customer=customer, is_supplier=supplier,
                      ice=ice, source_type='import')
        if account:
            values['account_id'] = account['id']
        old = by_code(records, PARTY, cid, code, allow_missing=True)
        if old:
            prior = old['values']
            current = dict(code=prior.get('code'), legal_name=prior.get('legal_name'),
                           is_customer=ledger.truth(prior.get('is_customer')), is_supplier=ledger.truth(prior.get('is_supplier')),
                           ice=prior.get('ice') or '', account_id=prior.get('account_id') or None)
            expected = {k: values.get(k) for k in current}
            if current != expected or old.get('year') not in ('', None):
                fail(f'Tiers existant divergent : {code}. Aucune mise a jour automatique.', 409)
        planned.append(dict(source_line=line, form=PARTY, values=values,
                            action='match' if old else 'create', existing_id=old['id'] if old else None))
    return planned, None


def bank_plan(records, cid, request, company, fy, year_start, year_end):
    bank = ledger.row(BANK, records, request.bank_account_id, cid)
    period = ledger.row(ledger.PERIOD, records, request.period_id, cid, fy['id'])
    pv = period['values']
    currency = ledger.val(company, 'currency_code')
    if (not re.fullmatch('[A-Z]{3}', str(currency)) or ledger.val(bank, 'currency_code') != currency
            or bank.get('year') not in (None, '') or str(ledger.val(bank, 'active')).lower() in ('false', '0')):
        fail('Compte bancaire actif dans la devise de base requis.')
    if ledger.val(bank, 'account_id'):
        ledger.row(ledger.ACCOUNT, records, ledger.val(bank, 'account_id'), cid)
    start, end = day(request.start_date), day(request.end_date)
    if (pv.get('fiscal_year_id') != fy['id'] or ledger.truth(pv.get('closed'))
            or not year_start <= day(pv.get('start_date')) <= start <= end <= day(pv.get('end_date')) <= year_end):
        fail('Releve hors periode ou exercice ouvert.')
    for form, r in records.values():
        if r.get('company') != cid:
            continue
        v = r['values']
        if form == ledger.PERIOD and r.get('year') == fy['id'] and ledger.active(r) and ledger.truth(v.get('closed')):
            if day(v.get('start_date')) <= end and day(v.get('end_date')) >= start:
                fail('Une periode cloturee chevauche le releve.', 409)
        if form == STATEMENT and v.get('bank_account_id') == bank['id']:
            # Even an archived prior statement needs an explicit correction, not a second import.
            if day(v.get('start_date')) <= end and day(v.get('end_date')) >= start:
                fail('Un releve existe deja sur cet intervalle bancaire.', 409)
            if v.get('statement_reference') == request.source_reference:
                fail('Reference de releve deja utilisee.', 409)
    opening, closing = money(request.opening_balance, signed=True), money(request.closing_balance, signed=True)
    running = opening
    prior = start
    planned = []
    for index, (line, v) in enumerate(parse_csv(request.csv_text, BANK_HEADER), 1):
        op = day(v['operation_date'])
        if not start <= op <= end or op < prior:
            fail(f'Date hors releve ou ordre chronologique invalide, ligne {line}.')
        prior = op
        if v['value_date']:
            day(v['value_date'])
        debit = money(v['debit'] or '0')
        credit = money(v['credit'] or '0')
        if (debit > 0) == (credit > 0):
            fail(f'Un seul debit ou credit positif requis, ligne {line}.')
        running += credit - debit
        reported = money(v['reported_balance'], signed=True, optional=True)
        if reported is not None and reported != running:
            fail(f'Solde intermediaire different, ligne {line}.')
        party = by_code(records, PARTY, cid, text(v['party_code'], 80)) if v['party_code'] else None
        if party and party.get('year') not in (None, ''):
            fail('Reference tiers annuelle incompatible.')
        values = dict(line_number=index, operation_date=v['operation_date'],
                      original_label=text(v['original_label'], 250),
                      debit=fmt(debit), credit=fmt(credit), source_type='import')
        for k, limit in (('value_date', 10), ('bank_reference', 120), ('cheque_number', 80)):
            if v[k]:
                values[k] = text(v[k], limit)
        if reported is not None:
            values['reported_balance'] = fmt(reported)
        if party:
            values['party_id'] = party['id']
        planned.append(dict(source_line=line, form=TRANSACTION, values=values, action='create', existing_id=None))
    if running != closing:
        fail('Solde final different : ouverture + credits - debits.')
    statement = dict(bank_account_id=bank['id'], period_id=period['id'], start_date=request.start_date,
                     end_date=request.end_date, opening_balance=fmt(opening), closing_balance=fmt(closing),
                     statement_reference=request.source_reference, source_type='import')
    return planned, statement


def plan(records, cid, request, source=None):
    company, fy, start, end = context(records, cid, request)
    source_hash = sha256(request.csv_text.encode('utf-8')).hexdigest()
    for m in verify_receipts(records).values():
        if m['kind'] != request.kind:
            continue
        if request.kind != 'bank':
            if m['source_sha256'] == source_hash:
                fail('Cette source a deja fait l objet d un import dans ce perimetre.', 409)
        elif m['context']['bank_account_id'] == request.bank_account_id:
            historic = m['context']
            if (m['source_sha256'] == source_hash or m['source_reference'] == request.source_reference
                    or day(historic['start_date']) <= day(request.end_date) and day(historic['end_date']) >= day(request.start_date)):
                fail('Un recu historique couvre deja cette source ou cet intervalle bancaire.', 409)
    if request.kind == 'accounts':
        rows, statement = account_plan(records, cid, request)
    elif request.kind in ('parties', 'sage_parties'):
        rows, statement = party_plan(records, cid, request)
    elif request.kind == 'bank':
        rows, statement = bank_plan(records, cid, request, company, fy, start, end)
    elif request.kind in ASSET_IMPORT_KINDS:
        rows, statement = asset_import.plan_assets(records, cid, request, fy, start, end)
    else:
        rows, statement = plan_commercial(records, cid, request, company, fy, start, end)
    from .account_code_policy import check_import_preview
    check_import_preview(records,cid,rows)
    counts = dict(Counter(r['action'] for r in rows))
    result = dict(kind=request.kind, company_id=cid, year_id=fy['id'], revision=request.revision,
                  source_sha256=source_hash, source_reference=request.source_reference,
                  counts={'create': counts.get('create', 0), 'match': counts.get('match', 0)},
                  rows=rows, statement=statement, eligible=counts.get('create', 0) > 0)
    if source is not None:
        result['source_file'] = source
    result['preview_sha256'] = digest(result)
    return result


def marker(row):
    if ledger.val(row, 'target_code') == TARGET:
        return True
    try:
        raw = ledger.val(row, 'mapping')
        m = json.loads(raw) if isinstance(raw, str) else raw
        return isinstance(m, dict) and m.get('engine') == ENGINE
    except (ValueError, TypeError):
        return False


def verify_receipts(records):
    receipts = {}
    used = set()
    try:
        for rid, (form, row) in records.items():
            if form != BATCH or not marker(row):
                continue
            m = json.loads(ledger.val(row, 'mapping'))
            allowed = {'accounts': {ledger.ACCOUNT}, 'sage_parties': {PARTY}, 'parties': {PARTY}, 'bank': {STATEMENT, TRANSACTION},
                       'invoices': {INV, LINE, DUE}, 'payments': {PAY},
                       'assets': {asset_import.ASSET}, 'asset_movements': {asset_import.MOVEMENT}}[m['kind']]
            if (m['engine'] != ENGINE or ledger.val(row, 'target_code') != TARGET
                or row.get('deleted') or row['status'] != 'draft' or m['company_id'] != row['company'] or m['year_id'] != row['year']
                or m['sha256'] != digest({k: v for k, v in m.items() if k != 'sha256'})
                or type(m['source_revision']) is not int or m['source_revision'] < 0
                or not ledger.text(m['actor_id'], 128) or not ledger.text(m['source_reference'], 250)
                or not re.fullmatch('[a-f0-9]{64}', m['source_sha256']) or not re.fullmatch('[a-f0-9]{64}', m['preview_sha256'])
                or not isinstance(m['created'], dict) or not m['created'] or not isinstance(m['context'], dict)):
                raise ValueError('invalid receipt')
            if 'source_file' in m:
                src=m['source_file']
                if (not isinstance(src,dict) or src.get('format') not in ('xlsx','pdf')
                        or not re.fullmatch('[a-f0-9]{64}',src.get('raw_sha256',''))
                        or type(src.get('archive')) is not bool
                        or (src['archive'] != bool(src.get('vault_document_id')))
                        or (src['archive'] and not re.fullmatch(r'[a-f0-9-]{36}',src['vault_document_id']))
                        or not isinstance(src.get('mapping'),dict)
                        or (src['format']=='pdf' and m['kind']!='bank')):
                    raise ValueError('invalid source proof')
                if src.get('mode') == 'reviewed_scan_transcription':
                    scans.validate_proof(src, m['source_sha256'])
                elif 'mode' in src or 'reviewed_csv' in src or 'scan_last_page' in src:
                    raise ValueError('invalid scan proof')
                if 'last_page' in src or 'page_rows' in src:
                    ranges=src.get('page_rows')
                    first,last=src.get('page'),src.get('last_page')
                    if (src['format']!='pdf' or type(first) is not int or type(last) is not int
                            or not 1<=first<last<=sources.MAX_PAGES or src.get('last_row')!=0
                            or not isinstance(ranges,list) or len(ranges)!=last-first+1
                            or any(not isinstance(item,dict) or set(item)!={'page','header_row','last_row','selected_rows'}
                                   or any(type(v) is not int for v in item.values())
                                   or item['page']!=number or item['header_row']!=src.get('header_row')
                                   or not 1<=item['header_row']<item['last_row']<=sources.MAX_ROWS+200
                                   or item['selected_rows']!=item['last_row']-item['header_row']
                                   for number,item in enumerate(ranges,first))
                            or sum(item['selected_rows'] for item in ranges)>sources.MAX_ROWS):
                        raise ValueError('invalid multipage source proof')
            ctx = m['context']
            if ctx.get('kind') != m['kind'] or ctx.get('year_id') != row['year'] or ctx.get('source_reference') != m['source_reference']:
                raise ValueError('invalid context')
            if m['kind'] == 'bank':
                if (ledger.val(row, 'period_id') != ctx.get('period_id') or not ctx.get('bank_account_id')
                        or not ctx.get('period_id') or day(ctx['start_date']) > day(ctx['end_date'])):
                    raise ValueError('invalid bank context')
            if m['kind'] in PERIOD_IMPORT_KINDS and (not ctx.get('period_id') or ledger.val(row, 'period_id') != ctx['period_id']):
                raise ValueError('invalid commercial context')
            for key, item in m['created'].items():
                code, current = records[key]
                if (key in used or code not in allowed or code != item['form'] or current.get('company') != row['company']
                    or (current.get('year') or '') != ('' if code in PERMANENT_IMPORT_FORMS else row['year'])
                    or not re.fullmatch('[a-f0-9]{64}', item['sha256'])):
                    raise ValueError('invalid manifest')
                used.add(key)
            n = sum(x['form'] != STATEMENT for x in m['created'].values())
            if (type(m['matched']) is not int or m['matched'] < 0 or n < 1 or ledger.val(row, 'row_count') != n + m['matched']
                or (m['kind'] == 'bank' and (m['matched'] or sum(x['form'] == STATEMENT for x in m['created'].values()) != 1))):
                raise ValueError('invalid count')
            if m['kind'] not in ('accounts', 'sage_parties', 'parties') and m['matched']:
                raise ValueError('invalid commercial count')
            if m['kind'] == 'invoices':
                counts = Counter(x['form'] for x in m['created'].values())
                if not counts[INV] or counts[DUE] != counts[INV] or counts[LINE] < counts[INV]:
                    raise ValueError('invalid invoice manifest')
            receipts[rid] = m
        return receipts
    except (ValueError, TypeError, KeyError, AttributeError):
        fail('Integrite des recus du centre d importation invalide.', 409)


def validate_receipts(previous, records, allowed=None):
    for rid, (code, row) in previous.items():
        if code == BATCH and marker(row) and records.get(rid) != (code, row):
            fail('Recu d importation immuable.', 409)
    added = {rid for rid, (code, row) in records.items() if code == BATCH and marker(row)
             and not (rid in previous and previous[rid][0] == BATCH and marker(previous[rid][1]))}
    if added != ({allowed} if allowed is not None else set()):
        fail('Recu reserve au service serveur.', 403)
    receipts = verify_receipts(records)
    if allowed:
        for rid, item in receipts[allowed]['created'].items():
            if rid in previous or digest(records[rid][1]) != item['sha256']:
                fail('Manifest des creations incoherent.', 409)


def permission(conn, wid, user, role):
    if role not in ('editor', 'reviewer'):
        fail('Import reserve aux collaborateurs habilites.', 403)
    enforce_special(conn, wid, user, 'imports')


@router.get('/workspaces/{wid}/import-center')
def options(wid: str, user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        sp, role = c.indexed_read(conn, wid, user)
        records = c.record_map(json.loads(sp['state']))
        receipts = verify_receipts(records)
        items = lambda code, fields: [dict(id=r['id'], **{k: ledger.val(r, k) for k in fields})
                                      for f, r in records.values() if f == code and ledger.active(r)]
        periods = items(ledger.PERIOD, ('label', 'fiscal_year_id', 'start_date', 'end_date', 'closed'))
        return dict(label=sp['label'], revision=sp['revision'], role=role,
                    years=items(ledger.FY, ('label', 'closed')), periods=periods,
                    banks=items(BANK, ('code', 'bank_name', 'currency_code', 'active')),
                    history=[dict(id=rid, kind=m['kind'], source_reference=m['source_reference'],
                                  created=len(m['created']), matched=m['matched'], revision=m['source_revision'] + 1)
                             for rid, m in sorted(receipts.items(), key=lambda pair: -pair[1]['source_revision'])])


def reference_plan_workbook(records, cid, kind):
    """Export the exact ten-digit exchange profile, not a full backup.

    Refuse incompatible legacy rows rather than silently excluding them.
    Reuse the same import planner to check the exported fields before writing.
    """
    if kind not in ('accounts', 'sage_parties'):
        fail('Type de plan non pris en charge.')
    form = ledger.ACCOUNT if kind == 'accounts' else PARTY
    header = ACCOUNT_HEADER if kind == 'accounts' else PARTY_HEADER
    rows = [r for f, r in records.values()
            if f == form and r.get('company') == cid and ledger.active(r)]
    if not rows or len(rows) > MAX_ROWS:
        fail('Plan vide ou supérieur à la limite du profil d’échange.')
    output = []
    def exact(value, optional=False):
        if optional and value in (None, ''):
            return ''
        if not isinstance(value, str) or not value or value.strip() != value or any(ord(ch) < 32 for ch in value):
            fail('Champ texte non conforme au profil : corriger la source sans renumérotation.')
        return value
    def flag(value):
        if value is True or value in ('true', '1'):
            return '1'
        if value is False or value in ('false', '0'):
            return '0'
        fail('Indicateur booléen absent ou non conforme au profil.')
    for r in rows:
        v = r['values']
        code = ten_digit_code(v.get('code'), len(output)+2)
        if r.get('year') not in ('', None):
            fail('Référentiel non permanent : export refusé.')
        if kind == 'accounts':
            output.append((code, exact(v.get('name')), exact(v.get('account_class')),
                           exact(v.get('nature')), exact(v.get('expected_side'), True),
                           exact(v.get('auxiliary_type'), True), flag(v.get('active'))))
        else:
            acc = ledger.row(ledger.ACCOUNT, records, v.get('account_id'), cid)
            output.append((code, exact(v.get('legal_name')), flag(v.get('is_customer')),
                           flag(v.get('is_supplier')), exact(v.get('ice'), True),
                           ten_digit_code(ledger.val(acc, 'code'), len(output)+2)))
    output.sort(key=lambda row: row[0])
    raw = io.StringIO(newline='')
    writer = csv.writer(raw, delimiter=';', lineterminator='\n')
    writer.writerow(header)
    writer.writerows(output)
    request = SimpleNamespace(kind=kind, csv_text=raw.getvalue(), period_id='',
                              bank_account_id='', start_date='', end_date='',
                              opening_balance='', closing_balance='')
    planned, _ = (account_plan if kind == 'accounts' else party_plan)(records, cid, request)
    if len(planned) != len(output) or any(row['action'] != 'match' for row in planned):
        fail('Le plan ne peut pas être réimporté à l’identique.')
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    wb = Workbook()
    ws = wb.active
    ws.title = 'Plan general' if kind == 'accounts' else 'Plan tiers'
    for i, row in enumerate([header, *output], 1):
        for j, value in enumerate(row, 1):
            cell = ws.cell(i, j, value)
            cell.data_type = 's'  # preserve leading zeros and literal formula-like labels
            cell.number_format = '@'
            if i == 1:
                cell.font = Font(bold=True, color='FFFFFF')
                cell.fill = PatternFill('solid', fgColor='123349')
    ws.freeze_panes = 'A2'
    ws.auto_filter.ref = ws.dimensions
    for col in ws.columns:
        ws.column_dimensions[col[0].column_letter].width = min(60, max(14, max(len(str(cell.value or '')) for cell in col)+2))
    buffer = io.BytesIO()
    wb.save(buffer)
    wb.close()
    return buffer.getvalue()


@router.get('/workspaces/{wid}/import-center/reference-plans/{kind}')
def export_reference_plan(wid: str, kind: Literal['accounts', 'sage_parties'],
                          revision: int, user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        sp, role = c.indexed_read(conn, wid, user)
        permission(conn, wid, user, role)
        if sp['revision'] != revision:
            fail('Révision modifiée : actualiser le dossier.', 409)
        content = reference_plan_workbook(c.record_map(json.loads(sp['state'])),
                                          sp['company_id'], kind)
    name = 'DIAVIFIN_plan_general.xlsx' if kind == 'accounts' else 'DIAVIFIN_plan_tiers.xlsx'
    return Response(content, media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                    headers={'Content-Disposition': 'attachment; filename="'+name+'"',
                             'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff'})


class SourceInspect(sources.SourceSelection):
    kind: Literal['accounts', 'sage_parties', 'parties', 'bank', 'invoices', 'payments', 'assets', 'asset_movements']


class SourceConvert(sources.SourceFile):
    kind: Literal['accounts', 'sage_parties', 'parties', 'bank', 'invoices', 'payments', 'assets', 'asset_movements']


@router.post('/workspaces/{wid}/import-center/source/inspect', dependencies=[Depends(c.write_guard)])
def source_inspect(wid: str, body: SourceInspect, user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        _,role=c.indexed_read(conn,wid,user)
        permission(conn,wid,user,role)
    return sources.prepare(body,body.kind)[0]


@router.post('/workspaces/{wid}/import-center/source/scan', dependencies=[Depends(c.write_guard)])
def scan_inspect(wid: str, body: SourceInspect, response: Response, user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        _,role=c.indexed_read(conn,wid,user)
        permission(conn,wid,user,role)
        enforce_special(conn,wid,user,'vault_deposit')
    response.headers['Cache-Control']='no-store'
    return scans.extract(body,body.kind)


@router.post('/workspaces/{wid}/import-center/source/convert', dependencies=[Depends(c.write_guard)])
def source_convert(wid: str, body: SourceConvert, user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        _,role=c.indexed_read(conn,wid,user)
        permission(conn,wid,user,role)
    return sources.prepare(body,body.kind,True)[0]


def verified_source(body):
    if body.source_file is None:
        return None,None
    if body.source_file.reviewed_scan:
        return scans.metadata(body.source_file,body.kind,body.csv_text)
    result,raw=sources.prepare(body.source_file,body.kind,True)
    if result['csv_text']!=body.csv_text:
        fail('CSV normalise different du fichier et du mapping verifies.',409)
    return result['source'],raw


@router.post('/workspaces/{wid}/import-center/preview', dependencies=[Depends(c.write_guard)])
def preview(wid: str, body: Preview, request: HttpRequest, user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        sp, role = c.indexed_read(conn, wid, user)
        c.lock_accounts(conn, user['id'])
        c.live_session(conn, request, user)
        permission(conn, wid, user, role)
        if body.revision != sp['revision']:
            fail('Revision obsolete : actualiser le dossier.', 409)
        if body.source_file and body.source_file.archive:
            enforce_special(conn,wid,user,'vault_deposit')
        source,_=verified_source(body)
        return plan(c.record_map(json.loads(sp['state'])), sp['company_id'], body, source)


@router.post('/workspaces/{wid}/import-center/commit', dependencies=[Depends(c.write_guard)])
def commit(wid: str, body: Commit, request: HttpRequest, user=Depends(c.require_user)):
    if not body.confirm_source:
        fail('Attestation de la source obligatoire.')
    archive_blob=None
    with c.engine().begin() as conn:
        sp, role, state, records = ledger.locked(conn, wid, user, body.revision,request=request)
        permission(conn, wid, user, role)
        source,raw=verified_source(body)
        if source and source['archive']:
            enforce_special(conn,wid,user,'vault_deposit')
        p = plan(records, sp['company_id'], body, source)
        if p['preview_sha256'] != body.preview_sha256:
            fail('Previsualisation obsolete ou source modifiee.', 409)
        if not p['eligible']:
            fail('Aucune nouvelle ligne a creer.', 409)
        created = {}
        cid, year = p['company_id'], p['year_id']
        def add(form, values):
            row = ledger.mk(cid, '' if form in PERMANENT_IMPORT_FORMS else year, values)
            state['rows'].setdefault(form, []).append(row)
            created[row['id']] = dict(form=form, sha256=digest(row))
            return row['id']
        statement_id = add(STATEMENT, p['statement']) if p['statement'] else None
        local_ids = {}
        for item in p['rows']:
            if item['action'] == 'create':
                values = dict(item['values'])
                if statement_id:
                    values['statement_id'] = statement_id
                if item.get('parent_key'):
                    values['invoice_id'] = local_ids[item['parent_key']]
                rid = add(item['form'], values)
                if item.get('local_key'):
                    local_ids[item['local_key']] = rid
        if body.kind in ('invoices', 'payments'):
            validate_created(c.record_map(state), created)
        if body.kind in ASSET_IMPORT_KINDS:
            asset_import.validate_created(c.record_map(state), created, cid)
        m = dict(engine=ENGINE, kind=body.kind, company_id=cid, year_id=year,
                 actor_id=user['id'], source_revision=body.revision, source_reference=body.source_reference,
                 source_sha256=p['source_sha256'], preview_sha256=p['preview_sha256'], created=created,
                 matched=p['counts']['match'], context=body.model_dump(exclude={'csv_text', 'confirm_source', 'preview_sha256', 'revision', 'source_file'}))
        if source is not None:
            m['source_file']={**source,'vault_document_id':str(uuid4()) if source['archive'] else None}
        m['sha256'] = digest(m)
        receipt_values = dict(target_code=TARGET, format='csv', mapping=c.dumps(m),
                              row_count=len(p['rows']), error_count=0, state='completed', source_type='import')
        if body.kind in PERIOD_IMPORT_KINDS:
            receipt_values['period_id'] = body.period_id
        receipt = ledger.mk(cid, year, receipt_values)
        state['rows'].setdefault(BATCH, []).append(receipt)
        result = c.commit_workspace(conn, sp, role, user, state, server_import_center_batch_id=receipt['id'])
        response=dict(id=receipt['id'], revision=result['revision'], created=dict(Counter(x['form'] for x in created.values())),
                      matched=p['counts']['match'], statement_id=statement_id)
        if source is not None and source['archive']:
            from .document_vault import store_document
            # The receipt and encrypted original commit in the SAME transaction.
            category={'bank':'bank','invoices':'invoice'}.get(body.kind,'financial')
            # The pilot vault media_type is VARCHAR(64); the XLSX MIME has 65 characters.
            media='application/pdf' if source['format']=='pdf' else 'application/octet-stream'
            document,nonce,ciphertext=store_document(conn,{**sp,'state':c.dumps(state)},role,user,raw,source['filename'],category,'team',body.source_reference[:180],year,receipt['id'],media,m['source_file']['vault_document_id'])
            archive_blob=(nonce,ciphertext)
            response['vault_document_id']=document['id']
    if archive_blob is not None:
        from .cloudinary_storage import mirror_document
        response['cloud_mirror']=mirror_document(*archive_blob)
    return response


LIFECYCLE_FIELDS = frozenset({'status', 'version', 'updated', 'deleted'})


def receipt_lifecycle(conn, wid, records, receipts):
    """Re-read original creation events, not just the current full-row digest.

    Historic baseline imports without their original event remain explicitly
    unverified. A workflow transition is not a content modification.
    """
    expected = {key: (rid, item, m) for rid, m in receipts.items()
                for key, item in m['created'].items()}
    events = {}
    ev = c.record_events
    ids = list(expected)
    for offset in range(0, len(ids), 400):
        q = select(ev.c.record_id, ev.c.form_code, ev.c.revision, ev.c.actor_id, ev.c.payload).where(
            ev.c.workspace_id == wid, ev.c.action == 'create', ev.c.record_id.in_(ids[offset:offset+400]))
        for event in conn.execute(q).mappings():
            key = event['record_id']
            if key in events:
                fail('Historique de creation du lot duplique.', 409)
            events[key] = event
    result = {rid: [] for rid in receipts}
    for key, (rid, item, m) in expected.items():
        current = records[key][1]
        event = events.get(key)
        content = 'history_unavailable'
        if event is not None:
            try:
                original = json.loads(event['payload'])
                if (event['form_code'] != item['form'] or event['revision'] != m['source_revision'] + 1
                        or event['actor_id'] != m['actor_id'] or digest(original) != item['sha256']):
                    raise ValueError('creation mismatch')
            except (ValueError, TypeError, KeyError):
                fail('Preuve de creation du lot divergente.', 409)
            strip = lambda row: {k: v for k, v in row.items() if k not in LIFECYCLE_FIELDS}
            content = 'unchanged' if strip(original) == strip(current) else 'changed'
        result[rid].append(dict(id=key, form=item['form'], status=current['status'],
                                deleted=bool(current.get('deleted')), content_state=content,
                                creation_event_verified=event is not None,
                                identical_to_creation=digest(current) == item['sha256']))
    return result


@router.get('/workspaces/{wid}/import-center/receipts/{rid}')
def receipt_detail(wid: str, rid: str, user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        sp, _ = c.indexed_read(conn, wid, user)
        records = c.record_map(json.loads(sp['state']))
        receipt = verify_receipts(records).get(rid)
        if not receipt:
            fail('Recu introuvable.', 404)
        rows = receipt_lifecycle(conn, wid, records, {rid: receipt})[rid]
        return dict(receipt=receipt, records=rows, revision=sp['revision'])
