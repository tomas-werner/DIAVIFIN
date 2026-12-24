"""RC32.1G: operator-only readback of a frozen combined recipe projection.
No HTTP endpoint, no RLS grants, no posting, no production cutover. The caller
supplies one verified source snapshot and a read-only target transaction.
"""
import argparse
import json
import os
import sqlite3
from contextlib import closing
from decimal import Decimal
from pathlib import Path
from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool
from . import unified_projection as u, normalized_bridge as b, collaboration as c
from . import projection_reconciliation as proof, analytic_projection as analytic
from . import budget_projection as budget, accounting_ledger as ledger, migration_readback as migration
from . import import_projection as imports
from .pilot_transfer import recipe_url
from .restore_copy import verify as verify_source

# Historical reference contract retained for the static architecture audit.
REFERENCES = {
    'core.company': ('code', 'legal_name', 'currency_code', 'active'),
    'core.fiscal_year': ('label', 'start_date', 'end_date'),
    'core.period': ('fiscal_year_id', 'start_date', 'end_date', 'period_type'),
    'accounting.account': ('code', 'deleted_at'),
    'accounting.journal': ('code', 'name', 'journal_type', 'source_type', 'validation_status', 'deleted_at'),
}


def read_verified(conn, state, workspace, revision, *, journal_offset=0, journal_limit=100):
    """Reconcile before returning any rows. SQL amounts, not copied pilot totals.
    Caller must provide a consistent transaction; production HTTP is not enabled.
    """
    if type(revision) is not int or revision < 0 or not isinstance(workspace, str) or not workspace:
        raise ValueError('Source invalide.')
    if type(journal_offset) is not int or type(journal_limit) is not int or not 0 <= journal_offset <= 150000 or not 1 <= journal_limit <= 100:
        raise ValueError('Pagination invalide.')
    digest = b.state_digest(state)
    params = {'w': workspace, 'r': revision}
    m = conn.execute(text('SELECT company_id,source_revision,source_state_sha256,summary FROM pilot_bridge.projection_manifest WHERE workspace_id=:w'), params).mappings().one_or_none()
    if m is None or m['source_revision'] != revision or m['source_state_sha256'].strip() != digest:
        raise ValueError('Projection absente ou perimee.')
    summary = json.loads(m['summary']) if isinstance(m['summary'], str) else m['summary']
    marker = summary.get('rc312_unified') if isinstance(summary, dict) else None
    if not isinstance(marker, dict) or (marker.get('workspace_id'), marker.get('source_revision'), marker.get('source_state_sha256')) != (workspace, revision, digest) or marker.get('production_authorized') is not False or marker.get('official_posting') is not False:
        raise ValueError('Manifeste combine de recette requis.')
    company = m['company_id']
    plan = u.prepare(state, workspace, revision)
    if b.state_digest(marker.get('journal_reference_coverage')) != b.state_digest(plan['report']['journal_reference_coverage']):
        raise ValueError('Preuve du répertoire des journaux divergente.')
    rows = conn.execute(text('SELECT source_id,target_id,target_table FROM pilot_bridge.source_map WHERE workspace_id=:w'), params).mappings().all()
    expected = migration.mapped_rows(plan)
    wanted = {r['source_id']: r['table'] for r in expected}
    ids = {r['source_id']: r['target_id'] for r in rows}
    if len(ids) != len(rows) or len(wanted) != len(expected) or {r['source_id']: r['target_table'] for r in rows} != wanted:
        raise ValueError('Correspondances SQL incompletes ou excedentaires.')
    if ids[plan['legacy']['company_links']['company_source_id']] != company:
        raise ValueError('Societe cible divergente.')
    evidence = proof.verify(conn, plan, c.record_map(state), ids, workspace, revision, company)
    if (not isinstance(marker.get('exact_readback', {}), dict)
            or marker.get('account_code_policy') != plan['report'].get('account_code_policy')
            or marker.get('exact_readback', {}).get('account_code_policy') != evidence.get('account_code_policy')):
        raise ValueError('Preuve de numérotation du manifeste divergente.')
    # JSON counters must remain integers. Python would equate True with 1.
    gap = marker.get('cutover')
    current = plan['report']['cutover']
    if (not isinstance(gap, dict)
            or b.state_digest(marker.get('exact_readback', {}).get('source_provenance')) != b.state_digest(evidence.get('source_provenance'))
            or b.state_digest(gap.get('source_provenance_candidates', {})) != b.state_digest(current['source_provenance_candidates'])
            or b.state_digest(gap.get('base_fields_without_preservation', gap.get('base_nonempty_fields_not_projected')))
            != b.state_digest(current['base_fields_without_preservation'])):
        raise ValueError('Preuve de provenance source divergente.')
    evidence['analytic'] = analytic.verify(conn, plan['analytic'], ids, company)
    evidence['budget'] = budget.verify(conn, plan['budget'], ids, company, workspace, revision)
    evidence['historical_sage'] = imports.verify_historical(conn,plan['historical_sage'],ids,company)
    if b.state_digest(marker.get('historical_sage')) != b.state_digest(plan['report']['historical_sage']) or b.state_digest(marker.get('historical_sage_readback')) != b.state_digest(evidence['historical_sage']):
        raise ValueError('Preuve Sage historique divergente.')
    evidence['migration_readback'] = migration.verify(conn, plan, ids, company)
    evidence['reference_rows_verified'] = evidence['migration_readback']['reference_rows_verified']
    from . import normalized_allocation_links
    allocation_links=normalized_allocation_links.verify(conn,state,workspace,revision,company,plan['legacy']['company_links']['company_source_id'])
    if marker.get('allocation_link_readback')!=allocation_links:
        raise ValueError('Analytical mapping readback differs from manifest')
    evidence['allocation_links']=allocation_links
    if conn.execute(text('SELECT count(*) FROM accounting.journal_entry WHERE company_id=:c'), {'c': company}).scalar_one():
        raise ValueError('Ecriture officielle inattendue dans la copie.')
    # Read from verified SQL in the same transaction. Reverse-map dimension IDs
    # per table (numeric identities can overlap across tables).
    reverse = {(r['target_table'], r['target_id']): r['source_id'] for r in rows}
    def source_id(table, value):
        return None if value is None else reverse[(table, value)]
    items = conn.execute(text('''SELECT e.accounting_date,e.journal_code,e.entry_number,e.reversal_of,
      l.source_entry_id,l.source_line_id,l.line_number,l.account_code,l.account_id,l.debit,l.credit,
      l.establishment_id,l.project_id,l.cost_center_id
      FROM ledger_projection.line l JOIN ledger_projection.entry e
        ON (e.workspace_id,e.company_id,e.revision,e.source_entry_id)=(l.workspace_id,l.company_id,l.revision,l.source_entry_id)
      WHERE l.workspace_id=:w AND l.company_id=:c AND l.revision=:r
      ORDER BY e.accounting_date,e.source_entry_id,l.line_number LIMIT :lim OFFSET :off'''),
      {**params, 'c': company, 'lim': journal_limit, 'off': journal_offset}).mappings().all()
    journal = []
    for item in items:
        row = dict(item)
        for field, table in {'account_id':'accounting.account', **ledger.AXES}.items():
            row[field] = source_id(table, row[field])
        row['accounting_date'] = str(row['accounting_date'])
        for key in ('debit','credit'):
            row[key] = format(Decimal(str(row[key])), 'f')
        journal.append(row)
    comparisons = []
    for report in plan['budget']['comparisons']:
        q = report['request']
        got = budget.read_comparison(conn, workspace, revision, company, ids[q['scenario_id']], ids[q['period_id']], ids[report['year_id']], q['plan_type'], q['budget_scope'])
        entries = []
        for key, (bv, av) in got.items():
            aid, pid, cc = [source_id(t, i) for t,i in zip(('accounting.account','core.project','core.cost_center'), key)]
            actual = None if av is None else av[0] - av[1]
            planned = None if bv is None else bv[0]
            delta = None if actual is None or planned is None else actual - planned
            fmt = lambda x: None if x is None else format(x, 'f')
            entries.append(dict(account_id=aid,project_id=pid,cost_center_id=cc,budget=fmt(planned),actual=fmt(actual),delta=fmt(delta),
                                budget_id=None if bv is None else bv[1],budget_source_status=None if bv is None else bv[2],
                                actual_debit=None if av is None else fmt(av[0]),actual_credit=None if av is None else fmt(av[1]),
                                actual_line_ids=[] if av is None else list(av[2])))
        entries.sort(key=lambda x:(x['account_id'],x['project_id'] or '',x['cost_center_id'] or ''))
        comparisons.append({'request':q,'rows':entries})
    return {'scope':'verified_combined_recipe_read_only','workspace_id':workspace,'source_revision':revision,'source_state_sha256':digest,
            'evidence':evidence,'journal':journal,'journal_offset':journal_offset,'journal_limit':journal_limit,
            'journal_total':evidence['line_rows'],'next_offset':journal_offset+len(journal) if journal_offset+len(journal)<evidence['line_rows'] else None,
            'comparisons':comparisons,'currency':'MAD','source_of_truth':'pilot_register','official_posting':False,
            'complete_migration':False,'production_authorized':False,'http_enabled':False}


