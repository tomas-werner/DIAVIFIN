"""One nonempty authenticated round trip per standard form, synthetic data only.

The pilot workspace, controlled ledger and allocation APIs are exercised under
their existing roles. This test never grants generic or normalized SQL writes.
"""
import argparse
from copy import deepcopy
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sqlalchemy import select
from backend import grid_query
from tests.test_records import BASE, H, TestClient, app, c, row
from tests.recipe_storage_v51 import isolated_pilot


def fixture(forms):
    state = c.empty_state()
    rows = state['rows']

    def add(form_code, rid, **values):
        company = 'co' if forms[form_code].get('company') else ''
        year = 'fy' if company and form_code not in c.PERMANENT_FORMS else ''
        rows.setdefault(form_code, []).append(row(rid, values, company, year))

    start, end = '2026-01-01', '2026-12-31'
    day, due = '2026-02-20', '2026-03-01'
    year = dict(start_date=start, end_date=end)
    period = dict(period_id='p')
    mad = dict(currency_code='MAD', fx_rate_to_base='1')
    plan = dict(scenario_id='scenario')
    axes = dict(project_id='project', cost_center_id='center')
    add('core.company', 'co', code='TEST', legal_name='Immobilier fictif', country_code='MA',
        accounting_standard='CGNC', currency_code='MAD', active=True)
    add('core.fiscal_year', 'fy', label='2026', **year)
    add('core.period', 'p', fiscal_year_id='fy', label='2026', period_type='year', **year)
    add('core.establishment', 'office', code='E1', name='Agence fictive')
    add('core.cost_center', 'center', code='CC1', name='Construction')
    add('core.project', 'project', code='P1', name='Projet fictif', establishment_id='office',
        cost_center_id='center', budget='200')
    add('core.shareholder', 'holder', name='Actionnaire fictif', shareholder_type='corporate', valid_from=start)
    add('core.director', 'director', full_name='Direction fictive', function_title='Direction')
    add('core.participation', 'stake', investee_name='Entité fictive', ownership_ratio='0.5', valid_from=start)
    add('documents.document', 'doc', document_type='other', title='Notice fictive',
        file_name='notice.txt', storage_key='synthetic/notice.txt')
    add('imports.batch', 'batch', format='csv', target_code='accounting.account')
    add('imports.row_error', 'err', batch_id='batch', row_number=1, error_code='MISSING', message='Champ vide')
    for rid, code, name, nature in [('bank', '5141000000', 'Banque', 'asset'),
                                    ('client', '3421000000', 'Clients', 'asset'),
                                    ('cost', '6111000000', 'Achats', 'expense')]:
        add('accounting.account', rid, code=code, name=name, active=True, nature=nature, account_class=code[0])
    add('accounting.journal', 'journal', code='BQ', name='Banque', journal_type='bank', active=True)
    add('accounting.mapping_rule', 'rule', account_id='cost', statement_type='income_statement',
        line_code='PURCHASES', mapping_version=1, valid_from=start)
    add('accounting.balance_snapshot', 'bal', **period, label='Balance', revision=1)
    add('accounting.statement_snapshot', 'st', **period, label='CPC', revision=1)
    for rid, debit, credit in [('bank', '150', '0'), ('client', '0', '150')]:
        add('accounting.balance_line', 'bal-'+rid, snapshot_id='bal', account_id=rid,
            opening_debit='0', opening_credit='0', movement_debit=debit, movement_credit=credit,
            closing_debit=debit, closing_credit=credit)
    add('accounting.statement_line', 'expense', snapshot_id='st', statement_type='income_statement',
        line_code='PURCHASES', line_label='Achats', amount='150', side='expense', unit='MAD')
    add('accounting.analysis_basis', 'basis', **period, statement_snapshot_id='st', balance_snapshot_id='bal')
    add('accounting.adjustment', 'adj', **period, account_id='cost', original_amount='150',
        adjusted_amount='155', reason='Retraitement fictif')
    add('operations.party', 'party', code='0000000012', legal_name='Tiers fictif', is_customer=True, account_id='client', active=True)
    add('operations.item', 'item', code='A1', name='Article', item_type='product', unit='u')
    add('operations.contract', 'contract', party_id='party', reference='C1', contract_type='sale', start_date=start, **mad)
    for rid, kind, amount in [('i1', 'invoice', '150'), ('i2', 'invoice', '100'), ('cn', 'credit_note', '10')]:
        add('operations.invoice', rid, **period, party_id='party', direction='sale', invoice_number=rid,
            invoice_kind=kind, invoice_date='2026-02-01', due_date=due, **mad)
        add('operations.invoice_line', 'line-'+rid, invoice_id=rid, line_number=1, label='Prestation',
            quantity='1', unit_price=amount, discount_rate='0', tax_rate='0')
    add('operations.invoice_due', 'due', invoice_id='i1', due_date=due, amount='150', sequence_no=1)
    add('operations.order_header', 'order', party_id='party', order_number='O1', direction='sale', order_date=start, **mad)
    add('operations.order_line', 'orderline', order_id='order', line_number=1, item_id='item', quantity='1', unit_price='150')
    add('operations.delivery', 'delivery', order_line_id='orderline', delivery_date=day, quantity='1', reference='B1')
    add('operations.receivable_issue', 'issue', invoice_id='i2', assessment_date=due, issue_type='dispute', reason='Écart fictif')
    add('treasury.bank_account', 'ba', code='BQ', bank_name='Banque fictive', account_label='Courant', account_id='bank', **mad)
    add('treasury.bank_statement', 'bs', bank_account_id='ba', start_date='2026-02-01',
        end_date='2026-02-28', opening_balance='0', closing_balance='150', **period)
    add('treasury.bank_transaction', 'bt', statement_id='bs', line_number=1, operation_date=day,
        original_label='Chèque 000123', debit='0', credit='150', reported_balance='150')
    add('treasury.cash_account', 'cash', code='CA', label='Caisse', **mad)
    add('treasury.payment', 'pay', **period, payment_date=day, direction='incoming', method='cheque',
        amount='150', party_id='party', payment_state='cleared', cleared_on=day, payment_reference='CH1',
        bank_account_id='ba', bank_transaction_id='bt', cheque_number='000123', **mad)
    add('treasury.cheque', 'cheque', payment_id='pay', cheque_number='000123', state='cleared')
    add('operations.warehouse', 'warehouse', code='W1', name='Dépôt', establishment_id='office')
    stock = dict(item_id='item', warehouse_id='warehouse', unit_cost='50', **period)
    add('operations.stock_movement', 'move', **stock, movement_date=day, movement_type='in', quantity='2')
    add('operations.stock_count', 'count', **stock, count_date=due, expected_quantity='2', actual_quantity='2', valuation_method='fifo')
    add('treasury.financing', 'loan', reference='EM1', lender='Banque fictive', financing_type='loan',
        authorized_amount='1000', start_date=start, **mad)
    add('treasury.debt_schedule', 'instalment', financing_id='loan', due_date=due, principal_due='20')
    add('treasury.payment', 'repay', **period, payment_date=due, direction='outgoing', method='transfer',
        bank_account_id='ba', amount='20', party_id='party', payment_state='pending', payment_reference='V1', **mad)
    add('treasury.debt_payment', 'repayment', schedule_id='instalment', payment_id='repay')
    add('treasury.guarantee', 'guarantee', guarantee_type='bank', direction='given', amount='50', **mad)
    add('treasury.covenant', 'covenant', financing_id='loan', indicator_code='DSCR', operator='>=', threshold='1', measurement_date=day)
    add('operations.fixed_asset', 'asset', asset_code='FA1', name='Matériel', category='equipment',
        acquisition_date=start, acquisition_cost='300')
    add('operations.asset_movement', 'asset-move', asset_id='asset', **period, movement_date=day, movement_type='depreciation', amount='10')
    add('operations.sales_detail', 'sale-detail', **period, sale_date=day, quantity='1', unit_price='150', net_revenue='150', **mad)
    add('operations.cost_detail', 'cost-detail', **period, cost_date=day, cost_type='direct', label='Achat', amount='50', **mad)
    add('operations.hr_metric', 'hr', **period, employee_category='Cadres', headcount=2, **mad)
    add('tax.obligation', 'vat', tax_code='TVA', regime='normal', frequency='monthly', valid_from=start)
    add('tax.return_header', 'return', obligation_id='vat', **period, filing_due_date=due)
    add('tax.vat_detail', 'tax', **period, direction='output', net_base='100', vat_rate='0.2', vat_amount='20')
    add('tax.income_tax_adjustment', 'is', **period, adjustment_type='addition', amount='5', reason='Simulation')
    add('tax.tax_payment', 'vat-payment', obligation_id='vat', return_id='return', **period, due_date=due, expected_amount='20')
    add('tax.tax_audit', 'audit', **period, audit_type='internal')
    add('legal.agreement', 'agreement', reference='L1', agreement_type='lease', subject='Bail fictif')
    add('legal.compliance_obligation', 'legal', obligation_type='filing', label='Dépôt', due_on=due)
    add('legal.assembly', 'assembly', assembly_type='ordinary', meeting_date=due, decision_summary='Exemple')
    add('legal.litigation', 'case', reference='L2', subject='Litige fictif')
    add('strategy.business_model', 'model', **period, value_proposition='Logements')
    add('strategy.market_observation', 'market', **period, market_name='Marché fictif')
    add('strategy.assessment', 'assessment', **period, framework='SWOT', category='strength', factor='Qualité')
    add('strategy.objective', 'objective', **period, code='O1', label='Réduction des délais')
    add('strategy.action_plan', 'action', objective_id='objective', action_label='Revue')
    add('risk.register', 'risk', **period, code='R1', category='Crédit', label='Impayé',
        probability='0.5', impact_level='3', residual_probability='0.2', residual_impact_level='2')
    add('risk.control', 'control', risk_id='risk', code='CTRL', label='Relance')
    add('risk.control_test', 'result', **period, control_id='control', tested_on=day, result='pass')
    add('risk.incident', 'incident', risk_id='risk', occurred_on=day, label='Retard')
    add('risk.mitigation', 'mitigation', risk_id='risk', action_label='Rappel', due_on=due)
    add('risk.scorecard', 'score', **period, model_code='M1', label='Risque client', methodology='Pondération')
    add('risk.score_criterion', 'criterion', scorecard_id='score', indicator_code='DELAY', weight='1')
    add('planning.scenario', 'scenario', code='B26', label='Budget fictif', scenario_type='base', revision=1, **year)
    add('planning.assumption', 'input', **plan, **period, code='DF_PLAN_SALES', numeric_value='150',
        label='Ventes', unit='MAD', justification='Hypothèse fictive')
    add('planning.budget_line', 'budget', **plan, **period, account_id='cost', plan_type='budget', amount='200', **axes, **mad)
    add('planning.revenue_driver', 'revenue', **plan, **period, quantity='1', unit_price='150', **mad)
    add('planning.cost_driver', 'driver', **plan, **period, label='Achats', cost_type='variable', **mad)
    add('planning.working_capital_driver', 'wc', **plan, **period, inventory_days='10')
    add('planning.capex_plan', 'capex', **plan, label='Matériel', planned_date=due, amount='50', **mad)
    add('planning.financing_plan', 'finplan', **plan, label='Crédit', financing_type='loan', draw_date=due, amount='100', **mad)
    add('planning.cash_flow_plan', 'cf', **plan, **period, expected_date=due, flow_class='operating',
        direction='incoming', label='Encaissement', amount='150', **mad)
    add('planning.simulation_run', 'run', **plan, method='scenario')
    add('valuation.model', 'valuation', **plan, **period, code='V1', version_no=1, method='dcf', valuation_date=start)
    add('valuation.cash_flow', 'fcf', model_id='valuation', flow_date=end, flow_type='fcff', amount='50', **mad)
    add('valuation.comparable', 'peer', model_id='valuation', comparable_name='Pair fictif',
        observed_on=day, source_reference='Test', **mad)
    add('valuation.adjustment', 'correction', model_id='valuation', label='Dette', amount='50', reason='Simulation')
    add('sector.property_program', 'program', project_id='project', program_code='PR1', name='Programme fictif')
    add('sector.property_unit', 'unit', program_id='program', unit_code='A01', label='Appartement',
        state='reserved', land_title='TF-TEST', list_price='1000', estimated_cost='700')
    add('sector.property_sale', 'sale', unit_id='unit', buyer_party_id='party', agreed_price='1000',
        reservation_on='2026-02-01', expected_advance='150', advance_due_on=due, state='reserved')
    add('sector.property_payment', 'deposit', sale_id='sale', payment_category='advance',
        received_amount='0', expected_amount='150')
    add('sector.project_progress', 'progress', project_id='project', **period, label='Fondations', measured_on=day)
    add('sector.production_metric', 'production', **period, item_id='item', metric_date=day)
    add('sector.service_metric', 'service', **period, project_id='project')
    add('sector.intercompany_transaction', 'interco', **period, counterparty_company_id='B',
        transaction_type='sale', reference='IC1', transaction_date=day, amount='100', **mad)
    add('reference.economic_observation', 'economic', indicator_code='IDX', indicator_label='Indice fictif',
        observed_on=day, value='100', unit='points', source_reference='Test')
    add('reference.exchange_rate', 'rate', base_currency='EUR', quote_currency='MAD', rate_date=day,
        rate='10', source_reference='Taux fictif')
    add('reporting.analysis_note', 'note', **period, module_code='planning', subject='Écart', finding='Observation fictive')
    add('reporting.kpi_definition', 'kpi', code='SALES', label='Ventes', unit='MAD', formula_description='Somme')
    add('reporting.kpi_result', 'metric', **period, kpi_definition_id='kpi', calculation_status='ok')
    add('reporting.report_snapshot', 'report', **period, report_code='TEST', revision=1, label='Rapport fictif')
    add('workflow.task', 'task', module_code='planning', label='Réviser le budget', status='open')
    add('workflow.review_event', 'review', entity_schema='planning', entity_table='budget_line',
        record_id='budget', new_status='draft')
    add('local.group', 'group', name='Groupe fictif', code='G')
    add('local.sector', 'sector', name='Immobilier')
    add('local.collaborator', 'staff', code='T1', name='Collaborateur fictif')
    add('workflow.mission', 'mission', code='M1', label='Audit fictif', status='open')
    add('workflow.work_log', 'log', task_id='task', collaborator_id='staff', work_date=day, summary='Revue')
    add('reporting.dashboard_template', 'template', code='DASH_TEST', label='Pilotage', revision=1,
        config=json.dumps(dict(metrics=['SALES'], custom=[])))
    for entity in ('A', 'B'):
        add('local.group_package', 'pack-'+entity, **period, group_code='G', entity_code=entity,
            entity_label='Entité '+entity, currency_code='MAD', source_reference='Liasse fictive',
            assets='1000', liabilities='600', equity='400', revenue='500', expenses='400',
            internal_receivables='100', internal_payables='100', internal_revenue='100', internal_expenses='100')
    add('local.group_elimination', 'elim', **period, group_code='G', reference='IC1',
        entity_a='A', entity_b='B', kind='balance', amount='100')
    return state


