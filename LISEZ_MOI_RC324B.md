# DIAVIFIN V3.0 — RC32.4B | Diagnostic financier pluriannuel

**Recette locale ciblée ; NO-GO production.** Le registre pilote reste maître. Les états sources RC15 sont des brouillons analytiques, pas des états de synthèse certifiés. Les signaux du diagnostic ne constituent pas une notation de risque, une décision de crédit ou une appréciation réglementaire.

## Accès

Démarrer le serveur FastAPI selon les instructions du projet. Depuis le dossier de la société, ouvrir **Analyse financière avancée** puis **Diagnostic pluriannuel** (`/workspace/{workspace_id}/financial-diagnostic`). Sélectionner de deux à cinq reçus RC15 couvrant des exercices complets, puis calculer. Le serveur ordonne les exercices par date. Les filtres permettent de sélectionner les groupes d'indicateurs ; les exports proposent les séries d'indicateurs (CSV long), les ponts (CSV long), et le rapport complet (JSON). Les anciennes fonctions d'analyse financière et de traçabilité des comptes restent disponibles. L'interface HTML autonome ne contient pas le nouveau moteur serveur : FastAPI est nécessaire.

## Contrat technique

- `backend/financial_diagnostic.py` utilise les fonctions de relecture et de couverture de `backend/financial_analysis.py` (RC32.4A), sous contrôle `indexed_read`. Il revalide les sources, les 31 rubriques primitives et leurs comptes mappés. La comparaison est limitée à une société et une devise, sans conversion. Le calcul n'écrit pas dans le registre et n'ajoute aucun stockage persistant.
- Routes `POST /api/collab/workspaces/{wid}/financial-diagnostic/report` et `POST /api/collab/workspaces/{wid}/financial-diagnostic/export`, accès au dossier contrôlé et révision exacte requise. La seconde exige l'empreinte `expected_digest` du rapport recalculé ; les exports obsolètes sont refusés. Contrôle CSRF et validation stricte des paramètres selon les mécanismes existants. Rapport `diavifin.financial-diagnostic.rc324b.v1`.
- Le rapport restitue 30 indicateurs et 43 lignes verticales par exercice, avec numérateur, dénominateur, multiplicateur, statut, dépendances, zéros confirmés, qualité de la source, comparaisons successives et tendance. Les exports sont des vues analytiques, pas des écritures.
- Le comparatif refuse les doublons, les chevauchements, les exercices intermédiaires et les devises différentes. Les variations annuelles sont suspendues pour les dates non homologues, les exercices non consécutifs et les changements de classement des comptes communs. Un ajout ou retrait de compte suspend les variations des indicateurs dépendants des rubriques affectées et les ponts globaux. Les valeurs individuelles restent disponibles ; les changements de méthodes et de périmètre économique ne sont pas automatiquement retraités.
- Les variations absolues et relatives sont calculées par `Fraction` avant arrondi (quatre décimales, moitié éloignée de zéro). Pourcentage comparé en points ; croissance relative seulement pour les montants dont la base précédente est strictement positive. Les tendances décrivent le signe exact des variations calculables successives (hausse, baisse, stable, mixte) ; si un intervalle n'est pas calculable, la tendance est indisponible. Aucun score sectoriel, aucune extrapolation, aucun jugement causal. Les zéros confirmés ne sont pas des preuves indépendantes.
- Les ponts annuels décomposent `delta(RN) = delta(REX) + delta(RFIN) + delta(RNC) - delta(TAX)` et `delta(TN) = delta(FRNG) - delta(BFR)`. Contrôle exact de la somme des composantes. Ces identités algébriques ne reconstituent ni les flux bruts ni les causes économiques ; les valeurs ne sont pas des prévisions. Dans les CSV de ponts, `total_delta` et `gap` sont répétés par composante : ne pas les sommer ; agréger uniquement les contributions, au grain du pont et de la paire de reçus.
- Le diagnostic utilise des signaux arithmétiques limités (source non entièrement approuvée, certains agrégats négatifs, liquidité générale inférieure à 1 lorsque calculable). Ils n'impliquent aucune conformité ni décision de solvabilité. Les compléments CAF/DSCR/ROIC restent dans les papiers de travail existants.

## Recette ciblée

Après décompression dans une installation isolée et installation des dépendances existantes :

```sh
python -m tools.verify_release
python tests/test_financial_diagnostic_rc324b.py
python tests/smoke_financial_diagnostic_rc324b.py
python tools/audit_rc312.py
python tools/recipe_postgres_rc301.py --execute
```

17 scripts ciblés réussis sans saut explicite, dont cinq parcours Chromium (transport TestClient vers FastAPI sur dossiers synthétiques). Les scripts comprennent l'audit statique public ; l'audit statique complet avec bundle privé est exécuté séparément. Voir `docs/TEST_RESULTS_RC324B.json` et `docs/AUDIT_RC324B.json`. Le nouveau scénario couvre trois exercices consécutifs, les comparatifs avec années manquantes, le changement de périmètre, une sélection de cinq exercices, les sources intermédiaires, les variations exactes, les ponts, les exports, les révisions et l'accès. Les tests ne constituent pas une recette intégrale ni une validation métier indépendante. Les données de recette sont fictives.

## Réserves

Les 16 écarts de réception restent ouverts. Le nouveau profil `financial-diagnostic` porte le lanceur PostgreSQL à 42 profils ; 0 exécuté, absence de Docker, de psql, de psycopg et du socket Docker dans l'environnement de livraison. Aucune nouvelle table SQL, aucun changement du dossier `database`, aucune migration réelle et aucun changement de source maître. Les six fichiers sources privés MPI restent identiques. Les méthodes comptables, les benchmarks sectoriels, les retraitements comparatifs, les causes des variations, le scoring de risque, les flux bruts et la consolidation réglementaire nécessitent d'autres travaux. Mise en production interdite à ce stade.