def read_source(path, wid):
    # An explicitly selected consistent SQLite backup, not the live DB.
    path = Path(path).resolve(strict=True)
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro', uri=True)) as conn:
        conn.execute('PRAGMA query_only=ON')
        conn.execute('BEGIN')
        verify_source(conn)
        row = conn.execute('SELECT revision,state FROM pilot_workspaces WHERE id=?',(wid,)).fetchone()
        if row is None: raise ValueError('Dossier source absent.')
        return row['revision'],json.loads(row['state'])


def run(source, wid, *, offset=0, limit=100):
    if os.getenv('DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST') != '1':
        raise ValueError('Autorisation explicite de recette requise.')
    url = recipe_url(os.environ['DIAVIFIN_UNIFIED_READER_URL'])
    revision,state = read_source(source,wid)
    engine = create_engine(url, poolclass=NullPool, hide_parameters=True, connect_args={'connect_timeout':5})
    try:
        with engine.begin() as conn:
            conn.execute(text('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY'))
            conn.execute(text("SET LOCAL statement_timeout='15s'"))
            conn.execute(text("SET LOCAL lock_timeout='2s'"))
            if conn.execute(text('SELECT current_database()')).scalar_one()!=url.database or conn.execute(text("SELECT count(*) FROM pg_class cl JOIN pg_namespace n ON n.oid=cl.relnamespace WHERE n.nspname='public' AND left(cl.relname,6)='pilot_'")).scalar_one():
                raise ValueError('Base de recette normalisee requise.')
            result = read_verified(conn,state,wid,revision,journal_offset=offset,journal_limit=limit)
        r2,s2 = read_source(source,wid)
        if (r2,b.state_digest(s2)) != (revision,b.state_digest(state)):
            raise ValueError('Copie source modifiee pendant la lecture.')
        return result
    finally:
        engine.dispose()


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--source',type=Path,required=True);p.add_argument('--workspace',required=True)
    p.add_argument('--report',type=Path,required=True);p.add_argument('--offset',type=int,default=0);p.add_argument('--limit',type=int,default=100)
    a=p.parse_args()
    try:
        if a.report.exists():raise ValueError('Rapport existant.')
        result=run(a.source,a.workspace,offset=a.offset,limit=a.limit)
        # Private new file, no overwrite or symlink following. No rows in stdout.
        payload=json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False)+'\n'
        fd=os.open(a.report,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        with os.fdopen(fd,'w',encoding='utf-8') as f:f.write(payload)
        print('Lecture de recette reconciliee ; rapport prive ; production_authorized=false')
        return 0
    except Exception as exc:
        print('Lecture de recette bloquee ; aucun resultat valide restitue. Type : '+type(exc).__name__)
        return 1

if __name__=='__main__':raise SystemExit(main())
