# DIAVIFIN V3.0 — RC32.4C | Scoring financier interne

**Recette locale ciblée ; NO-GO production.** Aucune notation bancaire, probabilité de défaut, certification réglementaire ni décision automatique. Le registre pilote reste maître.

## Utilisation

Démarrer FastAPI selon le guide du projet. Depuis le dossier société, ouvrir **Analyse financière avancée > Scoring interne** (`/workspace/{workspace_id}/financial-scoring`). Choisir un reçu RC15 couvrant un exercice entier. Renseigner le nom, le secteur/périmètre, la version et la référence documentaire de la politique. Ajouter un à quatorze critères distincts, saisir le sens favorable, les deux seuils inclusifs, la pondération strictement positive et la justification. Les poids doivent totaliser exactement 100 %. Aucun seuil, taux ou benchmark sectoriel n'est fourni par défaut. Les pourcentages sont sur 100, les ratios en multiples et les montants dans la devise de la source. Les seuils sont des chaînes décimales à quatre décimales maximum, sans exposant. Le secteur et la référence sont des indications déclaratives, pas une validation indépendante.

Le score mesure les points de risque selon cette politique, 0 pour le palier favorable, 100 pour le palier défavorable et 50 entre les deux. Pour `higher_better`, favorable si valeur >= seuil favorable et défavorable si valeur <= seuil adverse ; pour `lower_better`, favorable si valeur <= seuil favorable et défavorable si valeur >= seuil adverse. Les seuils doivent être strictement ordonnés. Le serveur compare les valeurs exactes avant arrondi. La somme des points pondérés est affichée uniquement si 100 % des poids sont calculables, sans réallocation des poids manquants. Les contributions affichées peuvent être arrondies indépendamment. La couverture, les numérateurs, dénominateurs, origines des zéros, la formule et les actions proposées sont explicites. Les critères peuvent être corrélés ; il n'existe pas de validation statistique ni de règle automatique de sélection sectorielle. Les résultats sur source non entièrement approuvée restent documentaires.

## Contrat technique

- `backend/financial_scoring.py` réutilise `financial_analysis.read_source`, `metrics`, `enrich` et `exact_value` ; rapprochement de 31 rubriques primitives, source RC15 analytique vérifiée et calcul exact par `Fraction`.
- Deux routes POST `/api/collab/workspaces/{wid}/financial-scoring/report` et `/export` ; `indexed_read`, révision exacte, habilitation de lecture intégrale et protection CSRF existantes. L'export exige `expected_digest`, recalcule le rapport et refuse tout écart. Empreintes de politique et rapport, références du reçu et de la source. Ces empreintes garantissent une concordance de contenu, non une signature de validation métier.
- `frontend/financial_scoring.html` : formulaire de politique, critères ajoutables/supprimables, contrôle du poids, détail des résultats, export CSV/JSON. Une modification invalide le rapport précédent. Interface serveur uniquement ; le HTML autonome ne calcule pas ce rapport.
- JSON contient les données sources et la politique ; CSV au grain d'un critère, avec métadonnées répétées. Ne pas sommer `global_score` ou `coverage_weight_pct`, qui sont répétés. Le CSV neutralise les champs textuels de type formule. Aucune écriture persistée, aucun changement du registre de risques existant.

## Recette locale synthétique

Le scénario fictif utilise trois critères : marge nette 60 % avec seuils 70/60 et poids 40 %, TN 800 MAD avec seuils 900/100 et poids 35 %, endettement 0x avec seuils 0/1 et poids 25 %. Points 100/50/0, score 57,5/100. Remplacement de l'endettement par une liquidité non calculable : couverture 75 %, score absent. Le test contrôle aussi le seuil exact 66,6667 % contre une valeur réelle de 2/3 × 100, la protection CSV, huit politiques invalides, révisions, habilitations et absence d'écriture.

```sh
python -m tools.verify_release
python tests/test_financial_scoring_rc324c.py
python tests/smoke_financial_scoring_rc324c.py
python tools/audit_rc312.py
python tools/recipe_postgres_rc301.py --execute
```

19 scripts ciblés réussis (dont six parcours Chromium, audit public inclus), aucun saut explicite ; audit statique complet avec bundle privé réussi séparément. Voir `docs/TEST_RESULTS_RC324C.json`, `docs/AUDIT_RC324C.json` et `docs/POSTGRES_STATUS_RC324C.json`. Ces tests ne constituent pas la recette exhaustive, un test d'intrusion ni une validation métier indépendante. Données de test synthétiques.

## Réserves

Les 16 écarts de réception restent ouverts. 43 profils PostgreSQL préparés, 0 réellement exécuté : prérequis manquants. Aucune modification des fichiers SQL ni bascule de source maître. Le score est ponctuel sur une société et un exercice ; politique non persistée, aucun benchmark officiel, modèle de défaillance calibré, comparaison de scores entre sociétés, scoring qualitatif ou circuit d'approbation de la politique. Les six fichiers sources privés MPI restent inchangés. Déploiement définitif non autorisé.
