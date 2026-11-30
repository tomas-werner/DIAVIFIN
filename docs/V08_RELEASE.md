# DIAVIFIN V0.8 — Financial Planning Center

Version incrémentale de la V0.7. Les 18 modules métiers, 112 formulaires, 1 619 champs, 54 formules historiques et fonctions collaboratives existantes sont conservés. Nouveau moteur PLAN 0.8.0, sept espaces de travail. Aucun fichier MPI, donnée réelle, compte ni base de production n'est livré. Captures et tests fictifs.

## Démarrage et reprise

1. Sauvegarder les données de la V0.7 (export JSON pour le mode autonome, copie de la base et sauvegarde serveur pour le mode partagé). Tester la restauration sur une copie ; ne pas utiliser la même base avec deux versions simultanément.
2. Mode individuel : ouvrir `DIAVIFIN.html` dans Chrome/Edge. Le stockage local dépend du navigateur et du chemin. Importer la sauvegarde JSON si nécessaire.
3. Mode collaboratif pilote local : installer les dépendances du projet ; initialiser l'administrateur si nouvelle base avec `INIT_ADMIN_WINDOWS.bat` puis `START_WINDOWS.bat`. Accéder à `http://127.0.0.1:8080/collaboration`. Ne pas exposer le serveur au réseau. Aucune migration SQL supplémentaire nécessaire : les formulaires du socle existent déjà, les enregistrements sont stockés dans le registre transactionnel pilote. Traiter les anciennes incohérences avant une mise à jour.
4. Dans le menu latéral, choisir « Financial Planning ». Créer la société, sa devise, les exercices et les périodes. Dans le registre `planning.scenario`, créer un scénario avec code, libellé, type, numéro de révision positif, dates d'horizon. Le scénario appartient à l'exercice de création ; ses hypothèses par période peuvent appartenir à d'autres exercices de la même société. Les autres registres natifs restent filtrés sur l'exercice courant.

## 1. Business plan intégré simplifié

Sélectionner explicitement un scénario et 1 à 12 périodes contiguës qui couvrent exactement son horizon, sans mélanger des périodes qui se chevauchent. Saisir 5 hypothèses d'ouverture et 11 hypothèses par période, avec justification obligatoire à chaque changement. Les valeurs vides restent manquantes, zéro doit être saisi explicitement. Dans la fenêtre de saisie, vider une hypothèse existante propose sa suppression réversible à confirmer. Une hypothèse non brouillon, une version non brouillon ou une période clôturée ne doit pas être modifiée. En mode collaboratif, enregistrer les modifications sur le serveur avec le bouton de sauvegarde existant.

Stockage dans `planning.assumption`, codes réservés DF_PLAN_*, unité = devise de base pour les montants et `fraction` pour TAX_RATE. Clé métier = scénario / période (vide pour ouverture) / code. Les montants sont en unités entières de 1/10 000, limités à la précision sûre JavaScript. Le modèle de gestion est net et simplifié, pas un jeu d'états CGNC exhaustif.

| Hypothèse ouverture | Code après DF_PLAN_ |
|---|---|
| Immobilisations nettes | OPEN_FIXED |
| BFR net signé | OPEN_BFR |
| Trésorerie nette signée | OPEN_CASH |
| Dette hors trésorerie | OPEN_DEBT |
| Capitaux propres signés | OPEN_EQUITY |

| Hypothèse de chaque période | Code après DF_PLAN_ |
|---|---|
| CA HT | SALES |
| Charges décaissables hors amortissements | CASH_COST |
| Amortissements | DEPR |
| Intérêts décaissables | INTEREST |
| Taux d'impôt effectif en fraction | TAX_RATE |
| BFR net final signé | END_BFR |
| Investissements décaissés | CAPEX |
| Nouveaux emprunts encaissés | DEBT_DRAW |
| Principal remboursé | DEBT_REPAY |
| Apports encaissés | EQUITY_IN |
| Dividendes versés | DIVIDENDS |

