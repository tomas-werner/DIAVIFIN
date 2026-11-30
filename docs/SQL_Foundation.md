# DIAVIFIN | Data Foundation v0.1

**Socle PostgreSQL pour la collecte, la saisie manuelle et l'intelligence financière corporate.**

Cette base est une proposition originale et independante, inspiree de l'organisation fonctionnelle discutee pour Avialux. Aucun code d'Avialux n'a ete copie. Elle est destinee a servir de fondation au projet DIAVIFIN, adapte aux entreprises marocaines, avec une saisie unique exploitable par les modules suivants.

> Statut : base de développement, non certifiee pour la production. Les vérifications statiques ont ete réalisées. L'exécution PostgreSQL et le test d'integration n'ont pas pu etre realises dans l'environnement de generation (serveur absent et registre de paquets inaccessible). Ne pas utiliser de données réelles avant validation technique et securisation.


**Périmètre livré :** 18 schémas, 126 tables, 19 vues, 107 définitions de formulaires et 1593 configurations de champs (y compris certains champs techniques).

## 1. Fichiers

| Fichier | Role |
|---|---|
| `DIAVIFIN_database.sql` | DDL complet de la base initiale, domaines, tables, contraintes, index, vues, fonctions, triggers, catalogue de formulaires |
| `DIAVIFIN_test.sql` | Test d'installation et de comportements essentiels, avec transaction annulee (`ROLLBACK`) |
| `README.md` | Installation, modele fonctionnel, conventions, interface et plan de développement |

Le SQL est autonome, ne nécessite aucune extension PostgreSQL et ne comporte pas de commande `DROP`. Il doit etre applique une seule fois a une base vide. En cas d'évolution, créer des migrations versionnees plutot que rejouer le fichier.

## 2. Installation locale

### Option A - PostgreSQL déjà installe

Prerequis : PostgreSQL 14 ou superieur, client `psql`, base vide, droit de créer schemas et objets. Depuis le dossier contenant les fichiers :

```bash
createdb -U postgres diavifin
psql -U postgres -d diavifin -v ON_ERROR_STOP=1 -f DIAVIFIN_database.sql
psql -U postgres -d diavifin -v ON_ERROR_STOP=1 -f DIAVIFIN_test.sql
```

Adapter l'utilisateur, l'hote, le port et les parametres de connexion a votre environnement. Ne pas placer les mots de passe dans le depot GitHub. Si `createdb` ou `psql` ne sont pas reconnus sous Windows, ajouter le dossier `bin` de PostgreSQL au PATH ou utiliser pgAdmin.

### Option B - pgAdmin (Windows)

1. Créer la base `diavifin` sur votre serveur PostgreSQL local.
2. Selectionner la base, puis ouvrir **Query Tool**.
3. Ouvrir `DIAVIFIN_database.sql`, puis exécuter le script entier.
4. Vérifier les messages d'erreur et rafraichir la liste des schemas.
5. Ouvrir et exécuter `DIAVIFIN_test.sql`. En cas d'erreur, exécuter `ROLLBACK;` avant de poursuivre. Un test reussi affiche le message `DIAVIFIN smoke test PASSED` et n'enregistre pas les données de demonstration.

### Option C - Docker (environnement local uniquement)

Depuis PowerShell ou un terminal, définir une variable `POSTGRES_PASSWORD` avec un mot de passe local fort, puis :

```bash
docker run --name diavifin-db -e POSTGRES_PASSWORD -e POSTGRES_DB=diavifin -p 127.0.0.1:5432:5432 -v diavifin_pgdata:/var/lib/postgresql/data -d postgres:16
```

Attendre que `docker exec diavifin-db pg_isready -U postgres -d diavifin` indique que le serveur accepte les connexions. Copier les deux scripts et les exécuter :

```bash
docker cp DIAVIFIN_database.sql diavifin-db:/tmp/DIAVIFIN_database.sql
docker cp DIAVIFIN_test.sql diavifin-db:/tmp/DIAVIFIN_test.sql
docker exec diavifin-db psql -U postgres -d diavifin -v ON_ERROR_STOP=1 -f /tmp/DIAVIFIN_database.sql
docker exec diavifin-db psql -U postgres -d diavifin -v ON_ERROR_STOP=1 -f /tmp/DIAVIFIN_test.sql
```

Le port est limite a localhost. Ne pas exposer ce conteneur sur Internet. Le volume conserve les données. Utiliser un gestionnaire de secrets et des roles non proprietaires pour un déploiement réel.

## 3. Architecture logique

```mermaid
flowchart TD
    A[Organisation / utilisateurs / roles] --> B[Societes et groupes]
    B --> C[Exercices et periodes]
    B --> D[Referentiels : tiers, comptes, articles, projets]
    C --> E[Data Entry Studio]
    D --> E
    E --> F[Donnees comptables et operationnelles]
    E --> G[Donnees qualitatives et hypotheses]
    F --> H[Controles, rapprochements et validation]
    G --> H
    H --> I[Source officielle et versions]
    I --> J[Moteurs financiers a developper]
    J --> K[Diagnostic / Risques / FP&A / Valorisation]
    K --> L[Reporting et rapports figes]
    E --> M[Audit et historique]
    H --> M
```

### Schemas PostgreSQL

| Schema | Responsabilite |
|---|---|
| `core` | Organisations, sociétés, utilisateurs, droits, groupes, périodes, projets, centres de coûts |
| `reference` | Devises, secteurs, règles fiscales versionnees, données économiques |
| `documents` | Metadonnees de documents et liens avec le stockage de fichiers |
| `imports` | Lots, mappings d'import et erreurs par ligne |
| `accounting` | Comptes, journaux, balances, etats financiers, retraitements, sources officielles |
| `operations` | Tiers, facturation, achats, stocks, ventes, charges, RH, actifs |
| `treasury` | Banques, caisses, paiements, cheques, rapprochements, financements |
| `tax` | TVA, obligations, declarations, paiements, retraitements IS |
| `legal` | Contrats, assemblees, obligations, contentieux |
| `strategy` | Business Model Canvas, marche, SWOT/PESTEL/Porter, objectifs |
| `risk` | Risques, incidents, contrôles, plans d'action et scoring |
| `planning` | Budgets, hypotheses, scenarios, prévisions et simulations |
| `valuation` | WACC, flux, comparables et ajustements de valorisation |
| `sector` | Immobilier, BTP, industrie, services et intragroupe |
| `reporting` | KPI, notes de diagnostic, rapports versions |
| `workflow` | Taches, historique de validation et fonctions de protection |
| `configuration` | Catalogue UI, champs, brouillons, preferences et completude |
| `audit` | Journal des changements et acteur de la modification |

