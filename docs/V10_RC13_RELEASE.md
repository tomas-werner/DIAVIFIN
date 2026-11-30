# DIAVIFIN V1.0 RC13 — Projection SQL multi-sociétés

## Décision d'architecture

Le pilote collaboratif (18 tables, état JSON + registre transactionnel) demeure la seule source de vérité. Le socle financier (18 schémas, 132 tables métier et techniques proposées en RC12) n'est pas encore le moteur d'écriture. La RC13 prépare une copie relationnelle de recette, séparée du pilote. Aucun dual-write ni synchronisation continue. Une nouvelle projection exige une nouvelle base jetable vide. Aucun changement destructif au schéma pilote.

### Flux réel

```mermaid
flowchart LR
 A[SQLite pilote canonique] --> B[Copie cohérente vérifiée]
 B --> C[Plan de transfert 12 tables]
 C -->|transaction unique, PostgreSQL de recette| D[(Projection normalisée séparée)]
 D --> E[Manifestes et correspondance source/cible]
 U[Utilisateur DIAVIFIN] --> F[FastAPI: session, droits du dossier]
 F --> G[Connexion SQL dédiée à la société]
 G -->|SELECT + RLS session_user| D
 D --> H[Registre paginé, provenance]
 H --> F
 F --> U
```

### Extension de huit à douze tables

| Table | Traitement |
|---|---|
| core.company | Société |
| core.fiscal_year | Exercice |
| core.period | Période |
| accounting.account | Comptes et hiérarchie |
| accounting.balance_snapshot | Versions de balances |
| accounting.balance_line | Ouverture, mouvements, clôture générée par SQL |
| accounting.statement_snapshot | Versions des états |
| accounting.statement_line | Rubriques |
| operations.party | Client/fournisseur, références optionnelles vers le compte |
| treasury.bank_account | Banque, devise, compte lié |
| treasury.bank_statement | Relevé, dates, solde initial/final, période éventuelle |
| treasury.bank_transaction | Mouvement, sens, référence, chèque, solde et tiers |

Les quatre dernières tables sont nouvelles dans la passerelle. Une copie multi-sociétés accepte jusqu'à 50 plans, sur une cible vide, dans une transaction SQL unique. Tous les états officiels sont réinitialisés en brouillon (les statuts sources sont conservés dans le registre de provenance). Les champs non pris en charge, imports, documents et autres formulaires restent dans le pilote. Les montants utilisent Decimal à quatre décimales ; le sens bancaire est exclusif et le chèque conserve ses zéros. Le contrôle de solde du relevé est diagnostique : un brouillon peut être incomplet et le manifeste compte les écarts. Les références orphelines, dates hors contexte, doublons et précisions invalides bloquent la préparation. Au transfert, INSERT RETURNING compare les valeurs écrites et les clôtures générées ; toute divergence annule l'ensemble. Ce dernier chemin reste non exécuté sous PostgreSQL.

### Provenance et sécurité

