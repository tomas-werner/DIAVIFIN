"""RC04: authenticated form navigation for the existing pilot register.
No new persistence, inferred write rights, SQL execution, or V5 production access.
"""
import json
from functools import lru_cache
from pathlib import Path
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from . import collaboration as c, remote_grid as grid, grid_query as g
from . import register_review

router = APIRouter(prefix='/api/collab', tags=['form-center'])
ROOT = Path(__file__).resolve().parents[1]
# Explicit navigation only. Destination endpoints retain their own access checks.
WINDOWS = {
    'documents.document': ('vault', 'Coffre documentaire'),
    'core.fiscal_year': ('accounting-reference', 'Referentiels comptables'),
    'core.period': ('accounting-reference', 'Referentiels comptables'),
    'imports.batch': ('import-center', 'Centre des importations'),
    'imports.row_error': ('import-center', 'Centre des importations'),
    'accounting.account': ('accounting-reference', 'Referentiels comptables'),
    'accounting.journal': ('accounting-reference', 'Referentiels comptables'),
    'accounting.mapping_rule': ('statement-builder', 'Etats financiers'),
    'accounting.balance_snapshot': ('accounting-review', 'Controles comptables'),
    'accounting.balance_line': ('accounting-review', 'Controles comptables'),
    'accounting.statement_snapshot': ('statement-builder', 'Etats financiers'),
    'accounting.statement_line': ('statement-builder', 'Etats financiers'),
    'accounting.analysis_basis': ('financial-analysis', 'Analyse financiere'),
    'accounting.journal_entry': ('accounting-ledger', 'Saisie comptable et journal'),
    'accounting.journal_line': ('accounting-ledger', 'Saisie comptable et grand livre'),
    'operations.invoice': ('business-cycle', 'Cycle commercial'),
    'operations.invoice_line': ('business-cycle', 'Cycle commercial'),
    'operations.invoice_due': ('business-cycle', 'Cycle commercial'),
    'operations.payment_allocation': ('business-cycle', 'Cycle commercial'),
    'operations.credit_allocation': ('business-cycle', 'Cycle commercial'),
    'operations.receivable_issue': ('business-cycle', 'Cycle commercial'),
    'treasury.payment': ('business-cycle', 'Cycle commercial'),
    'treasury.reconciliation': ('matching', 'Rapprochements'),
    'operations.fixed_asset': ('asset-register', 'Immobilisations'),
    'operations.asset_movement': ('asset-register', 'Immobilisations'),
    'tax.obligation': ('tax-calendar', 'Calendrier fiscal'),
    'tax.return_header': ('tax-calendar', 'Calendrier fiscal'),
    'tax.income_tax_adjustment': ('income-tax', 'Revue IS'),
    'planning.scenario': ('fpa-review', 'Revue FP&A historique'),
    'planning.assumption': ('fpa-review', 'Revue FP&A historique'),
    'planning.budget_line': ('analytic-budget', 'Budget analytique'),
    'valuation.model': ('valuation-review', 'Valorisation'),
    'valuation.cash_flow': ('valuation-review', 'Valorisation'),
    'valuation.comparable': ('valuation-review', 'Valorisation'),
    'valuation.adjustment': ('valuation-review', 'Valorisation'),
    'sector.property_program': ('real-estate', 'Immobilier'),
    'sector.property_unit': ('real-estate', 'Immobilier'),
    'sector.property_sale': ('real-estate', 'Immobilier'),
    'sector.property_payment': ('real-estate', 'Immobilier'),
    'workflow.task': ('team', 'Travail en equipe'),
    'workflow.mission': ('team', 'Travail en equipe'),
    'workflow.work_log': ('team', 'Travail en equipe'),
}

