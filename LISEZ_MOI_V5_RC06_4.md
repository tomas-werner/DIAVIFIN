# DIAVIFIN V5.0 RC06.4 — Recette transactionnelle et réconciliation

**NO-GO production.** Le registre pilote demeure la source de vérité. Cette livraison ajoute une vérification indépendante de la projection et un coordinateur de recettes PostgreSQL synthétiques. Aucune donnée réelle, aucun document, aucun compte utilisateur, aucun droit, aucune sélection comptable officielle n'est migré. Aucun DDL nouveau n'est ajouté au kit cumulatif. Le build HTTP historique demeure 4.0-rc22.

## 1. Nouveaux composants

- `tools/v5_rc064_reconcile.py` : reconstruit le plan RC06.2 depuis le jeu source en mémoire; réconcilie les IDs réels du `pilot_bridge.source_map`, les clés natives du journal projeté, les valeurs typées et les références sur la cible de recette. Aucune écriture, aucun accès HTTP. Ne reçoit pas un plan de migration externe.
- `tests/test_readback_rc064.py` : vérifie le nouveau contrôle sur la cible SQLite de test avec le moteur historique; injecte cinq corruptions supplémentaires puis les annule. Le chemin `--postgres` est réservé à une cible isolée et synthétique, et force un rollback après le contrôle avant de rejouer la transaction. Ce chemin n'a pas pu être exécuté ici.
- `tools/v5_rc064_recipe.py` : quatre profils isolés, chacun dans son propre cluster Docker PostgreSQL 16. Réutilise le runner historique et ses contrôles d'identité, d'exécution sans SKIP inattendu et de nettoyage de son propre volume. Le diagnostic structurel est reconstruit depuis l'inventaire et comparé octet pour octet au SQL RC06.1. Un écart BLOCK ou REVIEW empêche le succès automatique. Aucun DSN externe accepté.
- `tests/test_recipe_rc064.py` : contrat de lecture du diagnostic, prérequis, refus des rapports incomplets, des écarts, des mauvais périmètres et du faux succès sans étapes.
- `docs/v5_rc06_4/RECETTE_LOCALE.json`, `RECETTE_POSTGRESQL.json`, `DIAGNOSTIC.html` : preuves agrégées, sans données clients ni identifiants privés.

## 2. Profil de recette physique

| Profil | Cible | Périmètre |
|---|---|---|
| rc064-structure | diavifin_test_normalized_cloud4 | DDL cumulatif, comparaison exhaustive des objets déclarés et des types, contraintes, clés et vues couvertes par le diagnostic |
| rc064-transaction | diavifin_test_rc301_rc064_transaction | Projection unifiée, IDs SQL, valeurs, références, totaux, rollback après lecture, refus du doublon |
| v4-migration | diavifin_test_rc301_v4_migration | Recettes historiques de migration et parcours spécifiques, répétitions à blanc, conservation et réconciliation |
| cloud-journal | diavifin_test_normalized_cloud4 | Recettes historiques Alpha, rôles, isolation, journal officiel synthétique, lettrage, rapprochement et états |

Les deux profils utilisant le nom Cloud4 ne partagent **jamais** le même cluster : le coordinateur appelle le runner séparément pour chaque profil. Le journal officiel synthétique de Cloud4 sert seulement aux recettes historiques de comptabilité; il ne reçoit pas les écritures du registre pilote. Les parcours spécifiques sont traités séparément; la réussite de ces profils ne constitue pas la migration physique de tous les 115 formulaires ou des neuf parcours sur des données réelles. Le contrôle structurel attendu est 162 tables, 2 507 colonnes, 778 FK, 365 formes de clés uniques et 28 vues. Ce sont des valeurs de référence DDL, et non un comptage observé sur Neon.

## 3. Exécution locale (recette SQLite)

Depuis la racine, environnement Python avec dépendances historiques installées :

```sh
python -m tools.verify_release
python tests/test_readback_rc064.py
python tests/test_recipe_rc064.py
python -m tools.v5_rc064_recipe
```

Le coordinateur sans option produit un plan uniquement. Le contrôle de lecture compare les types, la valeur décimale exacte et les références réelles retournées par la cible. Les clés de la projection comptable ne sont pas inventées sous forme d'IDs SQL. La conservation des données exclues est contrôlée dans le plan; les huit lignes non projetées du jeu restent dans le registre source. Les 49 lignes projetées sont une démonstration synthétique, pas un recensement des données de MPI.

## 4. Exécution physique par l'IT

Préparer un poste de recette avec Docker Engine local (socket `/var/run/docker.sock`), Docker Compose, client `psql`, Bash, Node, et l'environnement Python du projet (`backend/requirements-postgres.txt`, notamment Psycopg 3). Aucune connexion Neon ni configuration de production. Exécuter sans optimisation Python et depuis la racine du projet :

```sh
python -m tools.v5_rc064_recipe --execute --report /chemin/prive/recette-rc064.json
```

Le fichier rapport doit être nouveau; le code de retour non nul est bloquant. Le coordinateur ne démarre pas si les prérequis sont absents et ne permet pas d'indiquer une URL de base. Pour chaque profil il faut une connexion réelle, toutes les étapes réussies, aucun SKIP inattendu, un readback physique et la suppression du volume de recette. La recette utilise des données synthétiques uniquement. Les profils complets restent à exécuter. Toute erreur DDL, différence de type ou de clé, divergence de lecture, permission inattendue ou échec de nettoyage impose l'arrêt et la revue du DBA.

Pour Neon, uniquement sur une branche autorisée de recette, lancer séparément les trois fichiers en lecture seule déjà livrés par RC06.1 : `00_DIAGNOSTIC_STRUCTURE.sql`, `01_DIAGNOSTIC_DROITS_RLS.sql`, `02_DIAGNOSTIC_CATALOGUE.sql`. Ne pas appliquer les lots Docker ou tests synthétiques sur Neon, ni coller un script d'installation en production. Les rapports de droits RLS sont des inventaires, pas des preuves d'isolation; les tests avec rôles restreints sont une étape distincte. Ne pas envoyer de mot de passe ou chaîne de connexion dans le chat.

## 5. Limites et étape suivante

Dans cet environnement, Docker, `psql` et Psycopg ne sont pas disponibles. Le coordinateur a été lancé avec `--execute` et s'est arrêté avant toute connexion ou écriture; 0/4 profils physiques réussis. Les sept scripts locaux sélectionnés ont réussi. Les vérifications indépendantes couvrent 45 lignes métier, 4 lignes de projection comptable, 457 valeurs, 84 références, avec 1 200 DH de débit et de crédit. Aucune bascule n'est autorisée et aucune sauvegarde restaurable réelle n'a été certifiée. RC06.5 préparera les procédures de sauvegarde/restauration, gel et reprise; la décision de bascule reste bloquée tant que la recette PostgreSQL, les liaisons des identités/documents, la restauration et les validations métier ne sont pas prouvées.