Le transfert crée `pilot_bridge.projection_manifest` (révision source, empreinte d'état, société cible, résumé) et `pilot_bridge.source_map` (source -> identifiant SQL, statut et SHA-256 de la ligne source). Le script distinct `database/RC13_projection_rls.sql` ajoute `pilot_bridge.reader_scope` (un compte SQL par dossier/société), active et force RLS sur les 12 tables projetées et les trois tables techniques, et restreint le rôle groupe à SELECT. Les 132 tables de la cible RC12 ne sont pas modifiées par ajout de tables métiers ; les trois tables de projection sont des tables techniques séparées, total cible proposée 135 tables après transfert ET installation RLS, hors éventuels autres objets. Aucune connexion SQL directe n'est fournie à l'utilisateur final. Le serveur sélectionne la connexion privée par identifiant de dossier. `session_user` est indépendant d'une variable de session choisie par le client ; les prédicats de société sont également explicites dans les requêtes. La configuration doit être installée par un administrateur sur une base de recette exclusivement, avec des rôles dédiés non privilégiés. Les politiques restent à valider réellement sous PostgreSQL. Ne pas exposer le compte lecteur aux humains ni à Power BI avant cette validation.

API `GET /api/collab/workspaces/{wid}/normalized` : manifeste et couverture. Paramètres facultatifs `table`, `after`, `limit` (1–100), liste fermée de 12 tables et colonnes explicites. La révision ET l'empreinte de l'état source doivent correspondre pour lire les lignes. Accès complet au dossier requis ; pas d'accès filtré, pas d'écriture. Le serveur revérifie les droits et la source après lecture. Les montants décimaux et identifiants bigint sont transmis en chaînes, sans arrondi JavaScript. Les lignes affichent l'identifiant et le statut d'origine et l'empreinte source. Le manifeste prouve la provenance déclarée, pas l'absence de modification par un administrateur privilégié dans la cible. Le mode est désactivé par défaut ; la copie obsolète est bloquée (409).

## Recette PostgreSQL réelle à exécuter

1. Créer une instance **jetable**, pas de données réelles. PostgreSQL 16 est le profil de recette proposé. Installer `psql`, Python 3.11+ et les dépendances `python -m pip install -r backend/requirements-postgres.txt httpx`.
2. Configurer `PGHOST`, `PGPORT`, `PGUSER`, `PGPASSWORD`, `PGDATABASE=diavifin_test_projection` et `DIAVIFIN_TEST_DATABASE_URL=postgresql+psycopg://.../diavifin_test_projection` pour le même serveur. Ne pas inscrire les secrets dans Git. Définir `DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST=1` uniquement pour cette recette.
3. Exécuter `bash database/recipe_projection_rc13.sh`. Le script exige une cible vide, exécute la fondation, les migrations normalisées et les tests SQL RC12, puis crée deux dossiers fictifs, transfère les plans, installe les politiques RC13 et vérifie deux connexions SQL nominatives. Les comptes de test sont créés uniquement dans l'instance jetable ; détruire l'instance après la recette. Le workflow `.github/workflows/recipe.yml` prévoit aussi cette recette dans un service PG16 séparé. Aucun workflow GitHub n'a été exécuté ici.
4. Exécuter `database/recipe_pilot_rc12.sh` et la recette API du pilote dans une **autre** base jetable. Ne jamais mélanger les schémas.

### Préparer une copie de recette avec son propre pilote synthétique

- `python -m backend.normalized_bridge --source /chemin/pilote.sqlite3 --workspace ID_A --workspace ID_B` : préparation, aucune écriture distante.
- Pour transférer des dossiers de test seulement, initialiser une base jetable vide avec `database/recipe_normalized.sh` ; ajouter `--apply-synthetic` à la commande après configuration de l'URL et de l'accord explicite. Exécuter ensuite `psql -X -v ON_ERROR_STOP=1 -f database/RC13_projection_rls.sql` en administrateur de migration.
- Créer un rôle LOGIN dédié pour chaque société, sans SUPERUSER, BYPASSRLS, CREATEDB, CREATEROLE ni REPLICATION, membre uniquement de `diavifin_projection_reader` ; mot de passe fort via le gestionnaire de secrets/psql `\\password`. Ne pas lui attribuer de propriété ni d'autres droits. En tant qu'administrateur, insérer la correspondance en utilisant `INSERT INTO pilot_bridge.reader_scope(role_name,workspace_id,company_id) SELECT 'nom_du_role',workspace_id,company_id FROM pilot_bridge.projection_manifest WHERE workspace_id='identifiant_exact';`. Vérifier une seule ligne créée et tester les refus inter-sociétés avec le compte dédié. L'installation RLS est prévue pour une cible neuve, non pour une base en production.
- Créer **hors du projet** un fichier JSON privé `{ "identifiant_exact": "postgresql+psycopg://compte:mot_de_passe@127.0.0.1:5432/diavifin_test_projection" }` (adapter et encoder correctement les identifiants ; chmod 600 sous Linux, ACL privées sous Windows). Définir `DIAVIFIN_NORMALIZED_READER_CONFIG` sur ce fichier et `DIAVIFIN_ENABLE_NORMALIZED_RECIPE=1`. Le serveur n'accepte que les bases de recette `diavifin_test_*` et exige `sslmode=verify-full` hors loopback. Le diagnostic de configuration n'affiche pas les DSN. Redémarrer le pilote local et ouvrir le portail → Projection SQL (recette). Ne pas activer ce mode avec les données MPI.

## Limites explicites

- PostgreSQL, psycopg et Docker indisponibles dans cet environnement. Tentative `apt-get update` échouée sur la résolution réseau Debian. Les politiques RLS, la migration et le read-back INSERT RETURNING sont préparés, pas exécutés. Le test SQLite vérifie le plan et les requêtes/permissions API, pas la sémantique RLS PostgreSQL.
- Le pont actuel n'écrit pas dans une base officielle. 120 des 132 tables RC12 ne sont pas couvertes par le transfert. Aucun changement de plan comptable CGNC, fiscalité, agrégation de factures, comptabilisation du journal ou connexion directe Power BI n'est certifié. Les anciennes fonctions normalisées conservent leurs limites de recette. Le pilote JSON reste canonique.
- Les deux plans sont copiés en une transaction cible, mais leurs copies SQLite sont prises successivement ; les dates d'extraction et empreintes sont vérifiées séparément, pas un instantané de groupe atomique. Les références et statuts sont contrôlés, pas l'exhaustivité métier.
- L'API est en lecture seule, pour les membres en accès complet. Le RLS décrit protège les lignes par société, pas les champs, et repose sur la configuration des rôles par un administrateur de confiance. Les documents, vues dérivées et écritures normalisées ne sont pas ouverts au rôle lecteur. Aucun audit indépendant ni sécurité de production validés.
