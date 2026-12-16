"""Read-only validation of DIAVIFIN normalized monthly comparison CSV ZIP.
Run from the verified DIAVIFIN source checkout. No database.
"""
import argparse
import csv
import hashlib
import io
import json
from pathlib import Path
import re
import zipfile
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.modules.budgeting.application.recipe_contract import MonthlyComparison, check_comparison
from backend.modules.budgeting.infrastructure.report_export import CONTEXT_KEYS, DETAIL_KEYS, FORMAT, _row_id

LIMIT = 64 * 1024 * 1024
NAMES = {'Contexte.csv', 'Comparaison.csv', 'Justificatifs.csv'}
STATES = ('comparable', 'budget_only', 'actual_only')
TOTALS = ('budget', 'actual', 'delta')
FLAGS = ('actual_completeness_confirmed', 'source_workflow_certified', 'production_authorized')


def require(ok, message):
    if not ok:
        raise ValueError(message)


def table(z, name, columns, max_rows):
    reader = csv.reader(io.StringIO(z.read(name).decode('utf-8-sig'), newline=''), delimiter=';', strict=True)
    require(next(reader, None) == list(columns), f'{name}: unexpected header')
    result = []
    for row in reader:
        require(len(result) < max_rows and len(row) == len(columns), f'{name}: unexpected size or width')
        result.append(dict(zip(columns, row)))
    return result


def integer(s):
    require(re.fullmatch(r'0|[1-9][0-9]{0,18}', s), 'Invalid integer')
    return int(s)


def verify(path, expected_zip_sha256, expected_fingerprint):
    for h in (expected_zip_sha256, expected_fingerprint):
        require(re.fullmatch(r'[0-9a-f]{64}', h), 'Expected SHA-256 and report fingerprint required')
    require(path.is_file() and path.stat().st_size <= LIMIT, 'Invalid archive size')
    with path.open('rb') as f:
        require(hashlib.file_digest(f, 'sha256').hexdigest() == expected_zip_sha256, 'ZIP SHA-256 mismatch')
        f.seek(0)
        with zipfile.ZipFile(f) as z:
            entries = z.infolist()
            require(len(entries) == 3 and {i.filename for i in entries} == NAMES
                    and all(not i.is_dir() and not (i.flag_bits & 1) for i in entries)
                    and sum(i.file_size for i in entries) <= LIMIT, 'Unexpected ZIP inventory')
            c = table(z, 'Contexte.csv', ('key', 'value'), 50)
            ctx = {r['key']:r['value'] for r in c}
            required = {'format', 'scope', *CONTEXT_KEYS, *('count_'+k for k in STATES), *('comparable_'+k for k in TOTALS)}
            require(len(ctx) == len(c) and set(ctx) == required, 'Unexpected context keys')
            require(ctx['format'] == FORMAT and ctx['scope'] == 'synthetic_recipe_only'
                    and ctx['fingerprint'] == expected_fingerprint, 'Unexpected report scope or fingerprint')
            require(all(ctx[k] == 'false' for k in FLAGS), 'Unexpected certification')
            details = table(z, 'Comparaison.csv', ('comparison_row_id', *DETAIL_KEYS), 22000)
            links = table(z, 'Justificatifs.csv', ('comparison_row_id','actual_line_id'), 20000)
    rows = {}
    for raw in details:
        rid = raw.pop('comparison_row_id')
        require(rid not in rows, 'Duplicate comparison row ID')
        row = {k:v if v != '' else None for k,v in raw.items()}
        require(all(not re.match(r'^[\s\ufeff]*[=+@\uFF1D\uFF0B\uFF0D\uFF20-]', row[k] or '') and not (row[k] or '').startswith(('\t','\r','\n'))
                    for k in ('account_name','project_code','cost_center_code')), 'Potential spreadsheet formula')
        require(_row_id(ctx['fingerprint'], row) == rid, 'Comparison row ID mismatch')
        row['actual_line_ids'] = []
        rows[rid] = row
    for link in links:
        rid = link['comparison_row_id']
        require(rid in rows, 'Orphan journal link')
        rows[rid]['actual_line_ids'].append(link['actual_line_id'])
    result = {k:ctx[k] for k in CONTEXT_KEYS}
    for k in ('cycle', 'posted_entries', 'excluded_opening_closing_entries'):
        result[k] = integer(ctx[k])
    for k in FLAGS:
        result[k] = False
    result['rows'] = list(rows.values())
    result['counts'] = {k:integer(ctx['count_'+k]) for k in STATES}
    result['comparable_totals'] = {k:ctx['comparable_'+k] or None for k in TOTALS}
    body = MonthlyComparison(company_id=integer(ctx['company_id']), scenario_id=integer(ctx['scenario_id']),
                             cycle=result['cycle'], period=ctx['period'], plan_type=ctx['plan_type'])
    check_comparison(body, result)
    return {'scope':'synthetic_recipe_only', 'zip_sha256':expected_zip_sha256,
            'report_fingerprint':expected_fingerprint, 'company_id':ctx['company_id'],
            'period':ctx['period'], 'rows':len(rows), 'journal_links':len(links),
            'counts':result['counts'], 'comparable_totals_MAD':result['comparable_totals'],
            'power_bi_desktop_executed':False, 'source_authenticity_certified':False,
            'production_authorized':False}


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('archive', type=Path)
    p.add_argument('--sha256', required=True)
    p.add_argument('--fingerprint', required=True)
    a = p.parse_args()
    print(json.dumps(verify(a.archive, a.sha256, a.fingerprint), indent=2))
