# DIAVIFIN V3.0 — RC32.1G | Lecteur SQL commun de recette

**Candidat de recette. NO-GO production.** Le registre pilote reste la source maître. Aucun nouveau DDL, aucune permission RLS supplémentaire, aucun transfert d'approbation comptable et aucun accès HTTP au lecteur commun. MPI est un jeu de test confidentiel facultatif, et non le référentiel du projet généraliste.

## Périmètre développé

- `backend/unified_read.py` relit une projection commune déjà publiée, à partir d'une sauvegarde SQLite cohérente du pilote. Vérification de la révision, de l'empreinte SHA-256 de l'état, du manifeste et des correspondances, du scellement du journal, des références SQL nécessaires au journal et au budget, des trois axes analytiques, des affectations de factures et des scénarios/lignes budgétaires. Une divergence interdit la restitution du résultat. Les autres valeurs commerciales du modèle normalisé ne sont pas certifiées par ce lecteur.
- Le journal restitué est issu de SQL, avec les identifiants source, compte, axes, débit/crédit exacts et pagination de 1 à 100 lignes. Le comparatif relit les budgets et le journal projeté (MAD, classes 6/7, établissements agrégés, écart signé = réalisé - budget). Une source absente reste nulle, distincte de zéro. Les statuts budgétaires du pilote sont des métadonnées, pas des approbations officielles SQL.
- `normalized_read.py` rejette une projection commune avec le lecteur historique de 19 tables. Le lecteur commun est accessible uniquement via le module de recette opérateur, pas via le navigateur. L'interface de diagnostic explicite cette limite.
- Les 31 tables métier candidates à la projection et le DDL restent inchangés. Le rapport JSON est privé, écrit dans un nouveau fichier uniquement (permissions 0600 sur POSIX). Le test PostgreSQL de lecture après publication est intégré au profil existant `budget-unified`.

## Recette locale

Décompresser dans un nouveau dossier. Conserver les bases et sauvegardes existantes. Suivre les instructions d'installation RC32.1B.

```sh
python -m tools.verify_release
python -m tools.reception_v3 --report ../plan_rc321g.json
python tests/test_unified_read_rc321g.py
python tests/test_budget_projection_rc321f.py
python tests/test_projection_rc13.py
python tests/test_audit_rc312.py
```

Pour la version confidentielle : `--private` pour verify_release, `--private-mpi` pour le plan de réception. Ne jamais publier les données MPI sur un dépôt public.

## Recette PostgreSQL isolée (à effectuer)

PostgreSQL 16, Docker, psql et psycopg requis. Le profil crée et détruit sa propre infrastructure synthétique locale.

```sh
python tools/recipe_postgres_rc301.py --execute --profile budget-unified --report ../pg_rc321g_budget.json
```

Le nouveau lecteur opérateur exige une sauvegarde SQLite vérifiée du dossier correspondant exactement au manifeste publié, une base PostgreSQL normalisée jetable `diavifin_test_*`, l'accord explicite `DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST=1` et l'URL secrète `DIAVIFIN_UNIFIED_READER_URL` définie par l'opérateur. Ne pas enregistrer les secrets dans Git ni les afficher. TLS vérifié requis hors loopback. Le lecteur ouvre une transaction `REPEATABLE READ READ ONLY` avec délais SQL et refuse une base mêlant les tables pilotes. Il vérifie de nouveau la révision et l'empreinte de la sauvegarde après lecture. Aucune connexion de production ne doit être utilisée. Exemple de commande après configuration de l'environnement de recette :

```sh
python -m backend.unified_read --source ../copie-recette.sqlite3 --workspace ID_DOSSIER --report ../lecture-recette.json --offset 0 --limit 100
```

Le rapport peut contenir des données comptables sensibles. Choisir un répertoire privé et des ACL adaptées (notamment sous Windows) ; ne pas publier le rapport. Le lecteur n'est pas un service de sécurité multi-utilisateurs. L'activation HTTP et des rôles SQL dédiés nécessite une recette RLS effective. Le contrôle n'établit pas la complétude du réalisé ni de la migration, et n'est pas une certification des états de synthèse.

## Résultats et limites

17/17 scripts ciblés réussis (14 serveur/statique, 3 Chromium). Le test du nouveau lecteur vérifie une sauvegarde SQLite réelle, 9 lignes approuvées, 6 comparatifs SQL, les axes, la pagination, l'équilibre, les montants manquants, le budget à zéro, le refus de 4 demandes invalides et de 15 altérations simulées après publication. Le banc de test effectue également 21 injections avant commit avec rollback (tests hérités). Aucune modification de données par le lecteur en mode SQLite `query_only`. Cinq branches PostgreSQL explicitement ignorées dans les tests ciblés. Le lanceur réel a été bloqué avant connexion : Docker, psql, psycopg et socket Docker absents ; 0/24 profils réellement exécutés. Audit statique : 19 schémas, 147 tables, 2385 colonnes, 720 FK, 268 index déclarés, 28 vues, 45 fonctions, 254 triggers, 68 fichiers Python, 61 contrôles JavaScript avec bundle privé, 172 routes (35 UI) ; aucune erreur détectée sur le périmètre statique.

Les 16 écarts restent ouverts. L'intégration transactionnelle définitive, la validation PostgreSQL/RLS, l'exposition HTTP, les autres mappings et les recettes métier restent à faire. La base de production n'a pas été modifiée. Les nouveaux contrôles portent sur le périmètre journal/budget/axes, pas sur tous les champs des tables commerciales.

Rapports : `docs/AUDIT_RC321G.json`, `docs/TEST_RESULTS_RC321G.json`, `docs/POSTGRES_STATUS_RC321G.json`, `docs/RC321G_ECARTS.json`.