## 4. Architecture des pages du futur site

Routes proposees (React / TypeScript). Elles ne sont pas implementees dans le SQL.

| URL | Page |
|---|---|
| `/` | Tableau de bord multisociete |
| `/companies` | Liste et fiche des sociétés |
| `/companies/:companyId/periods` | Choix de l'exercice et de la période |
| `/data` | Data Center : 20 familles de données |
| `/data/families/:familyCode` | Catalogue des formulaires d'une famille |
| `/data/forms/:formCode` | Table de saisie manuelle et filtres |
| `/data/forms/:formCode/new` | Nouvelle fiche, mode essentiel/détail/expert |
| `/data/forms/:formCode/:recordId` | Détail et modification |
| `/data/drafts` | Brouillons et reprise de saisie |
| `/data/quality` | Anomalies, champs manquants, contrôles |
| `/data/coverage` | Disponibilite des analyses par société et période |
| `/data/imports` | Imports et correspondance des colonnes |
| `/data/history` | Historique et audit |
| `/data/trash` | Suppression réversible, selon les droits |
| `/admin/forms` | Editeur des formulaires et des champs |
| `/admin/dictionary` | Dictionnaire de données |
| `/admin/users` | Utilisateurs, roles et droits par société |
| `/analysis/:moduleCode` | Pages des 18 modules d'analyse et de gestion |
| `/reporting` | Rapports, dashboards et exports |

### Ergonomie de saisie à implémenter

- En-tete fixe : société, exercice, période, devise, statut, enregistrement.
- Navigation par familles et formulaires. Recherche et favoris.
- Grille modifiable avec navigation clavier, copier-coller Excel, ajout multiple, duplication, filtres, colonnes ajustables, totaux et contrôle des cellules.
- Formulaire lateral : champs essentiels visibles, details depliables, parametres experts masques par défaut.
- Sauvegarde des brouillons (JSON), reprise, validation cote serveur et gestion de conflits de version.
- Justificatifs et commentaires; indication distincte des données manquantes, zero, non applicable, calculees et verrouillees.
- Gestion des actions par role; confirmation avant suppression et nouvelle version des instantanes approuvés.
- Mise en page proposee : police Montserrat, bleu nuit, turquoise, mode clair/sombre. Le design React, le glisser-deposer et les raccourcis clavier restent à réaliser.

## 5. Dictionnaire fonctionnel - 20 familles

Les tables ci-dessous constituent le catalogue initial des ecrans. Les formulaires clients et fournisseurs partagent les mêmes tables de tiers, de factures et d'affectations; le sens `sale` / `purchase` permet de filtrer. Les tables de reporting et de contrôle sont aussi repertoriees parmi les familles auxquelles elles contribuent.

### 01 - Identification et gouvernance

| Formulaire | Table SQL | Exemples de champs métiers |
|---|---|---|
| Fiche société | `core.company` | `organization_id`, `group_id`, `code`, `legal_name`, `trade_name`, `legal_form`, `ice`, `tax_identifier`, `trade_register` |
| Exercices comptables | `core.fiscal_year` | `label`, `start_date`, `end_date`, `closed` |
| Periodes comptables | `core.period` | `fiscal_year_id`, `label`, `period_type`, `start_date`, `end_date`, `closed` |
| Pieces justificatives | `documents.document` | `period_id`, `document_type`, `title`, `file_name`, `storage_key`, `mime_type`, `size_bytes`, `sha256`, `issued_on` |
| Etablissements et agences | `core.establishment` | `code`, `name`, `address`, `city`, `active` |
| Centres de coûts | `core.cost_center` | `code`, `name`, `parent_id`, `active` |
| Projets et activites | `core.project` | `code`, `name`, `establishment_id`, `cost_center_id`, `start_date`, `end_date`, `budget`, `status` |
| Actionnariat | `core.shareholder` | `name`, `shareholder_type`, `shares`, `nominal_value`, `ownership_ratio`, `voting_ratio`, `valid_from`, `valid_until` |
| Dirigeants | `core.director` | `full_name`, `function_title`, `appointed_on`, `end_date`, `responsibilities` |
| Participations et filiales | `core.participation` | `investee_company_id`, `investee_name`, `ownership_ratio`, `voting_ratio`, `investment_amount`, `valid_from`, `valid_until`, `consolidation_method` |

### 02 - Comptabilite generale

| Formulaire | Table SQL | Exemples de champs métiers |
|---|---|---|
| Historique des imports | `imports.batch` | `period_id`, `format`, `target_code`, `mapping`, `row_count`, `error_count`, `state` |
| Erreurs de collecte | `imports.row_error` | `batch_id`, `row_number`, `column_name`, `error_code`, `message`, `raw_values` |
| Plan comptable | `accounting.account` | `code`, `name`, `account_class`, `parent_id`, `nature`, `expected_side`, `auxiliary_type`, `active` |
| Journaux comptables | `accounting.journal` | `code`, `name`, `journal_type` |
| Mapping comptable versionne | `accounting.mapping_rule` | `account_id`, `statement_type`, `line_code`, `sign_multiplier`, `allocation_ratio`, `mapping_version`, `valid_from`, `valid_until` |
| Versions de balance | `accounting.balance_snapshot` | `period_id`, `revision`, `label`, `status`, `source_type`, `source_document_id`, `created_by`, `created_at`, `approved_by` |
| Balance - ouverture, mouvements, clôture | `accounting.balance_line` | `snapshot_id`, `account_id`, `opening_debit`, `opening_credit`, `movement_debit`, `movement_credit`, `closing_debit`, `closing_credit`, `comment` |
| Écritures comptables | `accounting.journal_entry` | `journal_id`, `period_id`, `entry_number`, `accounting_date`, `piece_date`, `piece_reference`, `label`, `posting_state` |
| Grand livre - lignes comptables | `accounting.journal_line` | `entry_id`, `line_number`, `account_id`, `auxiliary_code`, `label`, `debit`, `credit`, `foreign_currency_code`, `foreign_amount` |
| Retraitements financiers | `accounting.adjustment` | `period_id`, `account_id`, `original_amount`, `adjusted_amount`, `delta`, `reason`, `method`, `impact_note`, `approved_by` |

### 03 - Etats financiers

