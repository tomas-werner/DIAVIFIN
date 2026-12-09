# DIAVIFIN V5.0 RC05.1 — Interconnexion du suivi des projets

**NO-GO production.** Premier lot RC05 : chaîne normalisée de lecture seule, sur SQLite en mémoire et transaction physique de recette. Ne pas interpréter ce lot comme un raccordement au serveur collaboratif ni une migration sur Neon. Build HTTP historique 4.0-rc22 conservé. Aucun DDL ni moteur historique modifié.

## Chaîne de données et bases de mesure

| Origine | Liaison | Restitution |
| --- | --- | --- |
| core.company, core.project, core.period, planning.scenario | Identifiants société / projet / période / scénario | Périmètre commun MAD, CGNC |
| accounting.journal_entry, accounting.journal_line, accounting.account, planning.budget_line | Société, écriture, compte, projet, centre de coûts, période | Comparaison mensuelle classe 6, valeurs non comparables séparées |
| operations.contract, sector.project_progress | Société, projet, marché, période | Marchés et décomptes distincts ; base périodique ou cumulative non certifiée |
| operations.invoice, operations.invoice_line, operations.payment_allocation, operations.credit_allocation | Société, marché, facture, tiers | Facturation HT, affectations et solde TTC à l'arrêté |
| accounting.journal_line et référentiels projet | Politique de sélection et clés de ventilation explicites | Coût de revient sélectionné ; lignes exclues et non affectées tracées |
| sector.property_program, sector.property_unit, sector.property_sale | Société, projet, programme, bien, vente | Coût par bien, stocks analytiques, rapprochement de produits HT |
| Hypothèses et revues explicites | Empreintes des sources, version et périmètre | Prévision à terminaison et marge, stock analytique conditionnel |

Les relations ci-dessus sont des relations utilisées par les moteurs de recette ; elles ne constituent pas une inspection du catalogue physique de Neon. Ne pas additionner les montants issus de bases différentes, ni sommer les soldes cumulés de chaque mois. Les champs absents restent nuls. Aucune écriture de stock, de journal ou de validation métier n'est créée.

## Utilisation et contrat

- `backend/normalized_project_chain.py`: `prepare(c, company, login, scenario, periods, project, account_rules, include_inventory=False, **cost_options)` collecte les preuves. `report(...)` exige `expected_source_sha256`, accepte `forecast_assumptions` et `inventory_review` facultatifs, utilise les moteurs RC03/RC03.1/RC03.2/RC03.3 et contrôle les empreintes communes et le grain analytique. Les hypothèses sont liées aux sources propres de chaque moteur. Le périmètre est recalculé à la fin. En cas d'incohérence ou de modification des preuves, échec sans rapport. Absence de revue : résultat correspondant non calculé.
- `include_inventory=True` est réservé aux projets avec plan immobilier du registre ; un projet d'un autre secteur utilise le coût et les prévisions sans revue d'inventaire immobilier. Les droits sont ceux des moteurs normalisés (analyste/relecteur de la société de recette), pas des droits HTTP du pilote.
- `tools/v5_project_chain_view.py` regénère un dossier HTML depuis le rapport calculé dans la transaction ; il échappe les contenus et interdit les ressources externes et les formulaires via CSP. Le fichier d'exemple `docs/v5_rc05_1/CHAINE_PROJET_FICTIVE.html` est consultable sans installation. Ne pas le confondre avec une fenêtre collaborative connectée.
- `python tests/test_normalized_project_chain_rc051.py` exécute les contrôles sur une base synthétique. `docs/v5_rc05_1/RECETTE_LOCALE.json` détaille la recette et les régressions. `docs/v5_rc05_1/RESULTAT_FICTIF.json` contient les preuves de l'exemple, pas de données MPI réelles.

## Limites et suite RC05

1. RC05.1 : lien commun entre budget, charges, opérations projet, coût, forecast projet et stock — testé localement. Les statuts sont ceux des données courantes et non une reconstitution historique des décisions à l'arrêté.
2. RC05.2 : orchestrer le cycle facture / règlement / proposition / approbation / journal / lettrage / rapprochement et preuve de parité, y compris annulation, contrepassation et doublons. Les moteurs unitaires historiques existent, mais le flux global reste à tester.
3. RC05.3 : raccorder balance / bilan / CPC / ESG / CAF / financement / ETIC et FP&A société sur une preuve commune, sans confondre forecast projet et FP&A société.
4. RC05.4 : préparer un adaptateur de lecture normalisée autorisé, isolé, avec droits et preuve de parité pilote/normalisé ; PostgreSQL jetable de recette avant toute connexion Neon.
5. RC05.5 : intégration dans les postes collaboratifs, avec sélection explicite, protections de révision, droits, tests de bout en bout et non-régression.

Ce découpage est une proposition technique de mise en oeuvre de RC05. RC06-RC12 restent à traiter. Aucun accès PostgreSQL, Neon, Sage ni Power BI réel. Le kit SQL cumulatif RC03.4 est inchangé.
