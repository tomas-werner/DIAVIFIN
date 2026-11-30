# DIAVIFIN 1.0 RC4 — Guide de recette et exploitation

## Périmètre et statut

La RC4 est additive : elle conserve les 18 modules, 115 formulaires, 1 645 champs, les 54 formules du moteur financier et les 13 tables du registre collaboratif. Elle ne modifie pas les données des versions précédentes et ne prétend pas résoudre les écarts CGNC ni les permissions fines de production. Aucun fichier réel, compte configuré, certificat ou clé n'est fourni. Le HTML autonome reste une version individuelle.

Nouveautés :
- Diagnostic administrateur `/operations` : comptes, dossiers, lignes, révisions et état des services; l'API est réservée à l'administrateur. Aucun chiffre financier, mot de passe, clé ou URL de connexion n'est renvoyé.
- Installation distincte du démarrage, diagnostic préalable sans création de base, port local configurable.
- Sauvegarde SQLite complète chiffrée avec clé indépendante, intégrité vérifiée avant chiffrement et après déchiffrement; restauration en nouvelle base et révocation des sessions.
- Profil TLS de recette explicite, désactivé par défaut. Hôte/origine exacts, proxy loopback, cookies Secure, authentification OCR/exports, documentation API désactivée, contrôle du corps de requête (32 Mio; 16 Kio pour login) et 8 requêtes d'écriture admises simultanément par processus. Une requête excédentaire est refusée; ce n'est pas un WAF ni une défense complète contre le déni de service.
- Passerelle de préparation normalisée sur cinq tables, avec provenance, validation décimale et contrôles de références. L'écriture PostgreSQL reste à tester.

## Installation locale (Windows)

1. Décompresser dans un nouveau dossier. Ne jamais écraser une ancienne installation avec sa base ou ses clés.
2. Installer Python 3.11/3.12 et Node.js 22, puis Tesseract avec `fra`, `eng` (et `ara` si nécessaire). Python 3.13 a été utilisé pour la recette ici.
3. Lancer `INSTALL_WINDOWS.bat` (connexion Internet pour les dépendances). Contrôler le résultat.
4. Initialiser un administrateur nominatif avec `INIT_ADMIN_WINDOWS.bat`, une seule fois. Ne jamais partager le mot de passe. Provisionner le coffre avec `INIT_ARCHIVE_KEY_WINDOWS.bat`, puis la clé de sauvegarde avec `INIT_BACKUP_KEY_WINDOWS.bat`.
5. Lancer `START_WINDOWS.bat`. Ouvrir `http://127.0.0.1:8080/collaboration` puis le Centre d'exploitation dans l'administration.
6. Si le port est pris, fermer proprement l'ancien serveur, ou définir `DIAVIFIN_PORT=8081` dans la console avant `START_WINDOWS.bat` et utiliser cette adresse. Pour le serveur de recette, conserver uniquement le bind loopback.

Les fichiers `.bat` ne sont pas exécutés sous Windows dans cette livraison. Sous Linux, `bash INSTALL_LINUX.sh`, `.venv/bin/python -m backend.collaboration init-admin --login admin-recette --name "Administration recette"`, `.venv/bin/python -m backend.archive_key`, `.venv/bin/python -m backend.encrypted_backup init-key`, puis `bash START_LINUX.sh`.

## Migration depuis la RC3

Arrêter l'ancienne instance. Faire une sauvegarde vérifiée et conserver l'ancienne installation intacte. Tester une copie de la base sur la RC4 avec **les mêmes clés du coffre**; ne jamais en générer une nouvelle pour un coffre existant. Vérifier la connexion, les dossiers, les rapports et la restauration. Le registre conserve 13 tables pilotes; aucune migration destructive n'est ajoutée par la RC4. Les scripts SQL normalisés sont distincts et ne sont pas utilisés par le serveur pilote.

## Sauvegarde intégrale chiffrée

Les commandes suivantes utilisent la base SQLite locale; remplacer les chemins si une base personnalisée est utilisée. Les clés de sauvegarde et de coffre sont indépendantes (32 octets chacune), à conserver séparément, hors Git, avec ACL système strictes et copie protégée. Ne jamais régénérer une clé perdue pour tenter de lire une ancienne sauvegarde.

```bash
python -m backend.encrypted_backup init-key
python -m backend.encrypted_backup seal --source data/collaboration.sqlite3 --destination data/backups/recette-001.dfb
python -m backend.encrypted_backup restore --source data/backups/recette-001.dfb --destination data/recette-restore.sqlite3
```