| Formulaire | Table SQL | Exemples de champs métiers |
|---|---|---|
| Versions des etats financiers | `accounting.statement_snapshot` | `period_id`, `revision`, `label`, `status`, `source_type`, `source_document_id`, `created_by`, `created_at`, `approved_by` |
| Lignes des etats financiers directs | `accounting.statement_line` | `snapshot_id`, `statement_type`, `line_code`, `line_label`, `side`, `amount`, `gross_amount`, `allowance_amount`, `unit` |
| Source officielle des analyses | `accounting.analysis_basis` | `period_id`, `balance_snapshot_id`, `statement_snapshot_id`, `mapping_version`, `selected_by`, `selected_at` |

### 04 - Clients et créances

| Formulaire | Table SQL | Exemples de champs métiers |
|---|---|---|
| Clients et fournisseurs | `operations.party` | `code`, `legal_name`, `is_customer`, `is_supplier`, `ice`, `sector_code`, `country_code`, `city`, `category` |
| Contrats commerciaux | `operations.contract` | `party_id`, `reference`, `contract_type`, `start_date`, `end_date`, `amount`, `currency_code`, `terms`, `guarantee_note` |
| Factures clients et fournisseurs | `operations.invoice` | `party_id`, `contract_id`, `period_id`, `direction`, `invoice_kind`, `invoice_number`, `original_invoice_id`, `invoice_date`, `due_date` |
| Détail des factures | `operations.invoice_line` | `invoice_id`, `line_number`, `item_id`, `account_id`, `label`, `quantity`, `unit_price`, `discount_rate`, `tax_rate` |
| Échéances des factures | `operations.invoice_due` | `invoice_id`, `due_date`, `amount`, `sequence_no` |
| Lettrage des paiements aux factures | `operations.payment_allocation` | `invoice_id`, `payment_id`, `invoice_due_id`, `allocated_on`, `invoice_amount`, `payment_amount`, `comment` |
| Affectation des avoirs | `operations.credit_allocation` | `invoice_id`, `credit_note_id`, `allocated_on`, `amount` |
| Litiges et provisions | `operations.receivable_issue` | `invoice_id`, `assessment_date`, `issue_type`, `exposure`, `provision_rate`, `provision_amount`, `reason`, `status` |

### 05 - Fournisseurs et achats

| Formulaire | Table SQL | Exemples de champs métiers |
|---|---|---|
| Commandes commerciales et achats | `operations.order_header` | `party_id`, `contract_id`, `order_number`, `direction`, `order_date`, `expected_delivery`, `currency_code`, `status`, `project_id` |
| Détail des commandes | `operations.order_line` | `order_id`, `line_number`, `item_id`, `quantity`, `unit_price`, `discount_rate`, `expected_date` |
| Livraisons et receptions | `operations.delivery` | `order_line_id`, `delivery_date`, `quantity`, `reference` |

### 06 - Stocks et inventaires

| Formulaire | Table SQL | Exemples de champs métiers |
|---|---|---|
| Articles et prestations | `operations.item` | `code`, `name`, `item_type`, `category`, `unit`, `standard_cost`, `list_price`, `active` |
| Depots et magasins | `operations.warehouse` | `code`, `name`, `establishment_id`, `location` |
| Mouvements de stock | `operations.stock_movement` | `item_id`, `warehouse_id`, `period_id`, `movement_date`, `movement_type`, `quantity`, `unit_cost`, `lot_reference`, `reference` |
| Inventaires et valorisation | `operations.stock_count` | `period_id`, `item_id`, `warehouse_id`, `count_date`, `lot_reference`, `expected_quantity`, `actual_quantity`, `unit_cost`, `impairment` |

### 07 - Banques et trésorerie

| Formulaire | Table SQL | Exemples de champs métiers |
|---|---|---|
| Comptes bancaires | `treasury.bank_account` | `code`, `bank_name`, `account_label`, `masked_account_number`, `currency_code`, `account_id`, `active` |
| Releves bancaires | `treasury.bank_statement` | `bank_account_id`, `period_id`, `start_date`, `end_date`, `opening_balance`, `closing_balance`, `statement_reference` |
| Operations bancaires | `treasury.bank_transaction` | `statement_id`, `line_number`, `operation_date`, `value_date`, `original_label`, `bank_reference`, `cheque_number`, `debit`, `credit` |
| Caisses | `treasury.cash_account` | `code`, `label`, `currency_code`, `account_id` |
| Règlements et encaissements | `treasury.payment` | `party_id`, `period_id`, `bank_account_id`, `cash_account_id`, `bank_transaction_id`, `payment_date`, `cleared_on`, `direction`, `method` |
| Suivi des cheques | `treasury.cheque` | `payment_id`, `cheque_number`, `issued_on`, `received_on`, `deposited_on`, `cleared_on`, `state`, `rejection_reason` |
| Rapprochement banque / comptabilite | `treasury.reconciliation` | `bank_transaction_id`, `journal_line_id`, `matched_on`, `matched_amount_base`, `method`, `comment` |

### 08 - Financements

| Formulaire | Table SQL | Exemples de champs métiers |
|---|---|---|
| Contrats de financement | `treasury.financing` | `reference`, `lender`, `financing_type`, `currency_code`, `authorized_amount`, `drawn_amount`, `start_date`, `maturity_date`, `interest_type` |
| Echeanciers de dette | `treasury.debt_schedule` | `financing_id`, `due_date`, `principal_due`, `interest_due`, `fees_due`, `remaining_principal`, `schedule_version` |
| Paiements des échéances | `treasury.debt_payment` | `schedule_id`, `payment_id`, `principal_paid`, `interest_paid`, `fees_paid` |
| Garanties financières | `treasury.guarantee` | `financing_id`, `party_id`, `guarantee_type`, `direction`, `beneficiary`, `amount`, `currency_code`, `start_date`, `expiry_date` |
| Covenants bancaires | `treasury.covenant` | `financing_id`, `indicator_code`, `operator`, `threshold`, `measurement_date`, `actual_value`, `comment` |

### 09 - Immobilisations

| Formulaire | Table SQL | Exemples de champs métiers |
|---|---|---|
| Immobilisations | `operations.fixed_asset` | `asset_code`, `name`, `category`, `account_id`, `supplier_id`, `project_id`, `cost_center_id`, `acquisition_date`, `commissioning_date` |
| Mouvements et amortissements | `operations.asset_movement` | `asset_id`, `period_id`, `movement_date`, `movement_type`, `amount`, `sale_proceeds`, `reason` |

### 10 - Ventes et activite

| Formulaire | Table SQL | Exemples de champs métiers |
|---|---|---|
| Ventes operationnelles et segmentation | `operations.sales_detail` | `period_id`, `sale_date`, `party_id`, `item_id`, `invoice_line_id`, `project_id`, `channel`, `region`, `quantity` |

