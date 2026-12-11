"""RC16: current pilot coverage and explicit source lineage, never a migration.
Read-only business data; existing indexed_read enforces full dossier access.
"""
from collections import Counter, defaultdict
from functools import lru_cache
import json
from fastapi import APIRouter, Depends, Query
from . import collaboration as c, import_center as ic, sage_intake as sage
from . import statement_builder as statements, accounting_ledger as ledger
from . import normalized_bridge, legacy_normalization, analytic_projection, budget_projection, asset_projection, import_projection, treasury_projection, analysis_projection
from .release import RELEASE

router = APIRouter(prefix='/api/collab', tags=['import-followup'])

# These are capabilities, not claims that a given dossier's data are eligible.
CENTER_FORMS = frozenset({ledger.ACCOUNT, ic.PARTY, ic.STATEMENT, ic.TRANSACTION, ic.INV, ic.LINE, ic.DUE,
                          ic.PAY, ic.asset_import.ASSET, ic.asset_import.MOVEMENT})
SAGE_FORMS = frozenset({ledger.ACCOUNT, ledger.JOURNAL, ledger.ENTRY, ledger.LINE,
                        'accounting.balance_snapshot', 'accounting.balance_line'})
STATEMENT_FORMS = frozenset({statements.SNAP, statements.LINE})
CANDIDATES = (set(normalized_bridge.TABLES) | set(legacy_normalization.ALIASES)
              | set(analytic_projection.FIELDS) | set(budget_projection.FIELDS)
              | set(asset_projection.TABLES) | set(import_projection.TABLES) | set(treasury_projection.TABLES) | set(analysis_projection.TABLES) | {ledger.JOURNAL})


@lru_cache(maxsize=1)
def catalog_contract():
    catalog = json.loads((c.ROOT / 'frontend' / 'catalog.json').read_text(encoding='utf-8'))
    families = {f['code']: f['label'] for f in catalog['families']}
    result = []
    for form in catalog['forms']:
        code = form['code']
        channels = [name for name, forms in [('center', CENTER_FORMS), ('sage', SAGE_FORMS),
                                              ('statement_builder', STATEMENT_FORMS)] if code in forms]
        projection = ('approved_journal_subset' if code in (ledger.ENTRY, ledger.LINE) else
                      'conditional_candidate' if code in CANDIDATES else 'preserve_only')
        result.append(dict(form=code, label=form['label'], family=families[form['family']],
                           sql_target=legacy_normalization.ALIASES.get(code, code),
                           projection=projection, tracked_channels=channels,
                           permanent=code in c.PERMANENT_FORMS or not form['company']))
    return tuple(result)


def lifecycle(row):
    return 'archived' if row.get('deleted') else row['status']


