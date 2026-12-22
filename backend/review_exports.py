"""Tabular exports of recomputed, authorized review results only."""
from .pilot_budget_exports import download, fields, finish


def _calendar(report, *, historical=False):
    grid = report['monthly_coverage']
    months = ['m_' + m.replace('-', '_') for m in grid['months']]
    common = ('plan_type account_code account_name project_code cost_center_code '
              'account_id project_id cost_center_id')
    schemas = dict(
        Source=fields('workspace_id company_id scenario_id scenario_code status fingerprint preview_digest currency',
                      integer='revision scenario_revision line_count missing_cells incomplete_rows explicit_zeros',
                      boolean='coverage_certified'),
        Calendar=fields(common, money=' '.join(months + ['entered_total']), integer='missing'),
    )
    if historical:
        schemas['Source']['receipt_digest'] = schemas['Source'].pop('preview_digest')
    proof = 'receipt_digest' if historical else 'preview_digest'
    source = dict(workspace_id=report['workspace_id'], company_id=report['company_id'],
                  **{proof:report['digest']}, currency='MAD',
                  **{k:report[k] for k in ('scenario_id','scenario_code','status','fingerprint',
                                          'revision','scenario_revision','line_count')},
                  **{k:grid[k] for k in ('missing_cells','incomplete_rows','explicit_zeros','coverage_certified')})
    rows = []
    for row in grid['rows']:
        entry = dict(row)
        entry.update(zip(months, entry.pop('amounts'), strict=True))
        rows.append(entry)
    return schemas, dict(Source=[source], Calendar=rows)


def budget_download(wid,cid,report,fmt):
    schemas,tables = _calendar(dict(report, workspace_id=wid, company_id=cid))
    dataset = finish('calendrier_budget', schemas, tables,
                     ['Une ligne par plan, compte, projet et centre observés dans le scénario.'],
                     'Montants signés en MAD. Un champ vide indique une absence. Le total additionne '
                     'les seules saisies. Les postes entièrement absents ne sont pas dénombrés. '
                     'Cet export de la version courante ne certifie aucune approbation.')
    return download(dataset, fmt)


def approval_download(receipt, grid):
    from datetime import datetime, timezone
    report = dict(receipt, monthly_coverage=grid, status='approved',
                  scenario_code=receipt['scenario']['values']['code'],
                  revision=receipt['approved_workspace_revision'], line_count=len(receipt['lines']))
    schemas,tables = _calendar(report,historical=True)
    schemas['Circuit'] = fields('action actor_id date_utc policy_digest',
                               integer='revision policy_version line_count')
    tables['Circuit'] = []
    for event in receipt['timeline']:
        item = dict(event)
        item['date_utc'] = datetime.fromtimestamp(item.pop('created'),timezone.utc).isoformat()
        tables['Circuit'].append(item)
    dataset = finish('justificatif_budget', schemas, tables,
                     ['Circuit contient les étapes de la même version approuvée.',
                      'Source.receipt_digest correspond au justificatif JSON historique.'],
                     'Montants signés en MAD et références à la date d’approbation. '
                     'Un champ vide indique une absence. Ce justificatif ne certifie '
                     'ni la couverture de chaque mois ni une signature électronique.')
    return download(dataset,'xlsx')


def balance_download(wid, report, fmt, *, piece_gaps=None):
    from .modules.accounting.application.balance_csv import FIELDS
    statuses = 'account_id local_code external_code state'
    sources = ('local','external','difference')
    measures = ' '.join(source+'_'+field for source in sources for field in FIELDS)
    metadata = ('company_id year_id period_id target_dossier currency mapping_reference '
                'evidence_reference source_sha256 request_sha256 sha256')
    counts = 'revision posted_entries pending_entries uncontrolled_records posted_not_attested_in_sage'
    schemas = dict(
        Source=fields('workspace_id input_format file_sha256 blockers '+metadata,
                      integer=counts, boolean='match_on_declared_scope identical_codes_confirmed saved official_posting',
                      dates='start end'),
        Balance=fields(statuses, money=measures),
        Totals=fields('source', money=' '.join(FIELDS)),
        IdentityPairs=fields('source_id external_code'),
    )
    source = dict(workspace_id=wid, input_format=report.get('input_format','json'),
                  file_sha256=report.get('file_sha256'), blockers=', '.join(report['blockers']),
                  identical_codes_confirmed=report.get('identical_codes_confirmed',False),
                  **{k:report[k] for k in (metadata+' '+counts+' start end match_on_declared_scope saved official_posting').split()})
    rows = []
    for row in report['rows']:
        entry = {k:row[k] for k in statuses.split()}
        for name in sources:
            for field in FIELDS:
                entry[name+'_'+field] = row[name][field] if row[name] is not None else None
        rows.append(entry)
    totals = [dict(source=k, **report[k+'_totals']) for k in ('local','external')]
    tables = dict(Source=[source], Balance=rows, Totals=totals, IdentityPairs=report.get('identical_pairs',[]))
    if 'journal_source' in report:
        schemas['Journal'] = fields('encoding opening_code', dates='first_date last_date',
                                    integer='lines accounts opening_lines piece_groups blank_reported_balance')
        tables['Journal'] = [report['journal_source']]
    if 'piece_check' in report:
        from .sage_exchange import digest
        check=report['piece_check']
        if piece_gaps is None or len(piece_gaps)!=check['gap_count'] or digest(piece_gaps)!=check['gaps_sha256']:
            raise ValueError('Incomplete piece report')
        schemas['PieceCheck']=fields('gaps_sha256',integer='matched_lines local_only external_only unresolved gap_count')
        schemas['JournalPairs']=fields('source_id external_code')
        schemas['UnmappedJournals']=fields('source_id')
        schemas['PieceGaps']=fields('journal piece account',money='debit credit',integer='local_count external_count',
                                   boolean='opening',dates='date')
        tables['PieceCheck']=[{k:check[k] for k in schemas['PieceCheck']}]
        tables['JournalPairs']=check['journals']
        tables['UnmappedJournals']=[dict(source_id=j) for j in check['missing_journals']]
        tables['PieceGaps']=piece_gaps
    dataset = finish('controle_balance', schemas, tables,
                     ['IdentityPairs indique les correspondances par code identique ajoutées pour ce calcul.'],
                     'Écarts en MAD calculés par DIAVIFIN moins la balance externe. Les cellules vides '
                     'signalent des données absentes ou non comparables. Consultez les réserves dans Source. '
                     'Aucune écriture ni attestation de transfert.')
    return download(dataset, fmt)