### 11 - Charges et coûts

| Formulaire | Table SQL | Exemples de champs métiers |
|---|---|---|
| Charges et coûts analytiques | `operations.cost_detail` | `period_id`, `account_id`, `journal_line_id`, `project_id`, `cost_center_id`, `item_id`, `cost_date`, `cost_type`, `label` |

### 12 - Ressources humaines

| Formulaire | Table SQL | Exemples de champs métiers |
|---|---|---|
| Effectifs et masse salariale agreges | `operations.hr_metric` | `period_id`, `cost_center_id`, `employee_category`, `headcount`, `fte`, `salary_gross`, `bonuses`, `employer_charges`, `hours_worked` |

### 13 - Fiscalité

| Formulaire | Table SQL | Exemples de champs métiers |
|---|---|---|
| Obligations fiscales | `tax.obligation` | `tax_code`, `regime`, `frequency`, `valid_from`, `valid_until`, `exemption_note`, `rule_id`, `responsible_user_id` |
| Declarations et échéances fiscales | `tax.return_header` | `obligation_id`, `period_id`, `reference`, `filing_due_date`, `payment_due_date`, `filed_on`, `taxable_base`, `tax_amount`, `credit_carried_in` |
| Détail TVA par operation | `tax.vat_detail` | `period_id`, `invoice_line_id`, `payment_id`, `tax_rule_id`, `direction`, `recognition_date`, `recognition_basis`, `net_base`, `vat_rate` |
| Retraitements fiscaux IS | `tax.income_tax_adjustment` | `period_id`, `account_id`, `adjustment_type`, `amount`, `reason`, `legal_reference` |
| Paiements et acomptes fiscaux | `tax.tax_payment` | `return_id`, `obligation_id`, `payment_id`, `period_id`, `installment_no`, `due_date`, `expected_amount`, `paid_on`, `paid_amount` |
| Contrôles fiscaux | `tax.tax_audit` | `period_id`, `opened_on`, `closed_on`, `audit_type`, `potential_assessment`, `final_assessment`, `state`, `notes` |

### 14 - Juridique

| Formulaire | Table SQL | Exemples de champs métiers |
|---|---|---|
| Contrats et engagements juridiques | `legal.agreement` | `reference`, `agreement_type`, `counterparty`, `party_id`, `subject`, `signed_on`, `start_date`, `end_date`, `amount` |
| Obligations, autorisations et assurances | `legal.compliance_obligation` | `obligation_type`, `label`, `legal_reference`, `authority`, `issued_on`, `due_on`, `fulfilled_on`, `frequency`, `coverage_amount` |
| Assemblees et decisions | `legal.assembly` | `assembly_type`, `meeting_date`, `resolution_reference`, `decision_summary`, `filing_date` |
| Contentieux et litiges | `legal.litigation` | `reference`, `counterparty`, `subject`, `opened_on`, `closed_on`, `claim_amount`, `probability`, `estimated_loss`, `provision_amount` |

### 15 - Stratégie et marche

| Formulaire | Table SQL | Exemples de champs métiers |
|---|---|---|
| Business Model Canvas | `strategy.business_model` | `period_id`, `customer_segments`, `value_propositions`, `channels`, `customer_relationships`, `revenue_streams`, `key_resources`, `key_activities`, `key_partners` |
| Etudes de marche et concurrence | `strategy.market_observation` | `period_id`, `market_name`, `geography`, `segment`, `competitor_name`, `market_size`, `market_size_unit`, `growth_rate`, `market_share` |
| SWOT, PESTEL et Porter | `strategy.assessment` | `period_id`, `framework`, `category`, `factor`, `assessment`, `importance`, `probability`, `financial_impact`, `horizon` |
| Objectifs stratégiques | `strategy.objective` | `period_id`, `code`, `label`, `indicator_code`, `baseline_value`, `target_value`, `unit`, `due_on`, `owner_id` |
| Plans d action stratégiques | `strategy.action_plan` | `objective_id`, `action_label`, `owner_id`, `start_on`, `due_on`, `estimated_cost`, `expected_impact`, `progress`, `status` |

### 16 - Risques et contrôle interne

| Formulaire | Table SQL | Exemples de champs métiers |
|---|---|---|
| Registre des risques | `risk.register` | `period_id`, `code`, `category`, `label`, `cause`, `project_id`, `owner_id`, `probability`, `impact_amount` |
| Contrôles internes | `risk.control` | `risk_id`, `code`, `label`, `control_type`, `frequency`, `owner_id`, `effectiveness`, `active` |
| Tests et anomalies de contrôle | `risk.control_test` | `control_id`, `period_id`, `tested_on`, `result`, `sample_size`, `finding`, `severity`, `recommendation` |
| Incidents et pertes | `risk.incident` | `risk_id`, `occurred_on`, `label`, `cause`, `loss_amount`, `currency_code`, `status` |
| Plans de mitigation | `risk.mitigation` | `risk_id`, `control_test_id`, `action_label`, `owner_id`, `due_on`, `budget`, `progress`, `status` |
| Modeles de scoring | `risk.scorecard` | `period_id`, `model_code`, `version_no`, `label`, `methodology` |
| Criteres et ponderations du scoring | `risk.score_criterion` | `scorecard_id`, `indicator_code`, `weight`, `threshold_low`, `threshold_high`, `observed_value`, `score_value`, `comment` |
| Diagnostics, observations et recommandations | `reporting.analysis_note` | `period_id`, `module_code`, `subject`, `finding`, `recommendation`, `severity`, `indicator_code`, `source_reference`, `owner_id` |
| Taches et suivi des actions | `workflow.task` | `period_id`, `module_code`, `label`, `description`, `assigned_to`, `due_on`, `priority`, `status` |
| Historique de validation | `workflow.review_event` | `entity_schema`, `entity_table`, `record_id`, `actor_id`, `previous_status`, `new_status`, `comment`, `occurred_at` |

### 17 - Prévisions financières

