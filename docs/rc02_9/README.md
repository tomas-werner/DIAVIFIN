# DIAVIFIN V5.0 RC02.9 — Continuité des avances et comparatif analytique

## Continuité

`backend.normalized_advance_continuity` vérifie les lots historiques de RC02.8 et les nouveaux lots : source courante et empreinte de chaque plan, allocation unique, mêmes identifiants de lignes, décisions soumission/approbation, distinction auteur/approbateur, numéro de recette, contenu exact des écritures et des lignes. Seules les lignes validées, précisément reconnues, sont retirées des anomalies `UNLINKED_POSTED_LINE`. Les autres anomalies, notamment les OD manuelles et écarts nets, restent bloquantes. Les propositions ne reprennent que les affectations non encore traitées. Un nouveau lot exige tous les lots précédents approuvés. Les lots brouillon peuvent être rejoués à l'identique, pas les lots soumis, refusés ou approuvés. Les fonctions publiques historiques RC02.7/8 conservent leur comportement ; des points d'extension privés réutilisent leurs contrôles transactionnels. Le paramètre `multiple=True` du fixture RC02.8 ne change pas la recette historique par défaut.

La contrainte candidate `(company_id,party_id,direction,report_sha256)` remplace l'unicité transitoire par tiers/sens. Les contraintes par affectation et écriture restent uniques. Les trois tables candidates RC02.8 ne deviennent pas des tables officielles. Aucun déploiement ou migration de données. Le writer PG, les verrous, RLS et le traitement des refus, contrepassations et exercices clos restent à développer. Un refus terminal continue à bloquer les futurs lots du même tiers/sens. Les preuves sont contrôlées dans le contexte courant ; elles ne certifient pas un historique altérable par un administrateur.

## Budgets / réalisé

`backend.normalized_budget_actual.compare(conn, company, login, scenario_id, period_id, plan_type='budget')` lit les tables existantes `planning.scenario`, `planning.budget_line`, `core.period`, `accounting.journal_entry`, `accounting.journal_line`, `accounting.account`, projets et centres. Le scénario et les lignes du budget doivent être validés ; mois unique dans l'horizon du scénario et de l'exercice, MAD sans change, classe 6/7, granularité exacte compte/projet/centre, axe vide distinct d'un axe renseigné. Le réalisé utilise les écritures postées et validées dont les lignes sont validées, équilibrées et rattachées à la même période. Les journaux d'ouverture et de clôture identifiés sont exclus. Un état `reversed`, une période incohérente, un compte hors société ou une écriture déséquilibrée bloque le rapport. Pas de reconstitution de l'historique de contrepassations ni de certification de la provenance de toutes les écritures. Pas de prorata, ventilation implicite, ou transformation d'une source absente en zéro. Écart = réalisé − budget, convention débit moins crédit (produits négatifs). Écart positif défavorable selon cette convention. Pourcentage = écart / valeur absolue du budget, non défini si budget nul. Les totaux ne couvrent que les lignes comparables, pas le CPC exhaustif. Les lignes sources sont identifiées, et les preuves retenues sont empreintées. Le module ne modifie aucun budget ni écriture. Les reclassements d'avances classes 3/4 ne changent pas le réalisé des classes 6/7, vérifié en recette.

Les analyses de coûts complets (stock, terrain, travaux, décomptes, engagements, frais indirects et allocations) nécessitent une étape distincte : le comparatif charges/produits ne prétend pas calculer le coût de revient immobilier.

## Exécution

Depuis la racine du projet, en environnement de développement isolé avec les dépendances Python historiques :

```
python -B tests/test_normalized_advance_continuity_rc029.py
python -B tests/test_normalized_budget_actual_rc029.py
```

Les tests utilisent uniquement des bases SQLite en mémoire sous transaction physique externe et des données fictives. Aucun connecteur réel, aucune route HTTP ou nouvelle fenêtre, aucun déploiement GitHub/Neon. Le fichier `RECETTE_LOCALE.json` indique les scripts réellement exécutés. Le kit SQL contient un contrat de remplacement à rollback (à utiliser **à la place**, pas après, du candidat RC02.8) et un diagnostic agrégé en lecture seule ; aucun des deux n'a été exécuté sur PostgreSQL. Modèle officiel toujours 162 tables, 778 FKs. V5 Final non autorisée.

Prochaines étapes : traitement des contrepassations/reprises et des refus selon règles métier ; calcul des coûts et pilotage des projets (engagé/réalisé/payé/reste à engager), raccordement interfaces et services SQL physiques, recette des 115 formulaires, intégrations et mise en production.
