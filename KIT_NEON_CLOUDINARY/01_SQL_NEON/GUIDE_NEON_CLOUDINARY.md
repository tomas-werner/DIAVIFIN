# DIAVIFIN V5.0 RC06.4 — Neon et Cloudinary

**Recette uniquement. NO-GO production.** Kit extrait de la RC06.4, sans changement de modèle métier ni migration des données réelles. Le registre pilote reste la source de vérité.

## 1. Neon : ordre d'utilisation

1. Dans https://console.neon.tech, sélectionner la base actuelle et exécuter intégralement `00_DIAGNOSTIC_NEON.sql` dans SQL Editor. Ce script ne lit que le catalogue. Conserver le résultat JSON (sans identifiants de connexion). Si des tables pilotes, normalisées ou autres objets existent, ne pas réinstaller par-dessus. Une base déjà normalisée doit d'abord être comparée à `02_CONTROLE_STRUCTURE_162_TABLES.sql`. Une migration différentielle nécessite les résultats de cette comparaison.
2. Pour installer la cible neuve de recette, créer un **projet Neon séparé**, sans données ni rôles DIAVIFIN préexistants. Choisir PostgreSQL 16 (version de référence de la recette locale), UTF-8, et créer une base exactement nommée `diavifin_test_normalized_cloud4`. Ne pas copier la production dans ce projet. Choisir le rôle administrateur de recette autorisé à créer les schémas et rôles. Ne pas l'utiliser comme rôle applicatif.
3. Exécuter intégralement `01_INSTALLATION_CUMULATIVE_RECETTE.sql`, idéalement avec psql et une connexion directe (non poolée), ou coller le fichier complet dans SQL Editor. Ne pas sélectionner des fragments. Exemple après configuration privée des variables libpq (PGHOST, PGDATABASE, PGUSER, PGPASSFILE, PGSSLMODE=verify-full, certificat de confiance) :

```sh
psql -X -v ON_ERROR_STOP=1 -f 01_INSTALLATION_CUMULATIVE_RECETTE.sql
```

Le fichier réunit 33 sources DDL historiques et leurs graines de référence. Leurs enveloppes BEGIN/COMMIT ont été remplacées par une transaction commune, avec réinitialisation des paramètres locaux entre blocs. Les garde-fous d'origine sont conservés. Le script refuse le mauvais nom de base, les schémas déjà installés, les objets métier dans public et les rôles de recette déjà présents. Ne jamais supprimer des rôles existants ou neutraliser ces garde-fous pour contourner une erreur. Les restrictions de rôles de Neon, les paramètres de session et la validité du regroupement doivent encore être vérifiés physiquement. Si erreur : conserver le message, arrêter, vérifier le catalogue avec 00 ; ne pas relancer en fragments. Les sources originales ordonnées et leurs SHA-256 sont disponibles pour la recette DBA.
4. Exécuter `02_CONTROLE_STRUCTURE_162_TABLES.sql` puis `03_CONTROLE_DROITS_RLS.sql`. Le premier compare le catalogue à l'inventaire statique : 20 schémas, 162 tables, 2507 colonnes, 778 FK, 365 formes de clés uniques, 28 vues. Examiner toutes les lignes BLOCK et REVIEW. Le second inventorie les droits du rôle courant ; il ne prouve pas l'isolation effective. Ces deux scripts sont en lecture seule. Les tests transactionnels sur données fictives et les tests d'accès avec deux sociétés restent obligatoires.
5. Ne pas changer `DIAVIFIN_DATABASE_URL` vers la cible normalisée : le backend pilote utilise une base séparée (19 tables public.pilot_*). Les URL de projection/migration sont distinctes ; les fonctions de projection restent désactivées avant recette. Ne pas utiliser des jeux de recette comme données réelles. L'installation du schéma ne migre pas les données ni ne crée un utilisateur de production.

## 2. Cloudinary : audit du code RC06.4

| Composant | Constat |
|---|---|
| backend/document_vault.py | Chiffrement AES-GCM des fichiers avec métadonnées authentifiées ; dépôt SQL d'abord ; lecture depuis le SQL avec contrôle des droits. 20 Mio maximum par document, 500 documents et 250 Mio par dossier pilote. PDF, PNG, JPEG, TIFF pour le dépôt direct. |
| backend/cloudinary_storage.py | Miroir facultatif, désactivé par défaut. Raw/authenticated, identifiant SHA-256 du contenu chiffré, sans écrasement, HTTPS signé côté serveur, vérification SHA-256 au retour. Pas d'export des métadonnées ou des clés, pas de suppression distante. |
| backend/import_center.py | Appelle aussi le miroir pour les pièces archivées par son parcours d'import. |
| backend/cloud_sync.py | Synchronisation explicite, y compris pièces retirées conservées ; vérification locale avant envoi ; compteurs succès/échecs. Aucun statut durable par document ni procédure de récupération automatique depuis Cloudinary. |
| backend/encrypted_backup.py et cloud_backup.py | Archive DFB chiffrée indépendante ; le pilote PostgreSQL de recette est exporté en SQLite portable, vérifié et restaurable sur cible isolée. Pas de téléversement DFB Cloudinary. Ne couvre pas les 162 tables de la cible normalisée. |
| backend/backup_job.py | Tâche SQLite locale, vérification d'âge et restauration ; timer Linux fourni comme exemple seulement, non installé. |

