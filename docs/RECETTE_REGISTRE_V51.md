# DIAVIFIN V5.1 • Registre et restauration

## Utilisation locale

Ouvrir le centre des formulaires depuis un dossier autorisé. Choisir l’exercice
et filtrer les formulaires avec lignes actives, sans ligne active ou en attente
de validation. Les dossiers permanents sont indépendants de cet exercice.
La dernière révision affichée inclut les archivages. Une ligne archivée reste
dans l’historique et sort du nombre actif. Actualiser après une écriture dans
une autre fenêtre. Un accès filtré conserve son écran de consultation.

Le centre résume les lignes enregistrées. Un nombre positif ne certifie ni
les valeurs ni l’approbation métier. La grille permet de créer des brouillons
sur six référentiels selon le rôle. Les traitements spécialisés, la sauvegarde
du dossier et le catalogue SQL normalisé ont chacun leur périmètre. Le centre
ne crée aucun droit et ne branche pas une seconde base.

## Essai synthétique

Depuis la racine du paquet de recette, installer les dépendances du projet
et les dépendances de test. Utiliser un répertoire isolé sans données réelles.

- Exécuter `python tests/test_form_register_v51.py` pour la base SQLite temporaire.
- Pour PostgreSQL 16 ou 18, réserver une base neuve et vide
  `diavifin_test_rc301_v51_forms` sur `127.0.0.1` avec port TCP explicite et
  utilisateur de recette `diavifin_test`. Configurer la connexion de test via
  `DIAVIFIN_TEST_DATABASE_URL` au format `postgresql+psycopg` et définir
  `DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST=1` uniquement dans ce processus.
  Ne jamais déposer l’URL ni les clés dans un rapport.
  Exécuter `python tests/test_form_register_v51.py --postgres`.
- Exécuter `database/RC321B_pilot_head_audit.sql` avec arrêt à la première
  erreur sur la base de recette puis sur sa restauration isolée. L’audit
  indépendant lit les révisions, compare l’auteur et le contenu de chaque
  événement existant à sa version, puis compare le registre au dernier état.
  Comparer aussi les cinq tables entre la source figée et la copie restaurée.
- Exécuter `python tests/test_restore_copy.py` et
  `python tests/test_pilot_repository_rc321b.py` dans deux processus distincts.
  En cas d’écart, isoler la copie et conserver la source intacte. Aucune
  réécriture automatique de l’historique n’est prévue.

## Critères

Le scénario vérifie les valeurs obligatoires renseignées sur chaque formulaire,
la relecture des lignes et de leurs révisions après reconnexion, les rôles,
la numérotation sur dix chiffres et le rapprochement bancaire. Les comptes sont
des textes. Le journal équilibré et les affectations proviennent des services
du même backend. Les montants sont fictifs en MAD. Le JSON final donne les
effectifs par code et les refus attendus de la grille.

Le test ne valide pas 1 645 règles métier distinctes et ne déverrouille
aucun des huit formulaires historiques du catalogue SQL. Les vérifications
portent sur les événements enregistrés et la cohérence interne de la copie.
Elles ne démontrent pas l’authenticité d’une archive dont tous les éléments
auraient été remplacés ensemble. Conserver séparément les empreintes du lot.

Commencer la recette fonctionnelle par [le budget MPI](RECETTE_BUDGET_MPI_V5.md).
Les essais fictifs ne valent pas accord de production.
