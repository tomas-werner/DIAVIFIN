# DIAVIFIN V3.0 - RC32.1F | Projection relationnelle budgétaire

**Candidat de recette. NO-GO production.** Le registre pilote reste la source maître. MPI est un jeu de données confidentiel facultatif ; le projet demeure généraliste CGNC.

## Nouveau périmètre

- `backend/budget_projection.py` prépare et projette `planning.scenario` et `planning.budget_line` dans la transaction de recette commune (31 tables métier candidates, contre 29). Aucun nouveau schéma ou table métier n'est créé. La migration 024 de RC32.1E reste requise pour l'unicité du grain budgétaire actif.
- Grain : société, scénario/version, période, compte, projet, centre de coûts et type budget/forecast. Contrôles des références, exercice/horizon, devise MAD et taux 1, champs non mappés et doublons. Les axes vides sont distincts des axes renseignés. Pas de conversion de devise ni d'imputation implicite. Au-delà de 100 combinaisons scénario/période/type, le plan de recette est refusé explicitement.
- Les brouillons, soumis, revus et approuvés éligibles sont projetés avec le statut SQL `draft` et la source `import`. Les statuts d'origine, identifiants et empreintes sont conservés dans la table de correspondance ; ce mécanisme ne transfère aucune approbation officielle. Les autres statuts et archives sont exclus. Le mode approuvé du comparatif reste réservé aux scénarios approuvés et utilise les métadonnées sources.
- Le rapprochement relit réellement les tables de projection et les lignes du journal projeté, avec des sommes Decimal, contrôle des références et vérification des identifiants sources, du débit/crédit et des montants de budget. Périodes selon les dates comptables et l'exercice ; classes 6/7 ; aucun montant manquant assimilé à zéro. Toute divergence provoque l'annulation de la transaction de recette. Aucun journal officiel n'est créé.
- Le diagnostic de migration affiche le nombre de scénarios, lignes budget/forecast et comparatifs à réconcilier. Il s'agit d'un diagnostic de préparation et non d'une publication SQL réelle. Le lecteur HTTP du budget reste fondé sur le pilote ; l'ouverture d'un lecteur SQL distant nécessite la validation PostgreSQL et des habilitations RLS.
- Nouveau profil de recette jetable `budget-unified` et audit SQL indépendant `database/RC321F_budget_projection_audit.sql`. Aucun déclenchement depuis l'interface ou une base de production.

## Installation et vérifications

Décompresser dans un nouveau dossier. Préserver les bases et sauvegardes existantes. Suivre le guide RC32.1B pour installer les dépendances, créer l'administrateur et démarrer FastAPI. Les indicateurs de migration nécessitent le serveur.

```sh
python -m tools.verify_release
python -m tools.reception_v3 --report ../plan_rc321f.json
python tests/test_budget_projection_rc321f.py
python tests/test_unified_projection_rc312.py
python tests/smoke_unified_projection_rc312.py
python tests/test_audit_rc312.py
```

Pour l'archive privée, ajouter `--private` à verify_release et `--private-mpi` au plan de réception. Ne pas publier cette archive. Sur infrastructure de recette isolée avec PostgreSQL 16, Docker, psql et psycopg :

```sh
python tools/recipe_postgres_rc301.py --execute --profile budget-unified --report ../pg_rc321f_budget.json
```

## Résultats et limites

15/15 scripts ciblés réussis, dont trois parcours navigateur. Le test spécifique budgétaire utilise 1 scénario et 7 lignes budget/forecast, 6 comparatifs travail/approuvé, 8 cas sources invalides et 21 corruptions injectées refusées avec rollback (y compris une divergence de période). Ces essais transactionnels sont réalisés sur un adaptateur SQLite de test. Quatre branches PostgreSQL des scripts ciblés sont explicitement ignorées. Audit statique : 19 schémas, 147 tables, 2 385 colonnes, 720 clés étrangères, 268 index déclarés, 28 vues, 45 fonctions, 254 triggers, 67 fichiers Python, 61 blocs JavaScript avec bundle privé, 172 routes dont 35 UI ; aucun écart structurel détecté par cet audit. La recette réelle reste bloquée à 0/24 profils : Docker, psql, psycopg et socket Docker indisponibles. Les 16 écarts de réception restent ouverts.

La projection n'est ni une migration de production ni une validation comptable ou fiscale. Les lecteurs SQL normalisés exposés, l'intégration transactionnelle complète, la sécurité réelle, les autres profils comptables et la BI native restent à finaliser. Aucune autorisation de bascule.

Rapports : `docs/AUDIT_RC321F.json`, `docs/TEST_RESULTS_RC321F.json`, `docs/POSTGRES_STATUS_RC321F.json`, `docs/RC321F_ECARTS.json`.
