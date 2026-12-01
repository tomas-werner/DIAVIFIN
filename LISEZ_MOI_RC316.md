# DIAVIFIN V3.0 RC31.6 — Livraison consolidée de recette

**NO-GO production.** ERP financier et comptable généraliste CGNC, multisociété et multisectoriel. MPI est exclusivement un dossier privé d'essai. Cette livraison regroupe les développements locaux, les contrôles d'intégrité et le dossier de réception ; elle n'est pas une mise en service certifiée.

## 1. Essai immédiat

Ouvrir `DIAVIFIN.html` dans Chrome, Edge ou Firefox. Créer une société fictive, son exercice et son plan comptable. Le HTML autonome permet de découvrir les interfaces et calculs locaux ; il n'applique pas les droits, workflows et contrôles partagés du serveur. Exporter une sauvegarde JSON si le navigateur n'autorise pas la persistance locale. L'édition privée `DIAVIFIN_MPI.html` n'est pas à diffuser.

## 2. Serveur local collaboratif

Décompresser le ZIP dans un répertoire privé neuf. Ne pas remplacer une installation ni une base existante. Python 3.11/3.12 et Node.js 22 sont requis pour la recette complète ; Tesseract avec `fra` et `eng` est nécessaire pour l'OCR. Connexion Internet nécessaire au premier téléchargement des dépendances.

Windows : `INSTALL_WINDOWS.bat`, `INIT_ADMIN_WINDOWS.bat`, `INIT_ARCHIVE_KEY_WINDOWS.bat`, `INIT_BACKUP_KEY_WINDOWS.bat`, puis `START_WINDOWS.bat`. Choisir un mot de passe unique au moment de la création de l'administrateur. Ne pas écraser les clés existantes.

Linux : depuis le répertoire du projet, en environnement de recette neuf :

```sh
bash INSTALL_LINUX.sh
.venv/bin/python -m backend.collaboration init-admin --login admin --name "Administrateur DIAVIFIN"
.venv/bin/python -m backend.archive_key
.venv/bin/python -m backend.encrypted_backup --help
bash START_LINUX.sh
```

La clé indépendante de sauvegarde est à provisionner conformément au guide RC30.3. Ouvrir `http://127.0.0.1:8080/collaboration`. Créer les dossiers de test et les habilitations explicites. Ne pas exposer ce serveur à Internet. Ne pas charger des données réelles non autorisées. Le mode TLS de recette est distinct ; voir `docs/RC316_FINALISATION.md`.

## 3. Recette et intégrité

Depuis le projet extrait, **avant modification ou exécution des tests** : `python -m tools.verify_release` (ajouter `--private` pour l'archive privée). Ce contrôle vérifie les empreintes des fichiers, pas la provenance d'une archive non signée. Exécuter `python run_recipe.py --jobs 3 --report recette_locale.json` ; ajouter `--browser` avec `--jobs 1` pour la suite navigateur (Chromium et Playwright requis). Les tests privés MPI exigent un accord explicite et l'archive privée (`--private-mpi`). Ne jamais les lancer en CI publique. Les tests utilisent des bases fictives isolées.

PostgreSQL 16 : sur une VM Linux/WSL de recette dédiée, installer Docker local/Compose, client psql et `python -m pip install -r backend/requirements-postgres.txt`. `python tools/recipe_postgres_rc301.py` affiche le plan. `python tools/recipe_postgres_rc301.py --execute --report recette_pg.json` lance et nettoie son propre cluster jetable. Ne pas utiliser une base d'exploitation. Les 17 profils doivent réussir ; aucune exécution réelle n'a été possible dans l'environnement de livraison.

## 4. Nouveau contrôle post-transfert

Sur des données exclusivement synthétiques et services de recette arrêtés, avec la clé d'archive appropriée conservée séparément, utiliser `python -m backend.pilot_transfer --source /chemin/source.sqlite3` pour le contrôle source. Le transfert requiert une base PostgreSQL de recette vide, réservée, et les variables `DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST=1` et `DIAVIFIN_MIGRATION_TARGET_URL` définies par IT dans un environnement local protégé. Ne pas mettre les identifiants dans un fichier versionné ou une conversation. `python -m backend.pilot_transfer --source /chemin/source.sqlite3 --apply-synthetic` crée la copie contrôlée. Puis **avant tout démarrage de cette cible** :

```sh
python -m backend.pilot_reconciliation --source /chemin/source.sqlite3 --report parite.json
```

Le contrôle reconstruit un candidat SQLite vérifié et sans sessions ; compare les 19 tables par valeurs typées et empreintes des lignes, en lecture seule sur la cible PostgreSQL 16. Le rapport indique les nombres de lignes et l'égalité du contenu sans révéler les valeurs. Toute session cible, dérive de schéma, erreur ou différence bloque la comparaison. L'accord de contenu ne valide pas les 147 tables normalisées et n'autorise aucun changement de base active. Les services doivent rester arrêtés : la comparaison porte sur deux instantanés, pas sur une synchronisation en direct.

## 5. Réception définitive

Consulter `docs/RC316_FINALISATION.md`, `docs/RC316_ECARTS.json`, `docs/AUDIT_RC316.json`, `docs/TEST_RESULTS_RC316.json` et `docs/POSTGRES_STATUS_RC316.json`. Les plans comptables exhaustifs, les traitements sectoriels et fiscaux, les connecteurs natifs Sage/Avialux, l'unification SQL, la sécurité réseau, la capacité cible et la réception métier restent à valider. Aucune production autorisée.