Contrôle ouverture : immobilisations + BFR + trésorerie nette = dette + capitaux propres. Résultat : CA - charges décaissables = EBITDA simplifié ; EBIT = EBITDA - amortissements ; résultat avant impôt = EBIT - intérêts ; impôt estimé = max(0, résultat avant impôt) × taux ; résultat net = résultat avant impôt - impôt. Flux opérationnel = résultat net + amortissements - variation BFR. Flux investissement = -CAPEX ; financement = tirages - remboursements + apports - dividendes. Trésorerie de clôture = ouverture + trois flux. Immobilisations = ouverture + CAPEX - amortissements ; dette = ouverture + tirages - remboursements ; capitaux propres = ouverture + résultat + apports - dividendes. Contrôle du bilan à chaque période ; immobilisations et dette ne peuvent pas devenir négatives. FCFF indicatif = EBIT - impôt théorique sur EBIT positif + amortissements - variation BFR - CAPEX. Une trésorerie négative signale un besoin non financé, sans insertion automatique d'un prêt. Une période non calculable bloque les périodes suivantes. Aucun amortissement, impôt réglementaire, TVA, cession, report déficitaire ou financement n'est déduit automatiquement.

## 2. Scénarios, révisions et FP&A

Comparer deux scénarios sur le même horizon et les mêmes périodes. « Nouvelle révision des hypothèses » copie les seules hypothèses intégrées DF_PLAN_* dans une version brouillon de même code, numéro supérieur ; les autres hypothèses, budgets et flux ne sont pas copiés. Les versions source sont conservées. Limite : 499 hypothèses, plus le scénario. Le rolling forecast s'effectue par nouvelle révision et actualisation manuelle, sans remplacement automatique des périodes réalisées.

Budget/forecast : choisir le scénario, la période exacte, le type budget ou forecast et une version de balance explicite. Convention de signe débit moins crédit pour les prévisions ; réalisé = mouvements débit moins crédit (pas soldes de clôture). Agrégation par compte des axes projet/centre ; détection de lignes dupliquées sur axes identiques. Écart = réel - prévu ; pourcentage = écart / valeur absolue du prévu × 100 ; N/D si zéro ou source manquante. Pas de signe favorable/défavorable automatique. Devise de base et taux 1 nécessaires au calcul ; le registre peut conserver d'autres devises avec taux explicite, mais elles ne sont pas converties par ce moteur. Les actualisations restent distinctes des réalisations et aucun budget ne réécrit la balance.

## 3. Trésorerie et dette

Plan hebdomadaire à 13 semaines : flux prévisionnels natifs `planning.cash_flow_plan` du scénario ; date de début, ouverture et confirmation d'exhaustivité obligatoires. Horizon de 91 jours inclus dans le scénario. Contrôle des dates, des périodes et des devises ; transferts internes à traiter avant agrégation. Les semaines sans mouvement sont à zéro uniquement après confirmation. Une modification des sources impose une nouvelle confirmation. Pas de génération automatique des flux depuis créances, dettes, échéanciers ou business plan, pour éviter la double comptabilisation. Pas de creux de trésorerie intra-semaine ni de calcul multidevise.

Simulation échéancier : mensualité constante ou principal constant, principal et taux nominal annuel fixes, taux mensuel = annuel / 12, première échéance explicite, 1–360 mois. Fin de mois ajustée au jour disponible, dernier principal ajusté pour solder. Hors frais, assurance, différé, indexation et conventions spécifiques au contrat. La simulation n'enregistre pas d'échéances réelles.

## 4. Valorisation, investissement et sensibilité

Les modèles et flux utilisent `valuation.model`, `valuation.cash_flow`, `valuation.comparable`. WACC = poids fonds propres × (taux sans risque + bêta × prime marché + prime spécifique) + poids dette × coût dette × (1 - impôt effectif). Poids explicites égaux à 1 au total, taux renseignés. Taux d'actualisation explicite prioritaire sur WACC. DCF sur FCFF futurs actualisés ACT/365. Modes terminaux : `gordon` (FCFF annuels consécutifs positifs en dernière année, taux > croissance), `explicit` (unique flux terminal à la dernière date), `none` (sans valeur terminale). Valeur des capitaux propres = valeur d'entreprise - dette nette + actifs hors exploitation, uniquement si ces ajustements sont renseignés. Grille de sensibilité Gordon : taux ±2 points, croissance ±1 point, cas impossibles N/A. `Reprendre les FCFF du scénario sélectionné` copie, après confirmation, des flux brouillons datés avec IDs des hypothèses et versions, dans un DCF lié à ce scénario et dépourvu de FCFF. Aucun remplacement ni recalcul automatique après modification d'hypothèses.