# Additional, explicit pilot workflows; the historical primary links remain.
# Navigation does not confer any access or write permission on the target.
RELATED_WINDOWS = {
    'core.establishment': (('analysis-data-center', 'Qualite des donnees metier'),),
    'accounting.adjustment': (('analysis-data-center', 'Qualite des donnees metier'),),
    'tax.vat_detail': (('analysis-data-center', 'Qualite des donnees metier'),),
    'tax.tax_audit': (('analysis-data-center', 'Qualite des donnees metier'),),
    'operations.sales_detail': (('analysis-data-center', 'Qualite des donnees metier'),),
    'operations.cost_detail': (('analysis-data-center', 'Qualite des donnees metier'),),
    'operations.hr_metric': (('analysis-data-center', 'Qualite des donnees metier'),),
    'sector.production_metric': (('analysis-data-center', 'Qualite des donnees metier'),),
    'sector.service_metric': (('analysis-data-center', 'Qualite des donnees metier'),),
    'strategy.market_observation': (('reporting-center', 'Reporting, consolidation et collaboration'),),
    'strategy.objective': (('reporting-center', 'Reporting, consolidation et collaboration'),),
    'strategy.action_plan': (('reporting-center', 'Reporting, consolidation et collaboration'),),
    'planning.simulation_run': (('reporting-center', 'Reporting, consolidation et collaboration'),),
    'reporting.analysis_note': (('reporting-center', 'Reporting, consolidation et collaboration'),),
    'reporting.kpi_definition': (('reporting-center', 'Reporting, consolidation et collaboration'),),
    'reporting.kpi_result': (('reporting-center', 'Reporting, consolidation et collaboration'),),
    'reporting.dashboard_template': (('reporting-center', 'Reporting, consolidation et collaboration'),),
    'sector.intercompany_transaction': (('reporting-center', 'Reporting, consolidation et collaboration'),),
    'local.group_package': (('reporting-center', 'Reporting, consolidation et collaboration'),),
    'local.group_elimination': (('reporting-center', 'Reporting, consolidation et collaboration'),),
    'workflow.review_event': (('reporting-center', 'Reporting, consolidation et collaboration'),),
    'operations.item': (('operations-center', 'Achats, stocks et financements'),),
    'operations.order_header': (('operations-center', 'Achats, stocks et financements'),),
    'operations.order_line': (('operations-center', 'Achats, stocks et financements'),),
    'operations.delivery': (('operations-center', 'Achats, stocks et financements'),),
    'operations.warehouse': (('operations-center', 'Achats, stocks et financements'),),
    'operations.stock_movement': (('operations-center', 'Achats, stocks et financements'),),
    'operations.stock_count': (('operations-center', 'Achats, stocks et financements'),),
    'treasury.bank_account': (('operations-center', 'Achats, stocks et financements'),),
    'treasury.bank_statement': (('operations-center', 'Achats, stocks et financements'),),
    'treasury.cash_account': (('operations-center', 'Achats, stocks et financements'),),
    'treasury.financing': (('operations-center', 'Achats, stocks et financements'),),
    'treasury.debt_schedule': (('operations-center', 'Achats, stocks et financements'),),
    'treasury.debt_payment': (('operations-center', 'Achats, stocks et financements'),),
    'treasury.guarantee': (('operations-center', 'Achats, stocks et financements'),),
    'treasury.covenant': (('operations-center', 'Achats, stocks et financements'),),
    'core.shareholder': (('governance-center', 'Gouvernance, juridique et risques'),),
    'core.director': (('governance-center', 'Gouvernance, juridique et risques'),),
    'core.participation': (('governance-center', 'Gouvernance, juridique et risques'),),
    'legal.agreement': (('governance-center', 'Gouvernance, juridique et risques'),),
    'legal.compliance_obligation': (('governance-center', 'Gouvernance, juridique et risques'),),
    'legal.assembly': (('governance-center', 'Gouvernance, juridique et risques'),),
    'legal.litigation': (('governance-center', 'Gouvernance, juridique et risques'),),
    'risk.register': (('governance-center', 'Gouvernance, juridique et risques'),),
    'risk.control': (('governance-center', 'Gouvernance, juridique et risques'),),
    'risk.control_test': (('governance-center', 'Gouvernance, juridique et risques'),),
    'risk.incident': (('governance-center', 'Gouvernance, juridique et risques'),),
    'risk.mitigation': (('governance-center', 'Gouvernance, juridique et risques'),),
    'risk.scorecard': (('governance-center', 'Gouvernance, juridique et risques'),),
    'risk.score_criterion': (('governance-center', 'Gouvernance, juridique et risques'),),
    'tax.obligation': (
        ('fiscal-risk', 'Risques fiscaux documentaires'),
    ),
    'tax.return_header': (
        ('fiscal-risk', 'Risques fiscaux documentaires'),
    ),
    'tax.tax_payment': (
        ('tax-calendar', 'Calendrier fiscal documentaire'),
        ('fiscal-risk', 'Risques fiscaux documentaires'),
    ),
    'accounting.balance_snapshot': (
        ('finance-center', 'Poste analyse financiere et FP&A'),
    ),
    'accounting.statement_snapshot': (
        ('finance-center', 'Poste analyse financiere et FP&A'),
        ('financial-diagnostic', 'Diagnostic financier pluriannuel'),
        ('financial-scoring', 'Scoring financier interne'),
    ),
    'accounting.statement_line': (
        ('finance-center', 'Poste analyse financiere et FP&A'),
    ),
    'accounting.analysis_basis': (
        ('finance-center', 'Poste analyse financiere et FP&A'),
    ),
    'strategy.business_model': (
        ('finance-center', 'Poste analyse financiere et FP&A'),
    ),
    'strategy.assessment': (
        ('finance-center', 'Poste analyse financiere et FP&A'),
    ),
    'planning.assumption': (
        ('finance-center', 'Poste analyse financiere et FP&A'),
    ),
    'planning.revenue_driver': (
        ('finance-center', 'Poste analyse financiere et FP&A'),
    ),
    'planning.cost_driver': (
        ('finance-center', 'Poste analyse financiere et FP&A'),
    ),
    'planning.working_capital_driver': (
        ('finance-center', 'Poste analyse financiere et FP&A'),
    ),
    'planning.capex_plan': (
        ('finance-center', 'Poste analyse financiere et FP&A'),
    ),
    'planning.financing_plan': (
        ('finance-center', 'Poste analyse financiere et FP&A'),
    ),
    'valuation.model': (
        ('finance-center', 'Poste analyse financiere et FP&A'),
    ),
    'valuation.cash_flow': (
        ('finance-center', 'Poste analyse financiere et FP&A'),
    ),
    'reporting.report_snapshot': (
        ('financial-automation', 'Traçabilite des rapports et dependances'),
        ('reporting-center', 'Reporting, consolidation et collaboration'),
    ),
    'core.fiscal_year': (
        ('accounting-center', 'Poste de travail comptable'),
    ),
    'core.period': (
        ('accounting-center', 'Poste de travail comptable'),
    ),
    'accounting.account': (
        ('accounting-center', 'Poste de travail comptable'),
        ('account-code-policy', 'Politique des codes comptables'),
    ),
    'accounting.journal': (
        ('accounting-center', 'Poste de travail comptable'),
    ),
    'accounting.journal_entry': (
        ('accounting-center', 'Poste de travail comptable'),
    ),
    'accounting.journal_line': (
        ('accounting-center', 'Poste de travail comptable'),
        ('management-center', 'Controle de gestion'),
    ),
    'accounting.balance_line': (
        ('accounting-center', 'Poste de travail comptable'),
    ),
    'operations.party': (
        ('party-account-links', 'Correspondance des comptes tiers'),
        ('auxiliary-ledger', 'Grand livre et balance auxiliaires'),
        ('commercial-center', 'Commerce et tresorerie'),
    ),
    'core.project': (
        ('management-center', 'Controle de gestion'),
        ('cost-price', 'Couts de revient'),
        ('budget-workbench', 'Poste de travail budgetaire'),
    ),
    'core.cost_center': (
        ('management-center', 'Controle de gestion'),
    ),
    'operations.contract': (
        ('management-center', 'Controle de gestion'),
        ('budget-commitments', 'Engagements et budget disponible'),
    ),
    'sector.project_progress': (
        ('management-center', 'Controle de gestion'),
        ('budget-commitments', 'Engagements et budget disponible'),
    ),
    'sector.property_program': (
        ('cost-price', 'Couts de revient'),
    ),
    'sector.property_unit': (
        ('management-center', 'Controle de gestion'),
        ('cost-price', 'Couts de revient'),
    ),
    'operations.invoice': (
        ('commercial-center', 'Commerce et tresorerie'),
        ('budget-commitments', 'Engagements et budget disponible'),
    ),
    'operations.invoice_due': (
        ('commercial-center', 'Commerce et tresorerie'),
    ),
    'treasury.payment': (
        ('commercial-center', 'Commerce et tresorerie'),
    ),
    'treasury.cheque': (
        ('commercial-center', 'Commerce et tresorerie'),
    ),
    'treasury.bank_transaction': (
        ('commercial-center', 'Commerce et tresorerie'),
    ),
    'treasury.reconciliation': (
        ('commercial-center', 'Commerce et tresorerie'),
    ),
    'planning.cash_flow_plan': (
        ('cash-forecast', 'Plan de tresorerie previsionnelle'),
    ),
    'planning.scenario': (
        ('budget-workbench', 'Poste de travail budgetaire'),
        ('budget-builder', 'Construction budgetaire'),
        ('budget-approval', 'Validation budgetaire'),
        ('budget-dashboard', 'Pilotage Budget / Realise / Forecast'),
    ),
    'planning.budget_line': (
        ('budget-builder', 'Construction budgetaire'),
        ('budget-approval', 'Validation budgetaire'),
        ('budget-dashboard', 'Pilotage Budget / Realise / Forecast'),
        ('budget-commitments', 'Engagements et budget disponible'),
    ),
}

