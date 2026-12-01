# DIAVIFIN V3.0 — RC32.1E | Budget analytique / réalisé

**Candidat de recette. NO-GO production.** Registre pilote maître. CGNC généraliste, multisociété, multisectoriel ; MPI uniquement société confidentielle de test.

## Développements

- Nouvelle page serveur `/workspace/{workspace_id}/analytic-budget`, accessible depuis la revue des scénarios FP&A. Utilise les lignes natives `planning.budget_line` et le journal contrôlé, sans duplication ni écriture comptable. Créer les scénarios et lignes budgétaires dans Financial Planning Center puis sélectionner le scénario, la période et le type de plan (`budget` ou `forecast`). Le mode approuvé exige un scénario approuvé et ne retient que les budgets approuvés. Le mode travail est explicitement une simulation : brouillons, soumis, revus et approuvés inclus ; autres statuts exclus.
- Grain exact : société, scénario/version, période, compte, projet, centre de coûts, type de plan. Devise de base MAD (limite du journal contrôlé actuel), convention signée débit moins crédit : charge au débit positive, produit au crédit négatif. Le réalisé utilise les dates comptables incluses dans la période et l'exercice choisis, même lorsque l'écriture est associée à une période de granularité différente. Le budget est limité à l'identifiant de période sélectionné. Pas de prorata, pas d'agrégation entre périodes superposées. Établissements agrégés car absents du grain budgétaire. Aucun axe déduit d'une facture, d'un projet ou d'un centre parent. Aucune conversion de devise. Doublons, références incohérentes et devises non comparables refusés.
- Classes 6 et 7 seulement, réalisé calculé sur les écritures contrôlées approuvées, contrepassations incluses. Les écritures historiques non contrôlées et les non-approuvées sont exclues et comptées. Pas de certification d'exhaustivité ni de CPC. Les axes vides ne signifient pas « tous les axes ». Montant absent = inconnu (null), distinct de zéro. Écart signé = réalisé − budget ; écart négatif favorable et positif défavorable selon la convention débit − crédit, sans qualification économique exhaustive. Écart relatif = écart / valeur absolue du budget ; nul si budget absent ou égal à zéro, ou réalisé absent.
- API authentifiée avec contrôle d'accès au dossier et révision obligatoire. Calcul et export en lecture seule sur instantané vérifié. Export CSV avec identifiants des lignes sources, dossier, scénario, période, statut, révision et empreinte ; refus des exports obsolètes. Champ `actual_completeness_confirmed=false` systématique. Export protégé contre les formules textuelles CSV ; les montants restent numériques et signés. Limites : 2 000 combinaisons et 100 000 lignes 6/7 du journal.
- `024_budget_grain_RC321E.sql` propose un index unique partiel PostgreSQL 15+ `NULLS NOT DISTINCT` pour empêcher les doublons actifs, y compris axes NULL. Aucun nettoyage automatique des doublons existants. Le script `RC321E_budget_grain_test.sql` prévoit une recette synthétique annulée après vérification des doublons, séparation budget/forecast et réutilisation d'une clé archivée. Migration et recette ajoutées aux profils normalized et unified, non exécutées dans cet environnement. L'audit statique vérifie les colonnes, cinq FK composites et la déclaration d'index. Le statut `approved` du pilote n'est pas directement transféré dans le type `core.record_status` SQL.
- `integrations/powerbi/Analytic_Budget.pq` : modèle Power Query non exécuté dans Power BI Desktop. Export CSV testé ; aucune connexion Power BI native, aucun rafraîchissement automatique.

## Installation et recette

Décompresser dans un nouveau dossier ; ne pas écraser une installation existante. Suivre le guide RC32.1B pour installer les dépendances, créer l'administrateur et démarrer FastAPI. La page nécessite le serveur, le HTML autonome n'inclut pas le nouveau comparatif. Préserver les données et sauvegardes ; ne pas importer le dossier privé dans une archive publique.

```sh
python -m tools.verify_release
python -m tools.reception_v3 --report ../plan_rc321e.json
python tests/test_analytic_budget_rc321e.py
python tests/smoke_analytic_budget_rc321e.py
python tests/test_audit_rc312.py
```

Pour le ZIP MPI, ajouter `--private` à verify_release et `--private-mpi` au plan de réception. Sur infrastructure jetable PostgreSQL 16, Docker et psycopg disponibles :

```sh
python tools/recipe_postgres_rc301.py --execute --profile normalized --profile unified --report ../pg_rc321e.json
```

## Résultats et limites

17/17 scripts ciblés réussis dont 3 navigateur, 1 branche PostgreSQL ignorée explicitement. Audit statique : 147 tables, 720 FK, 268 index déclarés (+1), 66 fichiers Python, 61 blocs JavaScript (avec bundle privé), 172 routes dont 35 UI ; aucun écart structurel détecté par cet audit. 0/23 profils PostgreSQL réels ; Docker, psql, psycopg et socket Docker absents. Les 16 écarts de réception restent ouverts. Les lignes budgétaires ne sont pas encore projetées dans le modèle normalisé. Le lecteur SQL analytique, la migration transactionnelle complète, les allocations multi-axes, la rentabilité exhaustive, les autres référentiels et Power BI réel restent à finaliser. Aucune autorisation de mise en production.

Rapports : `docs/AUDIT_RC321E.json`, `docs/TEST_RESULTS_RC321E.json`, `docs/POSTGRES_STATUS_RC321E.json`, `docs/RC321E_ECARTS.json`.
