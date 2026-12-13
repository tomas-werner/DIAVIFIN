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


def _xlsx(result):
    book = Workbook(write_only=True)
    for name, rows in _values(result).items():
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
    buffer = BytesIO()
    with ZipFile(buffer, 'w', compression=ZIP_DEFLATED) as archive:
        for name, rows in _values(result).items():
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
        return 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', _xlsx(result)
    if file_format == 'csv':
        return 'application/zip', _csv_package(result)
    raise ExportValueError('Format non pris en charge.')