# Explicitly reviewed reference registers; no artificial workflow or new data access.
REGISTER_ONLY = {
    'core.company': "Fiche d'identification du dossier : conserver le registre et ses droits existants.",
    'reference.economic_observation': "Référentiel transversal des observations économiques : consultation du registre, sans agrégation de sociétés.",
    'reference.exchange_rate': "Référentiel transversal des taux : aucune collecte automatique ni conversion implicite.",
    'local.group': "Annuaire historique des groupes : conserver les restrictions du registre.",
    'local.sector': "Annuaire historique des secteurs : conserver les restrictions du registre.",
    'local.collaborator': "Annuaire historique des collaborateurs : aucune extension des droits ou accès aux identités.",
}


def navigation_mode(code):
    if code in WINDOWS or code in RELATED_WINDOWS:
        return 'specialized'
    if code in REGISTER_ONLY:
        return 'register_only'
    return 'unclassified'


@lru_cache(maxsize=1)
def reference():
    # The immutable contract is supplied by the RC02.2 catalogue audit, not HTTP.
    data=json.loads((ROOT/'integrations/neutral/v5_rc022_forms/01_CONTRAT_FORMULAIRES.json').read_text(encoding='utf-8'))
    forms={f['form_code']:f for f in data['forms']}
    if len(forms)!=115 or sum(len(f['fields']) for f in forms.values())!=1645:
        raise ValueError('Catalogue de reference incomplet')
    return forms

