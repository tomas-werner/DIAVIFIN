"""Lossless spreadsheet/text rendition of one validated, synthetic comparison."""
import csv
from hashlib import sha256
from io import BytesIO, StringIO
import json
import re
from zipfile import ZIP_DEFLATED, ZipFile

from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell

CONTEXT_KEYS = ('company_id', 'scenario_id', 'cycle', 'period', 'plan_type', 'currency',
                'signed_convention', 'approved_fingerprint', 'ledger_fingerprint', 'fingerprint',
                'posted_entries', 'excluded_opening_closing_entries', 'actual_completeness_confirmed',
                'source_workflow_certified', 'production_authorized')
DETAIL_KEYS = ('account_code', 'account_name', 'project_code', 'cost_center_code',
               'budget_line_id', 'state', 'assessment', 'budget', 'actual',
               'actual_debit', 'actual_credit', 'delta', 'delta_pct')
FREE_TEXT = ('account_name', 'project_code', 'cost_center_code')
FORMAT = 'diavifin.normalized_budget_comparison.recipe.v1'
XML_CONTROL = re.compile(r'[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]')


class ExportValueError(ValueError):
    """The selected stock spreadsheet format cannot preserve a text label safely."""


def _context(result):
    yield ('key', 'value')
    yield ('format', FORMAT)
    yield ('scope', 'synthetic_recipe_only')
    yield from ((key, result[key]) for key in CONTEXT_KEYS)
    yield from (('count_' + key, result['counts'][key])
                for key in ('comparable', 'budget_only', 'actual_only'))
    yield from (('comparable_' + key, result['comparable_totals'][key])
                for key in ('budget', 'actual', 'delta'))


def _row_id(report_fingerprint, row):
    key = [report_fingerprint, row['account_code'], row['project_code'], row['cost_center_code']]
    return sha256(json.dumps(key, ensure_ascii=True, separators=(',', ':')).encode('ascii')).hexdigest()


def _details(result):
    yield ('comparison_row_id', *DETAIL_KEYS)
    for row in result['rows']:
        yield (_row_id(result['fingerprint'], row), *(row[key] for key in DETAIL_KEYS))


def _journal_links(result):
    yield ('comparison_row_id', 'actual_line_id')
    for row in result['rows']:
        row_id = _row_id(result['fingerprint'], row)
        yield from ((row_id, line) for line in row['actual_line_ids'])


def _values(result):
    return {'Contexte': _context(result), 'Comparaison': _details(result),
            'Justificatifs': _journal_links(result)}


def _as_text(value):
    return ('true' if value else 'false') if type(value) is bool else str(value)


def _xlsx_tables(tables):
    book = Workbook(write_only=True)
    for name, rows in tables.items():
        sheet = book.create_sheet(name)
        sheet.freeze_panes = 'B2'
        for row in rows:
            cells = []
            for value in row:
                if value is None:
                    cells.append(None)
                    continue
                cell = WriteOnlyCell(sheet, value=_as_text(value))
                cell.data_type = 's'  # Never interpret a label as a spreadsheet formula.
                cell.number_format = '@'  # Preserve opaque IDs and exact centimes, even past Excel precision.
                cells.append(cell)
            sheet.append(cells)
    buffer = BytesIO()
    book.save(buffer)
    return buffer.getvalue()


def _csv_package(result):
    # CSV quoting does not prevent spreadsheet formulas. Arbitrary labels that
    # cannot be losslessly represented in a safely openable CSV require XLSX.
    for row in result['rows']:
        for key in FREE_TEXT:
            value = row[key]
            if value and (re.match(r'^[\s\ufeff]*[=+@＝＋－＠-]', value)
                          or value.startswith(('\t', '\r', '\n'))):
                raise ExportValueError('Format XLSX requis pour exporter ces libellés sans les modifier.')
    return _csv_tables(_values(result))


def _csv_tables(tables):
    buffer = BytesIO()
    with ZipFile(buffer, 'w', compression=ZIP_DEFLATED) as archive:
        for name, rows in tables.items():
            text = StringIO(newline='')
            writer = csv.writer(text, delimiter=';', quoting=csv.QUOTE_ALL, lineterminator='\r\n')
            writer.writerows(tuple('' if v is None else _as_text(v) for v in row) for row in rows)
            archive.writestr(name + '.csv', text.getvalue().encode('utf-8-sig'))
    return buffer.getvalue()