def diagnostic_download(wid, summary, lines, issues, *, include_ledger=False):
    """Report each flagged parsed line once, and each referenced gap only once."""
    from .sage_distribution import diagnose
    from .sage_intake import dec
    from .sage_reconciliation import analyse
    groups, anomalies = [], []
    by_line = {}

    def add_group(item):
        anomalies.append(item)
        group_id = len(groups) + 1
        for line in item['source_lines']:
            by_line[line] = group_id
        group = {k:v for k,v in item.items() if k not in ('source_lines','flags')}
        groups.append(dict(group, group_id=group_id, reasons='|'.join(item['flags'])))

    report = diagnose(lines, preview_limit=0, collect=add_group)
    totals, checks, monthly, _, review = analyse(summary, lines, anomalies)
    rows, ledger, outstanding = [], [], []
    for line in lines:
        n = line['source_line']
        if include_ledger or n in review:
            status = 'piece_equilibree'
            if n in monthly:
                status = 'detail_mensuel' if line['piece'] else 'centralisation'
            elif n in review:
                status = review[n]['reason']
            rec = dict(**{k:line[k] for k in ('source_line','date','journal','account_code','label','matching_code')},
                       piece=line['piece'] or None, debit=dec(line['debit']), credit=dec(line['credit']),
                       group_id=by_line.get(n), control_id=monthly.get(n), status=status,
                       candidate_piece=review.get(n,{}).get('candidate_piece'))
            if include_ledger:
                ledger.append(rec)
            if n in review:
                outstanding.append(rec)
        if line['piece'] and n not in by_line:
            continue
        rows.append(dict(source_line=n, group_id=by_line.get(n), control_id=monthly.get(n), date=line['date'],
                         journal=line['journal'], piece=line['piece'] or None,
                         missing_piece=not line['piece'], account_code=line['account_code'],
                         debit=dec(line['debit']), credit=dec(line['credit'])))
    if len(issues) != sum(summary['blocking_counts'].values()):
        raise ValueError('Incomplete source check')
    source = dict(workspace_id=wid, source_sha256=summary['sha256'], preview_id=summary['preview_id'],
                  period_id=summary['period_id'], currency=summary['currency'],
                  encoding=summary['encoding'], opening_code=summary['opening_code'],
                  revision=summary['workspace_revision'], parsed_lines=summary['lines'],
                  source_issues=len(issues), flagged_lines=len(rows),
                  referenced_groups=report['referenced_groups'], flagged_groups=len(groups),
                  **report['counts'])
    schemas = dict(
        Source=fields('workspace_id source_sha256 preview_id period_id currency encoding opening_code',
                      integer='revision parsed_lines source_issues flagged_lines referenced_groups flagged_groups '
                              'missing_piece_lines imbalanced_groups single_account_groups single_line_groups'),
        Groupes=fields('journal piece reasons', money='debit credit gap',
                       integer='group_id account_count line_count', dates='date'),
        Lignes=fields('journal piece account_code', money='debit credit', integer='source_line group_id control_id',
                      boolean='missing_piece', dates='date'),
        Controles=fields('issue',integer='source_line'),
    )
    detail_schema = fields('journal piece account_code label matching_code status candidate_piece',
                           integer='source_line group_id control_id', money='debit credit', dates='date')
    schemas.update(Synthese=fields(integer=' '.join(totals)),
                   Centralisations=fields('journal counter_account', dates='month_end',
                       integer='control_id detail_lines counter_lines piece_groups',
                       money='detail_debit detail_credit counter_debit counter_credit'),
                   A_verifier=detail_schema)
    tables = dict(Source=[source], Groupes=groups, Lignes=rows, Controles=issues,
                  Synthese=[totals], Centralisations=checks, A_verifier=outstanding)
    if include_ledger:
        schemas['Grand_livre'] = detail_schema
        tables['Grand_livre'] = ledger
    dataset = finish('controle_pieces', schemas, tables,
                     ['Lignes.group_id → Groupes.group_id. Les deux tables conservent les alertes brutes.',
                      'Controles.source_line indique la ligne source. Une valeur vide indique un contrôle global.',
                      'control_id relie les lignes centralisées à Centralisations. Comparer chaque sens au sens opposé.',
                      'A_verifier contient les lignes restant à justifier. candidate_piece est une piste sans fusion.'],
                     'Le contrôle porte sur les lignes lisibles. Examiner aussi Controles avant toute utilisation. '
                     'Les journaux centralisés sont rapprochés au mois. Les dates et références restent inchangées. '
                     'Aucune écriture créée. Ne pas additionner les différentes vues des mêmes lignes.')
    return download(dataset,'csv')