def check_author_boundaries(admin, editor, viewer, outside, url, current, forms):
    """One full save and one mixed batch per form, on a fresh synthetic workspace."""
    from backend.entry_controls import validate_record_authors
    from fastapi import HTTPException

    # An unmodified legacy attribute can survive an unrelated value edit. Source
    # references in values never supply the author of the current transaction.
    prior = dict(id='legacy', actor_id=True, values={'actor_id': 'source'})
    legacy = {'legacy': ('workflow.review_event', prior)}
    validate_record_authors(legacy, {'legacy': ('workflow.review_event', dict(prior, values={'actor_id':'other'}))})
    validate_record_authors({}, {'event': ('workflow.review_event', {'values': {'actor_id': 'source'}})})
    for altered in (dict(prior, actor_id=1), dict(prior, author_id=None), {'id':'legacy', 'values':{}}):
        try:
            validate_record_authors(legacy, {'legacy': ('workflow.review_event', altered)})
        except HTTPException as error:
            assert error.status_code == 422
        else:
            raise AssertionError('Changed historical author metadata was accepted')
    before = current()
    rev = before['revision']
    def change(code):
        item = deepcopy(before['state']['rows'][code][0])
        item['version'] += 1
        return dict(form_code=code, record=item, expected_revision=before['row_revisions'][item['id']])
    def refused(response, code):
        assert response.status_code == 422, (code, response.status_code)
        assert response.json()['detail'] == 'Auteur de la ligne réservé au serveur.', code
    # New rows, including a null identity, must not acquire client metadata.
    new = row('new-office', {'code':'E9','name':'Fictif'}, 'co')
    new['created_by'] = None
    create = dict(form_code='core.establishment', record=new)
    body = dict(base_revision=rev, changes=[create])
    refused(editor.patch(url+'/records', headers=H, json=body), 'create')
    assert viewer.patch(url+'/records', headers=H, json=body).status_code == 403
    assert outside.patch(url+'/records', headers=H, json=body).status_code == 404
    snapshot = deepcopy(before['state'])
    for code in forms:
        target = snapshot['rows'][code][0]
        assert 'actor_id' not in target
        target['actor_id'] = before['user_id']
        refused(admin.put(url, headers=H, json=dict(revision=rev, state=snapshot)), code)
        del target['actor_id']
        primary = change('core.cost_center' if code == 'core.establishment' else 'core.establishment')
        primary['record']['values']['name'] = 'Cette modification doit être annulée'
        secondary = change(code)
        secondary['record']['authorId'] = before['user_id']
        response = editor.patch(url+'/records', headers=H, json=dict(base_revision=rev, changes=[primary, secondary]))
        if code in ('core.company','core.fiscal_year'):
            assert response.status_code == 422 and 'sauvegarde complète' in response.json()['detail']
        else:
            refused(response, code)
        assert outside.get(url+'/records/'+target['id']+'/history').status_code == 404
    assert current() == before