@router.get('/workspaces/{wid}/form-center')
def center(wid:str,user=Depends(c.require_user)):
    # Reuse the full-access guard and the exact existing server-side field/role
    # contract. Filtered readers are directed to their existing /read screen.
    schema=grid.workspace_schema(wid,user,include_activity=True)
    try: refs=reference()
    except (OSError,ValueError,KeyError,TypeError):
        raise HTTPException(503,'Contrat de reference indisponible.') from None
    rows=[]
    for f in schema['forms']:
        ref=refs.get(f['code']); by_key={x['key']:x for x in ref['fields']} if ref else {}
        window=WINDOWS.get(f['code']); fields=[]
        for x in f['fields']:
            k=by_key.get(x['key'])
            fields.append({'key':x['key'],'label':x['label'],'type':x['type'],'required':x['required'],
               'pilot_create_required':bool(f['can_create'] and x['creatable'] and x['create_required']),
               'pilot_create':bool(f['can_create'] and x['creatable']), 'pilot_edit':bool(f['can_edit'] and x['editable']),
               'sql_field':k['sql_field'] if k else None,'sql_type':k['sql_type'] if k else None,
               'sql_metadata_missing':k['seed_missing'] if k else None})
        rows.append({'code':f['code'],'label':f['label'],'family':f['family'],'standard':ref is not None,
          'sql_form':ref['sql_form'] if ref else None,'sql_metadata_missing':ref['seed_missing'] if ref else None,
          'normalized_service_count':len(ref['explicit_services']) if ref else 0,
          'pilot_can_create':f['can_create'],'pilot_can_edit':f['can_edit'],
          'requires_year':f['company'] and not f['permanent'], 'fields':fields,'activity':f['activity'],
          'navigation_mode':navigation_mode(f['code']) if ref else 'custom',
          'register_only_reason':REGISTER_ONLY.get(f['code']) if ref else None,
          'window':{'path':window[0],'label':window[1]} if window else None,
          'related_windows':[{'path':path,'label':label} for path,label in RELATED_WINDOWS.get(f['code'],())] if ref else []})
    if {r['code'] for r in rows if r['standard']}!=set(refs):
        raise HTTPException(503,'Catalogue du pilote divergent du referentiel.')
    standard=[r for r in rows if r['standard']]
    return {'scope':'authenticated_pilot_registry','label':schema['label'],'role':schema['role'],
      'workspace_revision':schema['workspace_revision'],'company_id':schema['company_id'],
      'years':schema['years'],'families':g.catalog()['families'],'forms':rows,
      'summary':{'standard_forms':len(standard),'standard_reference_fields':sum(len(f['fields']) for f in refs.values()),
         'custom_forms':len(rows)-len(standard),'grid_create_forms':sum(r['pilot_can_create'] for r in rows),
         'grid_edit_forms':sum(r['pilot_can_edit'] for r in rows),'specialized_navigation_forms':sum(r['window'] is not None for r in rows),
         'navigation_forms':sum(bool(r['window'] or r['related_windows']) for r in rows),
         'register_only_forms':sum(r['navigation_mode']=='register_only' for r in standard),
         'unclassified_navigation_forms':sum(r['navigation_mode']=='unclassified' for r in standard),
         'navigation_reviewed_forms':sum(r['navigation_mode'] in ('specialized','register_only') for r in standard),
         'related_navigation_forms':sum(bool(r['related_windows']) for r in rows),
         'related_navigation_links':sum(len(r['related_windows']) for r in rows),
         'normalized_metadata_missing_forms':sum(r['sql_metadata_missing'] is True for r in standard),
         'normalized_metadata_missing_fields':sum(x['seed_missing'] for f in refs.values() for x in f['fields'])},
      'physical_postgresql_verified':False,'v5_normalized_runtime_connected':False,'production_authorized':False}


@router.post('/workspaces/{wid}/form-center/review',dependencies=[Depends(c.write_guard)])
def review(wid:str,body:register_review.Review,request:Request,response:Response,user=Depends(c.require_user)):
    return register_review.review(wid,body,request,response,user,reference())