| Formulaire | Table SQL | Exemples de champs métiers |
|---|---|---|
| Scenarios et versions prévisionnelles | `planning.scenario` | `code`, `label`, `scenario_type`, `revision`, `start_date`, `end_date`, `base_period_id`, `notes` |
| Hypotheses parametrees | `planning.assumption` | `scenario_id`, `period_id`, `code`, `label`, `numeric_value`, `text_value`, `unit`, `source_reference`, `justification` |
| Budget et forecast par compte | `planning.budget_line` | `scenario_id`, `period_id`, `account_id`, `cost_center_id`, `project_id`, `plan_type`, `amount`, `currency_code`, `fx_rate_to_base` |
| Hypotheses de ventes | `planning.revenue_driver` | `scenario_id`, `period_id`, `item_id`, `project_id`, `segment`, `volume`, `unit_price`, `discount_rate`, `growth_rate` |
| Hypotheses de charges et de personnel | `planning.cost_driver` | `scenario_id`, `period_id`, `account_id`, `cost_center_id`, `label`, `cost_type`, `fixed_amount`, `variable_unit_cost`, `volume` |
| Hypotheses du BFR | `planning.working_capital_driver` | `scenario_id`, `period_id`, `dso_days`, `dpo_days`, `dio_days`, `bad_debt_ratio`, `collection_profile`, `payment_profile` |
| Investissements prévisionnels | `planning.capex_plan` | `scenario_id`, `project_id`, `label`, `planned_date`, `commissioning_date`, `amount`, `currency_code`, `useful_life_months`, `priority` |
| Financements prévisionnels | `planning.financing_plan` | `scenario_id`, `label`, `financing_type`, `draw_date`, `maturity_date`, `amount`, `currency_code`, `annual_rate`, `repayment_frequency` |
| Plan de trésorerie detaille | `planning.cash_flow_plan` | `scenario_id`, `period_id`, `expected_date`, `flow_class`, `direction`, `label`, `party_id`, `invoice_due_id`, `debt_schedule_id` |
| Parametres et resultats de simulation | `planning.simulation_run` | `scenario_id`, `method`, `parameters`, `iterations`, `random_seed`, `engine_version`, `input_manifest`, `results`, `run_at` |
| Dictionnaire des indicateurs financiers | `reporting.kpi_definition` | `code`, `label`, `unit`, `formula_description`, `source_dependencies`, `aggregation_rule`, `engine_key`, `version_no`, `valid_from` |
| Resultats calcules et tracabilite | `reporting.kpi_result` | `period_id`, `kpi_definition_id`, `scenario_id`, `value`, `calculation_status`, `engine_version`, `input_manifest`, `calculated_at`, `explanation` |
| Rapports versionnes | `reporting.report_snapshot` | `period_id`, `scenario_id`, `report_code`, `revision`, `label`, `status`, `input_manifest`, `frozen_payload`, `export_document_id` |

### 18 - Valorisation

| Formulaire | Table SQL | Exemples de champs métiers |
|---|---|---|
| Modeles de valorisation | `valuation.model` | `scenario_id`, `period_id`, `code`, `method`, `version_no`, `valuation_date`, `risk_free_rate`, `beta`, `equity_risk_premium` |
| Flux dates de valorisation | `valuation.cash_flow` | `model_id`, `flow_date`, `flow_type`, `amount`, `currency_code`, `fx_rate_to_base`, `source_reference` |
| Comparables et multiples | `valuation.comparable` | `model_id`, `comparable_name`, `sector_code`, `observed_on`, `currency_code`, `revenue`, `ebitda`, `net_income`, `enterprise_value` |
| Ajustements de valorisation | `valuation.adjustment` | `model_id`, `label`, `amount`, `reason` |

### 19 - Données sectorielles

| Formulaire | Table SQL | Exemples de champs métiers |
|---|---|---|
| Programmes immobiliers | `sector.property_program` | `project_id`, `program_code`, `name`, `location`, `phase`, `planned_units`, `land_cost`, `construction_budget`, `progress` |
| Biens et titres fonciers | `sector.property_unit` | `program_id`, `item_id`, `unit_code`, `land_title`, `label`, `unit_type`, `building`, `floor_label`, `surface_m2` |
| Ventes et acquéreurs immobiliers | `sector.property_sale` | `unit_id`, `buyer_party_id`, `contract_id`, `invoice_id`, `agreed_price`, `reservation_on`, `preliminary_contract_on`, `final_deed_on`, `expected_advance` |
| Avances, Daam Sakane et règlements | `sector.property_payment` | `sale_id`, `payment_id`, `payment_category`, `expected_amount`, `expected_on`, `received_amount`, `received_on`, `notary_received_amount`, `notary_received_on` |
| Chantiers, marches et decompte BTP | `sector.project_progress` | `project_id`, `period_id`, `contract_id`, `label`, `measured_on`, `physical_progress`, `certified_amount`, `retention_amount`, `subcontract_cost` |
| Production, capacite et rendement | `sector.production_metric` | `period_id`, `item_id`, `establishment_id`, `metric_date`, `capacity`, `produced_quantity`, `scrap_quantity`, `material_cost`, `labor_cost` |
| Missions et rentabilite des services | `sector.service_metric` | `project_id`, `period_id`, `party_id`, `hours_worked`, `hours_billable`, `revenue`, `labor_cost`, `other_cost` |
| Transactions et soldes intragroupe | `sector.intercompany_transaction` | `period_id`, `counterparty_company_id`, `transaction_type`, `reference`, `transaction_date`, `amount`, `currency_code`, `fx_rate_to_base`, `elimination_reference` |

### 20 - Référentiels externes

| Formulaire | Table SQL | Exemples de champs métiers |
|---|---|---|
| Référentiels et benchmarks externes | `reference.economic_observation` | `indicator_code`, `indicator_label`, `country_code`, `sector_code`, `observed_on`, `value`, `unit`, `source_reference`, `population_description` |
| Taux de change historiques | `reference.exchange_rate` | `base_currency`, `quote_currency`, `rate_date`, `rate`, `source_reference` |

## 6. Dictionnaire de données et generation de l'interface

Chaque `configuration.form_definition` indique la famille, le nom et la table cible. `configuration.form_field` indique le nom technique, le label, le type de champ, le caractere obligatoire, le verrouillage, l'ordre et le mode d'affichage. `configuration.form_family_link` permet d'exposer un formulaire dans plusieurs familles sans dupliquer les données.

```sql
-- Catalogue des ecrans de la famille clients
SELECT d.code, d.label, d.target_schema, d.target_table, d.entry_mode
FROM configuration.form_definition d
JOIN configuration.form_family_link f ON f.form_code = d.code
WHERE f.family_code = '04'
ORDER BY d.label;

-- Champs de saisie d'une balance
SELECT field_name, field_label, input_type, required, read_only,
       display_mode, data_type, domain_name, settings
FROM configuration.v_data_dictionary
WHERE form_code = 'accounting.balance_line'
ORDER BY sort_order;

-- Dictionnaire exhaustif des colonnes SQL, y compris champs systeme
SELECT table_schema, table_name, ordinal_position, column_name,
       data_type, domain_name, is_nullable, column_default, is_generated
FROM information_schema.columns
WHERE table_schema IN ('core','accounting','operations','treasury',
                       'tax','legal','strategy','risk','planning','valuation',
                       'sector','reporting','configuration')
ORDER BY table_schema, table_name, ordinal_position;
```