def check_special_history(wid):
    """A shifted event can agree with the current index but not its source."""
    from backend.migrate_records import verify_all
    from backend.pilot_repository import verify_head, verify_history
    from tools.v5_rc061_migration import SEPARATE
    from sqlalchemy import update

    assert len(SEPARATE) == 9
    assert verify_all()['workspaces'] == 1
    ev, idx = c.record_events, c.record_index
    checked = []
    for form in sorted(SEPARATE):
        # One fictitious record per path. Nothing in this transaction persists.
        with c.engine().connect() as conn:
            c.serialize_workspace(conn, wid)
            space = conn.execute(select(c.spaces).where(c.spaces.c.id == wid)).mappings().one()
            original = conn.execute(select(ev).where(
                ev.c.workspace_id == wid, ev.c.form_code == form)).mappings().one()
            later = original['revision'] + 1
            actor = conn.execute(select(c.versions.c.actor_id).where(
                c.versions.c.workspace_id == wid, c.versions.c.revision == later)).scalar_one()
            rid = original['record_id']
            assert conn.execute(update(ev).where(ev.c.workspace_id == wid,
                ev.c.record_id == rid).values(revision=later, actor_id=actor)).rowcount == 1
            assert conn.execute(update(idx).where(idx.c.workspace_id == wid,
                idx.c.record_id == rid).values(revision=later)).rowcount == 1
            assert verify_head(conn, space)[rid] == later
            try:
                verify_history(conn, space)
            except ValueError as exc:
                assert 'Historique incomplet' in str(exc)
                checked.append(form)
            else:
                raise AssertionError('Misdated event accepted for ' + form)
            conn.rollback()
    assert verify_all()['workspaces'] == 1
    return checked


