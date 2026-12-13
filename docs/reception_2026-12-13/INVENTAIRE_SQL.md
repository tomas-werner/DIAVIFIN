# DIAVIFIN V5.0 — inventaire SQL de référence

Date : 13 décembre 2026. Candidat applicatif techniquement réceptionné : [0e0f51b](https://github.com/tomas-werner/DIAVIFIN/commit/0e0f51b7fe93a93a701e182635a465d24989cce5).

Contrôle de catalogue réel en lecture seule sur la base de recette normalisée PostgreSQL 18 ; aucun contenu métier, identifiant d'infrastructure ou secret publié. Les 162 tables ne sont pas toutes des tables opérationnelles activées ; elles sont réparties en 20 schémas. La cartographie statique RC06.1 correspond aux totaux observés (2 507 colonnes et 778 clés étrangères). Les clés étrangères composites préservent notamment les relations par société. Les 28 vues et 365 formes de clés uniques sont les chiffres de référence de la cartographie source, pas un nouveau contrôle d'exécution dans cette page.

## Synthèse par schéma

| Schéma | Tables | Colonnes | Clés étrangères |
|---|---:|---:|---:|
| accounting | 18 | 240 | 76 |
| audit | 1 | 10 | 2 |
| cloud4 | 15 | 122 | 58 |
| configuration | 9 | 56 | 17 |
| core | 18 | 181 | 45 |
| documents | 1 | 16 | 3 |
| imports | 2 | 35 | 10 |
| ledger_projection | 6 | 51 | 13 |
| legal | 4 | 83 | 20 |
| operations | 20 | 416 | 143 |
| planning | 10 | 217 | 73 |
| reference | 5 | 34 | 4 |
| reporting | 7 | 114 | 32 |
| risk | 7 | 137 | 42 |
| sector | 8 | 173 | 53 |
| strategy | 5 | 108 | 27 |
| tax | 6 | 122 | 39 |
| treasury | 12 | 239 | 73 |
| valuation | 4 | 86 | 24 |
| workflow | 4 | 67 | 24 |
| **Total** | **162** | **2507** | **778** |

## Liste exhaustive des tables normalisées

| Table | Colonnes | Clés étrangères |
|---|---:|---:|
| `accounting.account` | 19 | 5 |
| `accounting.adjustment` | 20 | 7 |
| `accounting.analysis_basis` | 8 | 4 |
| `accounting.balance_line` | 20 | 6 |
| `accounting.balance_snapshot` | 12 | 5 |
| `accounting.business_proposal` | 6 | 4 |
| `accounting.journal` | 14 | 4 |
| `accounting.journal_entry` | 19 | 6 |
| `accounting.journal_line` | 29 | 10 |
| `accounting.mapping_release` | 3 | 1 |
| `accounting.mapping_rule` | 19 | 5 |
| `accounting.sage_batch` | 12 | 2 |
| `accounting.sage_line` | 12 | 3 |
| `accounting.sage_reader_scope` | 2 | 1 |
| `accounting.sage_selection` | 3 | 1 |
| `accounting.sage_selection_event` | 9 | 2 |
| `accounting.statement_line` | 21 | 5 |
| `accounting.statement_snapshot` | 12 | 5 |
| `audit.change_log` | 10 | 2 |
| `cloud4.bank_match_decision` | 7 | 3 |
| `cloud4.bank_match_request` | 13 | 7 |
| `cloud4.closing_decision` | 6 | 2 |
| `cloud4.closing_request` | 9 | 4 |
| `cloud4.login_scope` | 2 | 1 |
| `cloud4.match_decision` | 6 | 2 |
| `cloud4.match_request` | 14 | 8 |
| `cloud4.opening_decision` | 8 | 3 |
| `cloud4.opening_lineage` | 4 | 3 |
| `cloud4.opening_request` | 11 | 6 |
| `cloud4.period_closure` | 5 | 2 |
| `cloud4.result_decision` | 9 | 3 |
| `cloud4.result_request` | 12 | 7 |
| `cloud4.reversal_link` | 6 | 3 |
| `cloud4.submission` | 10 | 4 |
| `configuration.data_family` | 3 | 0 |
| `configuration.entry_draft` | 9 | 4 |
| `configuration.family_coverage` | 9 | 4 |
| `configuration.form_definition` | 8 | 1 |
| `configuration.form_family_link` | 2 | 2 |
| `configuration.form_field` | 11 | 1 |
| `configuration.form_preference` | 6 | 3 |
| `configuration.module` | 3 | 0 |
| `configuration.module_requirement` | 5 | 2 |
| `core.app_user` | 6 | 0 |
| `core.collaborator_directory` | 7 | 1 |
| `core.company` | 26 | 5 |
| `core.company_access` | 4 | 2 |
| `core.company_group` | 4 | 1 |
| `core.cost_center` | 15 | 5 |
| `core.director` | 16 | 4 |
| `core.establishment` | 16 | 4 |
| `core.fiscal_year` | 6 | 1 |
| `core.organization` | 4 | 0 |
| `core.organization_member` | 4 | 3 |
| `core.participation` | 19 | 5 |
| `core.period` | 8 | 2 |
| `core.project` | 19 | 6 |
| `core.rc261_integrity_guard` | 2 | 1 |
| `core.role` | 2 | 0 |
| `core.sector_directory` | 4 | 1 |
| `core.shareholder` | 19 | 4 |
| `documents.document` | 16 | 3 |
| `imports.batch` | 18 | 5 |
| `imports.row_error` | 17 | 5 |
| `ledger_projection.binding` | 3 | 1 |
| `ledger_projection.entry` | 13 | 4 |
| `ledger_projection.line` | 18 | 5 |
| `ledger_projection.reader_scope` | 3 | 1 |
| `ledger_projection.seal` | 4 | 1 |
| `ledger_projection.snapshot` | 10 | 1 |
| `legal.agreement` | 23 | 6 |
| `legal.assembly` | 16 | 4 |
| `legal.compliance_obligation` | 22 | 5 |
| `legal.litigation` | 22 | 5 |
| `operations.asset_movement` | 18 | 6 |
| `operations.contract` | 21 | 7 |
| `operations.cost_detail` | 26 | 11 |
| `operations.credit_allocation` | 15 | 6 |
| `operations.delivery` | 15 | 5 |
| `operations.fixed_asset` | 26 | 8 |
| `operations.hr_metric` | 24 | 7 |
| `operations.invoice` | 26 | 11 |
| `operations.invoice_due` | 15 | 5 |
| `operations.invoice_line` | 26 | 9 |
| `operations.item` | 19 | 4 |
| `operations.order_header` | 20 | 8 |
| `operations.order_line` | 18 | 6 |
| `operations.party` | 25 | 7 |
| `operations.payment_allocation` | 18 | 8 |
| `operations.receivable_issue` | 19 | 5 |
| `operations.sales_detail` | 25 | 10 |
| `operations.stock_count` | 23 | 7 |
| `operations.stock_movement` | 22 | 8 |
| `operations.warehouse` | 15 | 5 |
| `planning.assumption` | 24 | 6 |
| `planning.budget_line` | 21 | 10 |
| `planning.capex_plan` | 21 | 7 |
| `planning.cash_flow_plan` | 24 | 10 |
| `planning.cost_driver` | 24 | 9 |
| `planning.financing_plan` | 22 | 6 |
| `planning.revenue_driver` | 22 | 9 |
| `planning.scenario` | 19 | 5 |
| `planning.simulation_run` | 21 | 5 |
| `planning.working_capital_driver` | 19 | 6 |
| `reference.currency` | 3 | 0 |
| `reference.economic_observation` | 14 | 1 |
| `reference.exchange_rate` | 6 | 2 |
| `reference.sector` | 3 | 1 |
| `reference.tax_rule` | 8 | 0 |
| `reporting.analysis_note` | 21 | 6 |
| `reporting.dashboard_template` | 8 | 2 |
| `reporting.group_elimination` | 11 | 4 |
| `reporting.group_package` | 19 | 4 |
| `reporting.kpi_definition` | 21 | 4 |
| `reporting.kpi_result` | 20 | 7 |
| `reporting.report_snapshot` | 14 | 5 |
| `risk.control` | 19 | 6 |
| `risk.control_test` | 19 | 6 |
| `risk.incident` | 18 | 6 |
| `risk.mitigation` | 19 | 7 |
| `risk.register` | 27 | 7 |
| `risk.score_criterion` | 19 | 5 |
| `risk.scorecard` | 16 | 5 |
| `sector.intercompany_transaction` | 20 | 7 |
| `sector.production_metric` | 21 | 7 |
| `sector.project_progress` | 21 | 7 |
| `sector.property_payment` | 24 | 6 |
| `sector.property_program` | 21 | 5 |
| `sector.property_sale` | 24 | 8 |
| `sector.property_unit` | 23 | 6 |
| `sector.service_metric` | 19 | 7 |
| `strategy.action_plan` | 20 | 6 |
| `strategy.assessment` | 21 | 5 |
| `strategy.business_model` | 22 | 5 |
| `strategy.market_observation` | 25 | 5 |
| `strategy.objective` | 20 | 6 |
| `tax.income_tax_adjustment` | 17 | 6 |
| `tax.obligation` | 19 | 6 |
| `tax.return_header` | 22 | 6 |
| `tax.tax_audit` | 19 | 5 |
| `tax.tax_payment` | 21 | 8 |
| `tax.vat_detail` | 24 | 8 |
| `treasury.bank_account` | 18 | 6 |
| `treasury.bank_statement` | 18 | 6 |
| `treasury.bank_transaction` | 24 | 6 |
| `treasury.cash_account` | 15 | 6 |
| `treasury.cheque` | 19 | 5 |
| `treasury.covenant` | 18 | 5 |
| `treasury.debt_payment` | 16 | 6 |
| `treasury.debt_schedule` | 18 | 5 |
| `treasury.financing` | 28 | 5 |
| `treasury.guarantee` | 21 | 7 |
| `treasury.payment` | 27 | 10 |
| `treasury.reconciliation` | 17 | 6 |
| `valuation.adjustment` | 15 | 5 |
| `valuation.cash_flow` | 18 | 6 |
| `valuation.comparable` | 22 | 7 |
| `valuation.model` | 31 | 6 |
| `workflow.mission` | 17 | 5 |
| `workflow.review_event` | 10 | 2 |
| `workflow.task` | 23 | 10 |
| `workflow.work_log` | 17 | 7 |

## Les trois contrats distincts

- Registre historique : 19 tables public.pilot_*, registre, versions, droits, audit, coffre et preuves. Voir [SQL pilote](../../database/pilot_schema_RC302.sql). L'instance de recette dédiée a été contrôlée, elle est encore vide de comptes et de dossiers métier.
- Candidat historique budget groupe : 20 tables, avec extension contrôlée du contrat historique, voir [group_budget_schema.py](../../backend/group_budget_schema.py) et [grants](../../database/V5_group_budget_candidate_grants.sql). Il n'est pas activé comme remplacement du registre.
- Modèle financier normalisé : 162 tables en 20 schémas ; voir [SQL de base](../../database/DIAVIFIN_database.sql), [installation cumulative de recette](../../integrations/neutral/v5_rc065_setup/01_INSTALLATION_CUMULATIVE_RECETTE.sql) et [catalogue](../v5_rc06_1/CARTOGRAPHIE.json). Le SQL de base historique et le SQL cumulatif ne sont pas interchangeables.

Le [catalogue RC06.1](../v5_rc06_1/CARTOGRAPHIE.json) contient le détail des 2 507 colonnes, 778 FK, 365 formes de clés uniques, 161 groupes de dépendance et 1 645 champs. Les [115 formulaires](../../frontend/catalog.json) y sont rapprochés avec leurs destinations déclarées. 104 parcours conditionnels, 2 sous-ensembles approuvés en projection et 9 parcours spécifiques sont identifiés, sans présumer une migration réelle. Les 8 définitions/52 champs de métadonnées manquants de la référence historique font l'objet du correctif de catalogue RC22 ; ne pas assimiler cette observation ancienne à un nouveau défaut du catalogue actif.

Aucune instruction DDL/DML à appliquer sur la production n'est fournie par cet inventaire. Le dossier [mise en service](../V5.0_PRODUCTION_HANDOFF.md) reste le contrat de décision.