Cinq scripts locaux passés : test_cloud_vault_rc325a, test_cloud_backup_rc325a, test_integrations_v4rc17, test_encrypted_backup, test_backup_job_rc303. Services distants simulés ; pas de recette physique. Les SDK Cloudinary et Psycopg et les identifiants sont absents dans l'environnement d'audit. Aucune connexion ni modification de compte réalisée.

## 3. Paramétrage sur le serveur de recette

Installer les dépendances dans l'environnement Python du projet :

```sh
python -m pip install -r backend/requirements-cloud.txt
```

Compléter le .env backend existant, sans dupliquer les variables, sans écraser les clés et sans exposer les secrets au frontend ou à GitHub. Pour Cloudinary, créer un environnement de recette séparé ; renseigner les trois champs privés ou CLOUDINARY_URL (ne pas mélanger les deux modes).

```dotenv
DIAVIFIN_CLOUD_MIRROR=1
DIAVIFIN_CLOUD_NAMESPACE=diavifin-v5-recette
CLOUDINARY_CLOUD_NAME=
CLOUDINARY_API_KEY=
CLOUDINARY_API_SECRET=
```

Les fichiers archive.key et backup.key existants doivent être conservés séparément, avec permissions 0600 sur Unix. Ne pas régénérer une clé utilisée. La clé de sauvegarde doit être différente de la clé du coffre. La configuration Neon du pilote reste celle de la base pilote et non la nouvelle cible. Les valeurs peuvent être définies dans les secrets de l'hébergeur, qui priment sur .env.

```sh
python -m backend.cloud_start --config-only
python -m backend.cloud_start --check
```

Le second lance des vérifications de connexion (dont Cloudinary ping si activé), sans création de tables ni dépôt. Pour vérifier l'aller-retour d'un unique objet fictif chiffré, depuis une recette correctement configurée :

```sh
python -m backend.integration_readiness --network --cloudinary-canary --confirm-synthetic-upload
```

Cette commande écrit un objet synthétique, dans un namespace de test distinct ; il peut rester sur Cloudinary. Le rapport teste aussi PostgreSQL si configuré. Ne pas exécuter `python -m backend.cloud_sync --apply` avant accord sur le transfert des documents réels, région, confidentialité, quotas et rétention. Cette dernière commande envoie des copies chiffrées de tous les documents du coffre, même retirés ; elle ne publie pas de liens publics.

Dans la Console Cloudinary, Settings > Backup : vérifier Enable automatic backup, emplacement de stockage et Back Up Existing Assets si applicable. Cette option sauvegarde les actifs Cloudinary, pas la base Neon. Vérifier aussi les tailles maximales de raw assets permises par le forfait et la restauration effective. Documentation : https://cloudinary.com/documentation/backups_and_version_management et https://cloudinary.com/documentation/upload_parameters.

## 4. Sauvegarde et plan de reprise à terminer

- Neon : vérifier la fenêtre de restauration temporelle du forfait ; réaliser des exports PostgreSQL indépendants (`pg_dump -Fc` sur connexion directe) pour les deux bases lorsqu'elles existent ; garder dumps chiffrés et inventaire des rôles/configurations hors du serveur. Tester `pg_restore` sur une cible isolée. Ne jamais exporter vers un espace public. Un dump de base ne couvre pas tous les rôles ou secrets externes.
- Registre pilote : conserver les archives DFB chiffrées ; tester leur restauration complète et les clés indépendantes. Le moteur `backend.cloud_backup` est limité au pilote de recette ; la sauvegarde normalisée reste distincte.
- Cloudinary : conserver comme miroir des documents ; ajouter inventaire distant, preuve durable par document, reprise idempotente lorsque l'asset existe, file d'attente de réessai et restauration vérifiée. Les métadonnées et AAD nécessaires au déchiffrement sont dans SQL ; Cloudinary seul ne suffit pas. Les URL signées et clés ne doivent pas être partagées.
- Sauvegardes globales : choisir un stockage privé indépendant (par exemple stockage objet dédié). Si Cloudinary est retenu aussi pour une copie DFB, développer un adaptateur distinct, vérifier taille/quota, chiffrement, téléchargement, restauration et rétention ; ne pas assimiler le miroir actuel à cet adaptateur.
- Proposition à valider : sauvegarde quotidienne, conservation de 30 jours, copie hors site et test mensuel de restauration. Les objectifs RPO/RTO et la conformité des transferts de données sont à approuver.

## 5. Limites

Aucun accès Neon/Cloudinary en direct. Aucun test PostgreSQL physique ni exécution du SQL regroupé. Aucun changement de production ni publication de données. Le kit ne certifie pas la mise en production. La RC06.5 reste à intégrer après réception des diagnostics de recette.