Le catalogue contient les champs métiers et certains champs techniques. Les libellés sont un premier jeu de configuration : plusieurs libellés sont des noms techniques humanises en anglais. Il faut les traduire et completer les aides, listes de choix, relations de selection, groupes de champs et règles conditionnelles avec les utilisateurs. Les contraintes SQL constituent la reference, pas le seul attribut `required` du catalogue.

Les valeurs JSON des brouillons sont des données temporaires : le backend les convertit et les validé dans les tables typees. Ne jamais exécuter du SQL ou du code arbitraire stocke dans les configurations. Les schemas de formulaires, formules et colonnes modifiables doivent etre strictement autorises cote API. Pour des champs personnalisables, ajouter un registre contrôle de champs supplementaires sans remplacer les colonnes financières essentielles.

## 7. Conventions de saisie et d'agregation

- Identifiants : `bigint` auto-incremente; references internes par IDs. Les relations métiers utilisent en principe `(company_id,id)` pour interdire les liens accidentels entre sociétés.
- Montants : `numeric(20,4)` (et domaines associes), jamais `float`. Quantites : `numeric(20,6)`. Taux de change : `numeric(20,10)`. Les precisions de calcul, arrondis et règles fiscales sont a confirmer par domaine.
- Pourcentages : `core.fraction` stocke de 0 a 1; 20 % = `0.20`. `core.ratio` permet les ratios et taux signes/hors intervalle. Les montants d'une facture sont dans sa devise; `fx_rate_to_base` signifie montant devise x taux = montant devise fonctionnelle. En MAD, taux 1 pour une entreprise de devise MAD. Ne pas additionner plusieurs devises brutes.
- Dates : distinguer comptabilisation, emission, valeur, échéance, date effective d'encaissement. Periodes mensuelles, trimestrielles et annuelles peuvent coexister; ne pas additionner des périodes qui se chevauchent. Les contrôles de dates par transaction et la fermeture des périodes restent a renforcer dans l'API.
- Absence : `NULL` pour valeur inconnue/facultative; `0` pour une valeur constatee nulle; `not_applicable` pour une famille non pertinente. Les champs debit/credit et certains taux ont volontairement une valeur par défaut 0 : confirmer la saisie avant validation, notamment en cas de données fiscales inconnues.
- Granularite : une facture a plusieurs lignes, échéances et affectations. Le total TTC est calcule sur les lignes; ne jamais saisir une nouvelle fois le même total comme une operation de vente distincte. Les factures, écritures comptables, paiements et mouvements bancaires representent des faits differents qui doivent etre rapproches, et non additionnes.
- Les soldes de balance sont generes : ouverture D - ouverture C + mouvements D - mouvements C. Si le montant signe est positif il est debiteur, sinon crediteur. Un compte balance doit correspondre a un niveau de détail non chevauchant (ne pas additionner parents et enfants).
- Les snapshots de balance representent les mouvements de la période selectionnee et ses soldes de début/fin. Le mapping CPC utilise les mouvements, le mapping bilan utilise les soldes finaux. Le mapping doit etre exhaustif et non redondant pour chaque période; les aggregats parents sont a calculer dans le moteur financier, pas a mapper en double.
- Sources : `manual`, `import`, `api`, `calculated`. Utiliser `source_document_id` pour la piece et conserver une piste d'audit.
- Validation : `draft`, `submitted`, `validated`, `rejected`, `void`. Les snapshots utilisent `approved` plutot que `validated`. Les lignes de snapshots doivent etre validées avant approbation. Les lignes et en-tetes des snapshots approuvés, ainsi que les écritures comptables postees, sont proteges contre les modifications ordinaires par triggers (des corrections passent par une nouvelle revision/écriture).
- Autres tables operationnelles : modifications tracees par `row_version` et audit. La protection des transitions de statut, les corrections, la validation hierarchique et les verrouillages de la période doivent etre imposes par le backend. Une suppression logique met `deleted_at` et conserve le lien; interdire le DELETE direct au role applicatif.
- Les vues d'analyse retiennent les données validées selon leur définition. Elles ne sont pas des rapports certifies : controler les parents/enfants, les doublons, les soldes, l'exhaustivite des échéances et les règles métiers avant validation.

## 8. Les 18 modules et leurs dependances

| Module | Données minimales indicatives (codes des familles) |
|---|---|
| Gestion des sociétés | 01 Identification et gouvernance |
| Gestion des groupes | 01 Identification et gouvernance, 03 Etats financiers |
| Gestion documentaire | 01 Identification et gouvernance |
| Collecte des informations | 01 Identification et gouvernance, 02 Comptabilite generale, 03 Etats financiers |
| Fiabilisation comptable | 02 Comptabilite generale |
| Rapprochement bancaire | 02 Comptabilite generale, 07 Banques et trésorerie |
| Gestion du BFR | 03 Etats financiers, 04 Clients et créances, 05 Fournisseurs et achats, 06 Stocks et inventaires |
| Analyse financière | 03 Etats financiers |
| Diagnostic financier | 03 Etats financiers, 04 Clients et créances, 05 Fournisseurs et achats, 06 Stocks et inventaires, 07 Banques et trésorerie, 08 Financements |
| Analyse stratégique | 01 Identification et gouvernance, 15 Stratégie et marche |
| Analyse des risques | 03 Etats financiers, 04 Clients et créances, 08 Financements, 16 Risques et contrôle interne |
| Juridique et fiscal | 13 Fiscalité, 14 Juridique |
| Business plan et model | 15 Stratégie et marche, 17 Prévisions financières |
| Trésorerie et financement | 04 Clients et créances, 05 Fournisseurs et achats, 07 Banques et trésorerie, 08 Financements |
| Ingenierie financière | 03 Etats financiers, 08 Financements, 17 Prévisions financières, 18 Valorisation |
| FP&A et simulations | 03 Etats financiers, 10 Ventes et activite, 11 Charges et coûts, 17 Prévisions financières |
| Reporting et BI | 03 Etats financiers |
| Audit et contrôle interne | 02 Comptabilite generale, 16 Risques et contrôle interne |