Investissement : VAN et TRI datés ACT/365 ; TRI calculé uniquement pour flux conventionnels (décaissements puis encaissements, un changement de signe), recherche de racine sur -99,99 % à 10 000 % ; sinon N/D. Multiples : VE/EBITDA médian des comparables admissibles, cible renseignée explicitement en session. Pas de comparables inventés ni de sélection sectorielle automatique. NAV et autres méthodes restent à développer. Les paramètres, choix et calculs restent des résultats de travail, pas une valorisation indépendante.

## 5. Monte-Carlo classique

Deux chocs triangulaires indépendants et explicitement paramétrés (CA et charges opérationnelles décaissables), mêmes chocs sur toutes les périodes d'une trajectoire. Bornes min <= mode <= max entre -100 % et +200 %. Les autres hypothèses restent fixes. 100 à 2 000 trajectoires, graine entière reproductible, PRNG Mulberry32. Résultats : P05/P50/P95 de trésorerie finale et résultat net cumulé, fréquence de trajectoires avec trésorerie de clôture négative dans au moins une période. Les trajectoires impossibles annulent la simulation entière, elles ne sont pas écartées silencieusement. Export CSV des paramètres et trajectoires. Il s'agit d'une distribution conditionnelle aux hypothèses, pas d'une probabilité de défaut empirique. Les calculs se font dans le navigateur et ne sont pas conservés dans le registre `planning.simulation_run` ; aucune IA générative.

## 6. Contrôles côté serveur et tests

`backend/planning_controls.py` est appelé dans la transaction existante : clés métier, cohérence de dates et références interexercices dans la même société, montants, fractions, période, devise, verrouillage des parents, prévention de la suppression ou modification d'identité/horizon de scénarios utilisés. Ces contrôles ciblent les nouveaux champs et registres, ne normalisent pas toutes les anciennes données ni tous les formulaires métiers. Aucun changement SQL supplémentaire. Calculs navigateur, pas de recalcul ou approbation des résultats côté serveur.

Tests effectivement exécutés :

- `node tests/test_planning_engine.js` : PASS modèle sur deux périodes, ouverture, identités, données manquantes et doublons, échéances, écarts, flux datés, WACC, DCF, VAN/TRI, multiples, Monte-Carlo reproductible et percentiles.
- `python tests/test_planning_transactions.py` : PASS FastAPI/SQLite, références interexercices, collision de clés, montant/fraction invalides, période des flux, verrouillage du scénario, dates de valorisation.
- `python tests/smoke_planning.py` : PASS navigateur, saisie des 27 hypothèses sur deux périodes, export, transfert FCFF, refus de duplication, budget, cash, échéancier, révision, comparaison, simulation et export des 100 trajectoires. Captures fictives.
- `test_collaboration.py`, `test_records.py`, `test_entry_controls.py`, `test_bank_transactions.py`, `test_document_review.py`, `smoke_api.py`, `test_financial_engine.js`, `test_bank_engine.js`, `smoke_bank.py`, `smoke_financial.py`, `smoke_studio.py` : PASS.
- `smoke_missions.py` : non reconfirmé (délai de relance dépassé) ; `smoke_browser.py` et recettes d'interface collaborative via HTTP réel non reconfirmés dans cette livraison. Pas de test PostgreSQL réel ni charge/production.

## 7. Limites et suite

Pilote local de recette : calculs financiers simplifiés et non validés sur les états officiels de MPI. Approfondir le modèle CGNC et le mapping, le rolling forecast automatique, l'intégration de drivers détaillés (ventes/charges/CAPEX/financements), la comptabilité multidevise, les simulations corrélées et l'archivage des runs. L'intégration PostgreSQL et tables normalisées, l'approbation centralisée des calculs, la fusion Avialux, les permissions granulaires, MFA/HTTPS, tests de charge, sauvegarde/restauration et recette métier restent nécessaires avant mise en production collective. Prochaine étape V0.9 : reporting, KPI, tableaux de bord personnalisés, génération de rapports et préparation de la connexion BI.