def exercise(*, verify_authors=False):
    forms = {f['code']: f for f in grid_query.catalog()['forms']}
    assert len(forms) == 115
    users, clients = {}, {}
    for role in ('admin', 'editor', 'viewer', 'outside'):
        login = 'fixture-' + role
        password = 'Synthetic-only-1!'
        users[role] = c.create_account(login, 'Synthetic '+role, password, role == 'admin')
        clients[role] = TestClient(app)
        clients[role].post(BASE+'/login', headers=H, json=dict(login=login, password=password)).raise_for_status()
    admin, editor, viewer, outside = clients.values()
    wid = admin.post(BASE+'/admin/workspaces', headers=H, json={'label': 'Dossier fictif'}).json()['id']
    url = BASE+'/workspaces/'+wid
    for role in ('editor', 'viewer'):
        admin.put(BASE+'/admin/workspaces/'+wid+'/members', headers=H,
                  json=dict(user_id=users[role], role=role)).raise_for_status()

    def post(client, route, payload, expected=200):
        r = client.post(url+route, headers=H, json=payload)
        assert r.status_code == expected, (route, r.status_code, r.text[:300])
        return r.json()

    def current():
        r = viewer.get(url)
        r.raise_for_status()
        return r.json()

    def save(client, revision, state, expected=200):
        r = client.put(url, headers=H, json=dict(revision=revision, state=state))
        assert r.status_code == expected, (r.status_code, r.text[:300])

    state = fixture(forms)
    template = state['rows'].pop('reporting.dashboard_template')
    save(viewer, 0, state, 403)
    save(outside, 0, state, 404)
    save(editor, 0, state)
    state['rows']['reporting.dashboard_template'] = template
    save(editor, 1, state, 403)
    save(admin, 1, state)
    policy = dict(revision=2, general_length=10, party_length=10, source_reference='Synthetic only')
    preview = post(admin, '/account-code-policy/preview', policy)
    assert preview['can_activate'], preview['diagnostic']
    post(admin, '/account-code-policy/activate', dict(policy, confirm=True, preview_digest=preview['digest']))
    for code, bad in [('operations.party', 12), ('accounting.account', '5141')]:
        copy = deepcopy(current()['state'])
        copy['rows'][code][0]['values']['code'] = bad
        save(editor, 3, copy, 409)
    # Managed ledger and allocations may only be produced via the dedicated APIs.
    entry = dict(revision=3, year_id='fy', period_id='p', journal_id='journal', accounting_date='2026-02-20',
                 piece_reference='CH1', entry_number='BQ001', label='Encaissement',
                 lines=[dict(account_id='bank', label='Banque', debit='150', credit='0', cheque_number='000123'),
                        dict(account_id='client', label='Client', debit='0', credit='150', auxiliary_code='0000000012')])
    eid = post(editor, '/accounting-ledger/entries', entry)['id']
    for who, action in [(editor, 'submit'), (admin, 'review'), (admin, 'approve')]:
        post(who, '/accounting-ledger/entries/'+eid+'/action', dict(revision=current()['revision'], action=action))
    ledger = viewer.get(url+'/accounting-ledger').json()
    assert ledger['posted_count'] == 1 and ledger['total_debit'] == ledger['total_credit'] == '150.0000'
    cur = current()
    rows = cur['state']['rows']
    line = next(r for r in rows['accounting.journal_line'] if r['values']['account_id'] == 'bank')
    rows['treasury.reconciliation'] = [row('match', dict(bank_transaction_id='bt', journal_line_id=line['id'],
        matched_on='2026-02-20', matched_amount_base='150', method='manual'), 'co', 'fy')]
    save(editor, cur['revision'], cur['state'])
    for who, status in [(editor, 'submitted'), (admin, 'reviewed'), (admin, 'approved')]:
        cur = current()
        for code in ('operations.invoice', 'operations.invoice_line', 'operations.invoice_due', 'treasury.payment'):
            for item in cur['state']['rows'][code]:
                item['status'] = status
        save(who, cur['revision'], cur['state'])
    for kind, invoice, source, due, amount in [('payment', 'i1', 'pay', 'due', '150'), ('credit', 'i2', 'cn', None, '10')]:
        post(editor, '/business-cycle/allocations', dict(revision=current()['revision'], kind=kind,
             invoice_id=invoice, source_id=source, due_id=due, year_id='fy', allocated_on='2026-02-20', amount=amount))

    cur = current()
    assert cur['revision'] == 13
    c.engine().dispose()
    c._engine = None
    assert current() == cur
    catalogue = viewer.get(url+'/form-center').json()
    assert catalogue['workspace_revision'] == cur['revision']
    for code, originals in state['rows'].items():
        stored = {r['id']: r['values'] for r in cur['state']['rows'][code]}
        assert stored == {r['id']: r['values'] for r in originals}, code
    # Same negative matrix on each engine. Reject the whole batch before
    # journal, history or counters can diverge from the version just reloaded.
    request = dict(form_code='operations.party', field='account_id', expected_workspace_revision=13)
    choices = post(editor, '/remote-grid/references', request)
    assert [(item['code'], item['party_role']) for item in choices['items']] == [('3421000000', 'customer')]
    post(viewer, '/remote-grid/references', request, 403)
    post(outside, '/remote-grid/references', request, 404)
    post(editor, '/remote-grid/references', dict(request, expected_workspace_revision=12), 409)
    party = dict(code='0000000234', legal_name='Test', is_customer='true', is_supplier='false', account_id='client')
    for account in ('bank', 'cost', 'absent', None):
        body = dict(form_code='operations.party', expected_workspace_revision=13,
                    changes=[dict(values=party),dict(values=dict(party,code='0000000235',account_id=account))])
        post(editor, '/remote-grid/batch', body, 422)
    assert current() == cur
    counts = {}
    locked = set()
    for form in catalogue['forms']:
        code = form['code']
        expected = {r['id']: r for r in cur['state']['rows'][code]}
        assert expected and form['activity'][0]['active'] == len(expected), code
        required = {field['key'] for field in forms[code]['fields'] if field.get('required')}
        for rec in expected.values():
            assert all(rec['values'].get(k) not in ('', None) for k in required), (code, required - set(rec['values']))
        query = dict(form_code=code, details=True, expected_workspace_revision=cur['revision'])
        if form['requires_year']:
            query['year_id'] = 'fy'
        page = post(viewer, '/records/query', query)
        assert page['total'] == len(expected)
        assert {rec['record']['id']: rec['record'] for rec in page['records']} == expected, code
        assert all(rec['revision'] == cur['row_revisions'][rec['record']['id']] for rec in page['records'])
        counts[code] = len(expected)
        if form['sql_metadata_missing']:
            locked.add(code)
            post(editor, '/remote-grid/batch', dict(form_code=code, expected_workspace_revision=cur['revision'],
                 changes=[dict(values={'name': 'Forbidden'})]), 422)
    assert len(locked) == 8
    report = post(viewer, '/form-center/review', dict(expected_revision=cur['revision']))
    assert {x['form']:x['active'] for x in report['forms']} == counts
    assert {x['form'] for x in report['forms'] if x['protected']} == locked
    assert not report['issues'], report['findings'][:10]
    assert counts.keys() == forms.keys() and cur == current()
    if verify_authors:
        check_author_boundaries(admin, editor, viewer, outside, url, current, forms)
    post(viewer, '/records/query', dict(query, expected_workspace_revision=0), 409)
    post(outside, '/records/query', query, 404)
    with c.engine().connect() as conn:
        versions = dict(conn.execute(select(c.versions.c.revision, c.versions.c.actor_id)
                        .where(c.versions.c.workspace_id == wid)).all())
        events = conn.execute(select(c.record_events).where(c.record_events.c.workspace_id == wid)).mappings().all()
        assert set(versions) == set(range(14))
        assert all(event['actor_id'] == versions[event['revision']] for event in events)
        assert {event['record_id'] for event in events} == set(cur['row_revisions'])
        by_admin = {0, 2, 3, 6, 7, 10, 11}
        for revision, actor in versions.items():
            assert actor == users['admin' if revision in by_admin else 'editor'], revision
    special = check_special_history(wid)
    assert current() == cur
    return dict(status='PASS', special_history_rejections=special, forms=len(counts), rows=sum(counts.values()), revisions=cur['revision'], initial_creation=True,
                events=len(events), counts=counts, grid_rejections=sorted(locked), normalized_writes=False)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--postgres', action='store_true')
    with isolated_pilot('v51-forms', parser.parse_args().postgres) as engine:
        result = exercise(verify_authors=True)
        print(json.dumps(dict(engine=engine, author_checks=dict(full_saves=115, mixed_batches=115,
              context_only=2, outside_history=115, unchanged=True), **result), sort_keys=True))