Les dependances sont proposees a titre indicatif; le futur moteur doit définir les exigences **par indicateur**. Exemple : les créances par facture sont nécessaires pour une balance agee, mais un DSO estime peut utiliser des agrégats comptables. Une famille `complete` ne prouve pas la fiabilite ni la disponibilite de tous les calculs.

## 9. Vues et fonctions disponibles

| Objet | Fonction |
|---|---|
| `accounting.v_balance_control` | Equilibres d'ouverture, de mouvements, de clôture et lignes non validées |
| `accounting.v_journal_control` | Équilibre de chaque écriture |
| `accounting.v_official_financial_lines` | Lignes financières directes OU balance mappee, jamais addition des deux |
| `accounting.v_mapping_allocation_control` | Alertes sur les coefficients de mapping; controler aussi leurs périodes de validite |
| `accounting.v_unmapped_accounts` | Comptes non mappes avec soldes non nuls |
| `operations.v_invoice_totals` | HT, TVA et TTC sur les lignes validées |
| `operations.invoice_open_as_of(company_id,date)` | Solde de facture a une date, règlements encaisses et avoirs affectes, tranches de retard |
| `operations.v_payment_allocation_control` | Montant affecte et reste a affecter d'un paiement |
| `operations.v_credit_allocation_control` | Avoirs suraffectes ou restant a affecter |
| `operations.v_invoice_due_control` | Concordance total TTC et échéances |
| `treasury.v_bank_statement_control` | Solde initial + credits - debits, écart avec solde final |
| `treasury.v_bank_cash_flows` | Flux valides par compte, date, devise et categorie; distinguer les virements internes |
| `treasury.v_reconciliation_accounting_control` | Montants rapproches et restant a rapprocher cote comptable (devise de base) |
| `operations.v_inventory_count` | Écart physique et valeur brute/nette d'inventaire |
| `treasury.v_debt_schedule` | Capital, interets et frais par version d'échéancier |
| `treasury.v_covenant_control` | Respect du seuil contractuel, `NULL` si inconnu |
| `sector.v_property_advance_control` | Avance attendue et montants enregistres; manquante, incomplete, couverte, excedentaire |
| `valuation.v_wacc_inputs` | Calcul indicatif CAPM/WACC si hypotheses suffisantes |
| `configuration.v_module_readiness` | Couverture documentee des familles requises par module |
| `configuration.v_data_dictionary` | Metadonnees des champs de saisie |
| `core.has_company_access(...)` | Verification indicative du droit explicite pour une société; ne remplace pas la sécurité SQL |

Exemples (remplacer les identifiants de demonstration par les IDs réels) :

```sql
-- Quels modules attendent encore des informations ?
SELECT module_label, missing_families, partial_families,
       documented_coverage_percent, indicative_status
FROM configuration.v_module_readiness
WHERE company_id = 1 AND period_id = 1
ORDER BY missing_families DESC, module_label;

-- Creances ouvertes au 30/11/2026, par facture et devise
SELECT invoice_id, party_id, currency_code, open_amount, aging_bucket
FROM operations.invoice_open_as_of(1, DATE '2026-11-30')
WHERE direction = 'sale' AND open_amount <> 0;

-- Reglements suraffectes
SELECT * FROM operations.v_payment_allocation_control
WHERE company_id = 1 AND overallocated;

-- Releves bancaires avec ecarts
SELECT * FROM treasury.v_bank_statement_control
WHERE company_id = 1 AND difference <> 0;

-- Avances immobilieres incompletes ou non documentees
SELECT * FROM sector.v_property_advance_control
WHERE company_id = 1 AND advance_status IN ('incomplete','missing_data');
```

**Limites des calculs existants :** la fonction de balance agee est au niveau facture (date d'échéance de l'en-tete), pas au niveau de chaque échéance; elle utilise l'etat actuel des enregistrements et les dates d'affectation et d'encaissement, ce n'est pas une reconstitution bitemporelle de l'etat ancien. La couverture est renseignee par famille et non calculee champ par champ. Les versions d'échéanciers doivent etre selectionnees explicitement avant agregation. Les lignes facture et leurs taxes sont indicatives; la TVA declarable exige le regime et la date d'exigibilite applicables. Le WACC est indicatif et ne constitue pas une valorisation complète. Les moteurs d'analyse et les tableaux de bord restent à développer.

## 10. Correspondance avec les calculs futurs

| Analyse | Entrées | Point de vigilance |
|---|---|---|
| BFR / FR / TN | Bilan officiel + détail stocks/créances/dettes | Ne pas doubler les auxiliaires et la comptabilite; conventions CGNC |
| DSO/DPO/DIO | Créances, ventes, dettes, achats, stocks, coûts de ventes | Periodes, stocks moyens, HT/TTC et devise cohérents |
| EBE, EBITDA, CAF | CPC, charges et produits, retraitements, elements non monetaires | Methodologie par indicateur, ne pas assimiler EBE et EBITDA |
| Analyse prix/volume/mix | Ventes et quantités, produits et prix | Données detaillees comparables, effet des remises |
| DSCR | Flux disponibles, échéanciers de dette | Definitions contractuelles, version et période |
| VAN, TRI, DCF | Flux dates, WACC, croissance, CAPEX, BFR | Moteur a programmer, gestion des cas non calculables |
| FP&A | Budget, forecast, réel, scenario, dimensions analytiques | Version et hypotheses figees; pas de double comptage des drivers |
| Fiscalité | TVA détaillée, obligations, règles versionnees, declarations | Regles marocaines à renseigner et vérifier; aucun taux legal precharge |
| Risques et scoring | Indicateurs, registre, ponderations, seuils, contrôles | Calibration, validation de la somme des ponderations |
| Consolidation | Participations, perimetres, transactions intragroupe | Methode, devises, elimination, interets minoritaires à implémenter |
| Immobilier | Biens, acquéreurs, avances, paiements, notaire, banques | Separations entre paiement attendu, recu et reverse, pas de double comptage |

## 11. API backend : recommandations d'implementation

Architecture proposee : FastAPI + SQLAlchemy + Alembic + PostgreSQL, React/TypeScript cote frontend. Les endpoints ci-dessous sont des contrats a construire, pas des API déjà livrees.