Utiliser l'interpréteur du venv. La commande `seal` utilise l'API SQLite backup, vérifie le registre, les blobs et les preuves, puis chiffre la copie entière en AES-256-GCM (nonce aléatoire, en-tête authentifié, tag vérifié). Elle refuse une destination existante. `restore` déchiffre dans un dossier temporaire protégé, authentifie **avant** de restaurer, vérifie la copie et efface les sessions dans la nouvelle base, sans toucher à l'original. Les données en clair pendant l'opération et la base active exigent un volume chiffré, des ACL et un accès OS limité; la suppression de fichiers temporaires n'est pas un effacement physique garanti. La base PostgreSQL nécessite des procédures natives distinctes. Les scripts ne créent aucune planification automatique : configurer la fréquence, la rétention et la copie hors machine avec l'IT, et faire un exercice de restauration régulier.

## Profil HTTPS de recette (équipe IT, données synthétiques uniquement)

Le lancement standard reste local. La configuration n'est pas un feu vert de production. Préparer un réseau privé de test, une adresse et un nom DNS autorisés, un certificat de confiance, des comptes nominatifs, un pare-feu et un utilisateur OS dédié. Ne jamais ouvrir le port upstream 8080 sur le réseau. Les modèles `deployment/nginx.recipe.conf.example`, `deployment/diavifin.recipe.service.example` et `deployment/recipe.env.example` contiennent des valeurs fictives à remplacer; ils n'ont pas été exécutés. Vérifier le proxy (`nginx -t`) et le certificat sur l'infrastructure cible.

Configurer un environnement distinct, avec `DIAVIFIN_DEPLOYMENT_MODE=tls-pilot`, `DIAVIFIN_SYNTHETIC_PILOT=1`, `DIAVIFIN_PILOT_ORIGIN=https://nom-de-recette` (exact, sans chemin ni slash final), une base de recette et des clés dédiées. Le proxy doit fixer Host et `X-Forwarded-Proto: https`, supprimer les en-têtes transférés fournis par le client et rester sur loopback. `backend.server` désactive le traitement automatique des proxy headers par Uvicorn, contrôle le pair local et le protocole fourni par le proxy de confiance. Restreindre les utilisateurs OS du serveur; un pair local est dans le périmètre de confiance. Exécuter `python -m backend.server` depuis le compte de recette. Ne pas contourner les contrôles ni exposer le service sur Internet. MFA/SSO, audit d'intrusion, protection réseau et volumétrie réelle restent à faire.

## Passerelle vers le SQL normalisé

Préparation en lecture seule sur une copie SQLite vérifiée :

```bash
python -m backend.normalized_bridge --source data/recette-restore.sqlite3 --workspace ID_DOSSIER
```

Le rapport contient le nombre de lignes éligibles, les formulaires exclus, les champs non transférés, la corbeille et les imports Sage exclus. Aucun montant ni nom n'est imprimé. Cinq tables sont concernées : `core.company`, `core.fiscal_year`, `core.period`, `accounting.statement_snapshot`, `accounting.statement_line`. Le code exige notamment devise, pays, référentiel, dates valides, liens société/exercice/période/version et montants à quatre décimales au maximum. Il refuse unités différentes de la devise (pas de conversion) et doublons. Les exercices sont ouverts et états importés en brouillon; les approbations originales sont conservées uniquement dans la provenance, non réappliquées. Les liens aux documents et groupes ne sont pas transférés. Corriger les données à la source ou traiter les exclusions après une revue.

Le mode `--apply-synthetic` est réservé à une base PostgreSQL jetable et vide de données métier, nommée `diavifin_test_*`, contenant déjà le socle SQL, avec `DIAVIFIN_TEST_DATABASE_URL` et `DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST=1`. Il crée une nouvelle organisation de test et la table `pilot_bridge.source_map` pour les identifiants sources, révisions, statuts et empreintes. L'écriture est transactionnelle et refuse une cible non vide. Le workflow GitHub Actions prépare une recette de ce transfert à la suite de la recette du SQL normalisé. **Ce mode n'a pas été exécuté ici, faute de PostgreSQL.** Aucun synchronisme ni API métier normalisée n'est encore fourni. Ne pas utiliser sur une base de production.

## Recette et suite

Exécuter `python run_recipe.py` (tests synthétiques) et `python tests/smoke_operations.py` (Playwright/Chromium). Les tests PostgreSQL sont séparés. Voir `TEST_RESULTS_RC4.md` et `PRODUCTION_GATE.md`.

Avant utilisation des collaborateurs sur données réelles, réunir : infrastructure et recette PostgreSQL, intégration complète des données normalisées, identités/MFA et sécurité, référentiels CGNC et fiscaux validés, recette métier par module, validation des projections FP&A/valorisation côté serveur, sauvegarde hors site et test de reprise, test de charge selon les effectifs et validation IT/direction. La licence et l'accès Avialux restent à confirmer. La RC4 est une candidate de recette, pas une V1.0 de production.