def export_comparison(result, file_format):
    """Accept an adapter-validated comparison; do not make a new accounting calculation."""
    if any(v and XML_CONTROL.search(v) for row in result['rows'] for v in (row[k] for k in FREE_TEXT)):
        raise ExportValueError('Un libellé contient des caractères non exportables.')
    if file_format == 'xlsx':
        return 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', _xlsx_tables(_values(result))
    if file_format == 'csv':
        return 'application/zip', _csv_package(result)
    raise ExportValueError('Format non pris en charge.')


OUTLOOK_FORMAT = 'diavifin.normalized_budget_outlook.recipe.v1'
SERIES = ('budget_initial', 'budget_revised', 'actual', 'forecast')
PAIRS = ('revision', 'actual_initial', 'actual_revised', 'forecast_initial',
         'forecast_revised', 'forecast_actual')
AXES = ('account_code', 'project_code', 'cost_center_code')


def _outlook_tables(summary, source):
    def context():
        yield ('key', 'value')
        yield ('format', OUTLOOK_FORMAT)
        yield ('scope', 'synthetic_recipe_only')
        for k in ('company_id', 'period', 'currency', 'signed_convention', 'percent_denominator',
                  'source_revision', 'revision', 'source_fingerprint', 'ledger_fingerprint', 'fingerprint',
                  'actual_completeness_confirmed', 'production_authorized', 'grain_count'):
            yield (k, summary[k])
        for series, sid, cycle, proof in zip(('budget_initial', 'budget_revised', 'forecast'),
                summary['scenario_ids'], summary['cycles'], summary['approved_fingerprints']):
            yield (series+'_scenario_id', sid)
            yield (series+'_cycle', cycle)
            yield (series+'_approved_fingerprint', proof)
        yield ('amount_encoding', 'exact_decimal_text')
        yield ('missing_encoding', 'blank')
        yield ('coverage', 'pairwise_and_common_not_interchangeable')

    def detail():
        yield ('comparison_row_id', *AXES, *SERIES,
               *(p+'_'+k for p in PAIRS for k in ('amount','pct')))
        for r in summary['rows']:
            yield (_row_id(summary['fingerprint'], r), *(r[k] for k in AXES+SERIES),
                   *(r['deltas'][p][k] for p in PAIRS for k in ('amount','pct')))

    def totals():
        yield ('series', 'observed_grains', 'observed_amount', 'common_grains', 'common_amount')
        for k in SERIES:
            observed=summary['observed_totals'][k]
            yield (k, observed['grains'], observed['amount'],
                   summary['common_totals']['matched_grains'], summary['common_totals'][k])

    def pairs():
        yield ('pair', 'matched_grains', 'target', 'base', 'amount', 'pct')
        for k in PAIRS:
            yield (k, *(summary['pair_totals'][k][col] for col in ('matched_grains','target','base','amount','pct')))

    def links():
        yield ('comparison_row_id', 'series', 'source_line_id')
        reports=(source['revisions']['original'],source['revisions']['revised'],source['forecast'])
        for series, report in zip(('budget_initial','budget_revised','forecast'),reports):
            for r in report['rows']:
                row_id=_row_id(summary['fingerprint'],r)
                if r['budget_line_id'] is not None:
                    yield (row_id,series,r['budget_line_id'])
                if series=='budget_initial':
                    # All three reports have identical actual provenance.
                    yield from ((row_id,'actual',i) for i in r['actual_line_ids'])

    return {'Contexte':context(),'Comparaison':detail(),'Totaux':totals(),
            'Ecarts':pairs(),'Justificatifs':links()}


def export_outlook(summary, source, file_format):
    """Render a fresh, adapter-validated outlook and its linked source proofs."""
    for row in summary['rows']:
        for key in ('project_code','cost_center_code'):
            value=row[key]
            if value and XML_CONTROL.search(value):
                raise ExportValueError('Un libelle contient des caracteres non exportables.')
            if file_format=='csv' and value and (re.match(r'^[\s\ufeff]*[=+@＝＋－＠-]',value)
                                                or value.startswith(('\t','\r','\n'))):
                raise ExportValueError('Format XLSX requis pour exporter ces libelles sans les modifier.')
    tables=_outlook_tables(summary,source)
    if file_format=='xlsx':
        return 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',_xlsx_tables(tables)
    if file_format=='csv':
        return 'application/zip',_csv_tables(tables)
    raise ExportValueError('Format non pris en charge.')