def summarize(conn, wid, state, revision, offset=0, limit=50):
    records = c.record_map(state)
    center = ic.verify_receipts(records)
    evidence = ic.receipt_lifecycle(conn, wid, records, center)
    sage.verify_journal_receipts(records)
    try:
        statements.verify_receipts(records)
    except (ValueError, TypeError, KeyError):
        ic.fail('Integrite des etats generes invalide.', 409)
    links = defaultdict(set)
    lots = []
    content_counts = Counter()
    for rid, m in center.items():
        items = evidence[rid]
        for item in items:
            links[item['id']].add('center')
            content_counts[item['content_state']] += 1
        lots.append(dict(id=rid, kind=m['kind'], channel='center', year=m['year_id'],
                         reference=m['source_reference'], source_revision=m['source_revision'],
                         linked=len(items), lifecycle=dict(Counter(lifecycle(records[x['id']][1]) for x in items)),
                         content=dict(Counter(x['content_state'] for x in items)),
                         matched=m['matched'], proof='creation_events'))
    # Sage legacy receipts prove specific links; accounts and journals may be
    # pre-existing. A recovery receipt must not count the same balance twice.
    for rid, (code, row) in records.items():
        if code != ic.BATCH or row.get('deleted'):
            continue
        m = sage.receipt(row)
        if m:
            wanted = {}
            if not m.get('parent_batch_id'):
                wanted[m['snapshot_id']] = 'accounting.balance_snapshot'
                for line in m['lines_manifest']:
                    wanted[line['record_id']] = 'accounting.balance_line'
                    wanted[line['account_id']] = ledger.ACCOUNT
            for item in m.get('journal_manifest', []):
                wanted[item['entry_id']] = ledger.ENTRY
                wanted.update({key: ledger.LINE for key in item['line_ids']})
                entry = records.get(item['entry_id'])
                if entry:
                    wanted[entry[1]['values']['journal_id']] = ledger.JOURNAL
            actual = []
            for key, form in wanted.items():
                pair = records.get(key)
                if pair and pair[0] == form and pair[1].get('company') == row.get('company') and (
                        (pair[1].get('year') or '') == ('' if form in c.PERMANENT_FORMS else row.get('year'))):
                    actual.append(key)
                    links[key].add('sage')
            lots.append(dict(id=rid, kind='sage_recovery' if m.get('parent_batch_id') else 'sage', channel='sage',
                             year=row['year'], reference=m['sha256'][:12], source_revision=m.get('workspace_revision'),
                             linked=len(actual), missing_or_wrong_scope=len(wanted)-len(actual),
                             lifecycle=dict(Counter(lifecycle(records[key][1]) for key in actual)),
                             proof='journal_manifest_and_balance_links_not_balance_freshness'))
        m = statements.receipt(row)
        if m:
            ids = m['output_hashes']
            for key in ids:
                links[key].add('statement_builder')
            lots.append(dict(id=rid, kind='statements', channel='statement_builder', year=row['year'],
                             reference=m['statement_snapshot_id'], source_revision=m['proof']['source_revision'],
                             linked=len(ids), lifecycle=dict(Counter(lifecycle(records[key][1]) for key in ids)),
                             proof='sealed_outputs_not_source_freshness'))
    forms = []
    by_form = defaultdict(list)
    for key, (code, row) in records.items():
        by_form[code].append((key,row))
    for spec in catalog_contract():
        rows = by_form.pop(spec['form'], [])
        counts = Counter(lifecycle(r) for _,r in rows)
        channels = Counter(ch for key,_ in rows for ch in links.get(key, ()))
        traced = sum(key in links for key,_ in rows)
        active_traced = sum(key in links and not r.get('deleted') for key,r in rows)
        forms.append({**spec, 'rows':len(rows), 'active':len(rows)-counts['archived'],
                      'lifecycle':dict(counts), 'linked_by_channel':dict(channels),
                      'distinct_linked':traced,'active_linked':active_traced,
                      'not_linked_by_this_report':len(rows)-traced})
    custom = [{'form':code, 'rows':len(rows), 'active':sum(not r.get('deleted') for _,r in rows)}
              for code,rows in sorted(by_form.items())]
    if sum(f['rows'] for f in forms) + sum(f['rows'] for f in custom) != len(records):
        ic.fail('Inventaire des formulaires incoherent.', 409)
    lots.sort(key=lambda x: (-(x['source_revision'] or 0), x['id']))
    return dict(build=RELEASE, revision=revision, scope='current_verified_pilot_index_all_years',
                production_authorized=False, normalized_migration_complete=False,
                forms=forms, custom_forms=custom, lots=lots[offset:offset+limit],
                lot_count=len(lots), offset=offset, limit=limit,
                summary=dict(catalog_forms=len(forms), populated_forms=sum(f['active']>0 for f in forms),
                             records=len(records), active=sum(not r.get('deleted') for _,r in records.values()),
                             distinct_linked_records=len(links), center_content=dict(content_counts),
                             receipt_channels=dict(Counter(x['channel'] for x in lots)),
                             projection_contracts=dict(Counter(f['projection'] for f in forms))),
                caveats=['Other import engines and manual records may be outside this report.',
                         'Sage accounts/journals are linked references, not necessarily created by the batch.',
                         'Statement output integrity does not certify source freshness.',
                         'No fiscal eligibility, official posting, or normalized write is inferred.'])


@router.get('/workspaces/{wid}/import-center/followup')
def followup(wid: str, offset: int = Query(default=0, ge=0, le=150000),
             limit: int = Query(default=50, ge=1, le=100),
             expected_revision: int | None = Query(default=None, ge=0, le=2147483646), user=Depends(c.require_user)):
    with c.engine().begin() as conn:
        sp, _ = c.indexed_read(conn, wid, user)
        if expected_revision is not None and expected_revision != sp['revision']:
            ic.fail('Dossier modifie : actualiser le suivi avant de changer de page.', 409)
        try:
            return summarize(conn, wid, json.loads(sp['state']), sp['revision'], offset, limit)
        except (ValueError, TypeError, KeyError, AttributeError):
            ic.fail('Preuve ou catalogue de suivi incoherent : controle administrateur requis.', 409)