| Methode et route | Usage |
|---|---|
| `GET /api/v1/companies` | Sociétés autorisees |
| `GET /api/v1/data/families` | 20 familles de saisie |
| `GET /api/v1/forms/{formCode}` | Configuration du formulaire |
| `GET /api/v1/forms/{formCode}/records` | Lignes paginees, filtre société/période |
| `POST /api/v1/forms/{formCode}/records` | Saisie d'une nouvelle ligne après validation |
| `PATCH /api/v1/forms/{formCode}/records/{id}` | Modification avec contrôle de `row_version` |
| `POST /api/v1/forms/{formCode}/bulk` | Saisie multiple et erreurs par ligne |
| `POST /api/v1/drafts` | Enregistrement d'un brouillon incomplet |
| `POST /api/v1/records/{id}/submit` | Soumission a vérification (avec type/formulaire) |
| `POST /api/v1/records/{id}/approve` | Approbation par role autorise (avec type/formulaire) |
| `POST /api/v1/records/{id}/archive` | Suppression logique ou annulation selon nature |
| `GET /api/v1/data/coverage` | Etat des informations requises |
| `GET /api/v1/analysis/{moduleCode}` | Calculs et diagnostic sur données validées |

Le backend doit resoudre `formCode` vers un repository SQLAlchemy explicitement autorise. Ne pas construire des requetes SQL a partir des noms envoyes par le navigateur. Vérifier les permissions pour la société, l'organisation, chaque action et les champs. Les identifiants et statuts systeme doivent etre definis cote serveur. Assurer pagination, import en masse transactionnel, verrous de concurrence, validation des agrégats, messages d'erreur lisibles et gestion des versions.

## 12. Sécurité, audit et versions

Ce script **ne crée pas de service d'authentification, de politiques RLS, de roles PostgreSQL applicatifs ni de stockage S3**. Les tables de roles/droits decrivent le modele d'autorisation. `core.has_company_access` est un helper, pas un mecanisme bloquant toutes les lectures/écritures. Le proprietaire du schema a tous les droits; les vues et les fonctions n'isolent pas les locataires automatiquement.

Avant toute utilisation en production :

1. Authentification via fournisseur d'identité (OIDC), contrôle des roles et permissions cote backend; n'utiliser aucun compte administrateur PostgreSQL dans l'application.
2. Ajouter et tester des politiques Row-Level Security (RLS) sur les tables sensibles et les vues/fonctions d'accès; appliquer le moindre privilege et vérifier les tests d'isolement entre organisations et sociétés. Ne pas exposer PostgreSQL au navigateur.
3. Mettre en place TLS, chiffrement des sauvegardes, gestion des secrets, stockage prive des documents, contrôle de telechargement et retention des logs. Limiter les données personnelles des acquéreurs et du personnel.
4. Durcir le journal d'audit : roles append-only, droits restreints sur les JSON avant/après, horodatage et purge conformes aux obligations. L'API peut renseigner `SET LOCAL app.user_id = '<ID utilisateur authentifie>'` dans une transaction. Ce parametre doit provenir exclusivement du backend de confiance, pas du client; il n'authentifie personne a lui seul.
5. Imposer les transitions et separation des roles, vérifier les references aux parents non supprimés, verrouiller les périodes fermees, les dates et les agregats. Controler au moment de valider les affectations facture/paiement/avoir, les rapprochements, les taux de change, les soldes et la somme des pourcentages. Les vues de contrôle signalent des incoherences mais n'empechent pas toutes les écritures incoherentes.
6. Pour les rapports publies, enregistrer le resultat fige et le manifeste de toutes les versions et données d'entrée dans `reporting.report_snapshot`. Les instantanes approuvés sont proteges; les mappings et données operationnelles restent modifiables et historises. Une reproductibilite stricte exige de figer leurs revisions ou les valeurs exactes dans le manifeste avant publication.

## 13. Structure GitHub conseillee

```text
DIAVIFIN/
  README.md
  database/
    DIAVIFIN_database.sql
    DIAVIFIN_test.sql
    migrations/
  frontend/
    src/
      pages/
      modules/
      components/
      features/data-entry/
      features/data-quality/
  backend/
    app/
      core/
      models/
      repositories/
      schemas/
      api/
      engines/
      tests/
  docs/
  .env.example
  .gitignore
  compose.yaml
```

Ce livrable contient uniquement la base SQL, le test et la documentation. Les autres dossiers sont la structure cible, non des fichiers déjà crees. Pour initialiser un depot local, placer ce README a la racine et les deux scripts dans `database/`, puis utiliser `git init` et votre flux Git habituel. Ne pas publier des données comptables, des documents ni des mots de passe.

## 14. Roadmap prioritaire

| Version | Objectif | Critere de sortie |
|---|---|---|
| 0.1 | Base, référentiels, catalogue et moteur de saisie | Script exécuté sans erreur, test reussi, formulaires et droits verifies |
| 0.2 | Collecte comptable | Saisie de balances et journaux, mapping CGNC validé, etats compares a des cas réels anonymises |
| 0.3 | Collecte operationnelle | Factures, règlements, stocks, banque, dettes, immobilisations et rapprochements |
| 0.4 | Finance et diagnostic | Formules documentees, jeux de tests, indicateurs avec dependances et anomalies |
| 0.5 | FP&A et valorisation | Scenarios reproductibles, prévisions et calculs de valorisation verifies |
| 1.0 | Reporting, BI et extensions | Sécurité testee, validation métier, performances et déploiement |

## 15. Etat de vérification et limites

- Verification statique effectuee : structure des tables, noms uniques, ordre de creation des references, colonnes des cles et du catalogue, delimiteurs et transaction finale. Elle ne remplace pas le parseur PostgreSQL.
- Test SQL fourni mais non exécuté ici : équilibre de la balance, approbation et verrouillage, source officielle mappee, totaux facture, paiement partiel a date, liens intersocietes et audit. Les sequences peuvent avancer même si la transaction de test est annulee.
- Les mappings CGNC complets, données sectorielles officielles, taux fiscaux, plans de comptes, règles d'exigibilite et formules réglementaires n'ont pas ete precharges. Faire valider ces référentiels par les responsables comptables et fiscaux, et les versionner.
- Pas de frontend fonctionnel, connecteurs bancaires/comptables, moteur de calcul complet, IA, consolidation automatique, Power BI ni exports dans ce lot.
- Choix techniques non imposes : identifiants bigint, 18 schemas, modeles partages clients/fournisseurs, montants decimaux, snapshots pour balances/etats/rapports et PostgreSQL 14+. Valider les choix avant d'integrer une base existante.

**Conclusion :** DIAVIFIN doit commencer par le dictionnaire de données et une saisie manuelle fiable, avant le développement des analyses avancees. Ce socle constitue un point de depart concret à tester, puis a faire evoluer avec des migrations.
