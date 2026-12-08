# DIAVIFIN V4.0 RC9 — Configuration frontend, backend et architecture

**Statut : recette locale, données fictives uniquement. Pas d'autorisation de production.**

## Installation et conservation des données

Avant de remplacer le code, sauvegarder le dossier existant, la base de données et les clés indépendantes du coffre et des sauvegardes. Ne pas écraser le `.env`, les clés ni le dossier `data/` de l'installation actuelle. Le ZIP ne contient pas de `.env` actif, de clés, de données d'entreprise ou d'identifiants cloud.

Deux modèles sont inclus à la racine : `.env.example` (SQLite local) et `.env.neon.example` (PostgreSQL de recette). Les lanceurs d'installation créent un `.env` local si absent ; ils conservent tout fichier existant à l'identique. Pour choisir Neon lors d'une installation neuve, exécuter `INSTALL_WINDOWS.bat neon` ou `bash INSTALL_LINUX.sh neon`.

Sur un projet dont les dépendances sont déjà installées :

```powershell
.venv\Scripts\python.exe -m backend.configure_env --profile neon
```

Sous Linux : `.venv/bin/python -m backend.configure_env --profile neon`.

Si `.env` existe, compléter manuellement les paramètres manquants à partir du modèle ; la commande ne change jamais le profil d'une installation existante. Ne pas créer un deuxième `.env` dans `frontend/` ou `backend/`. Les variables du processus ont priorité sur le fichier. Les doublons et erreurs de syntaxe du fichier bloquent le démarrage. Le fichier doit être en UTF-8, avec une variable par définition et sans interpolation automatique des `$`.

### Paramètres de connexion Neon

Dans un environnement **distinct et jetable**, créer une base `diavifin_test_cloud` contenant seulement des données fictives. Dans la console Neon récupérer la chaîne directe, avec mot de passe encodé si nécessaire, et adapter le driver. Exemple fictif :

```dotenv
DIAVIFIN_DB_MODE=postgresql
DIAVIFIN_DATABASE_URL=postgresql+psycopg://USER:PASSWORD@HOST/diavifin_test_cloud?sslmode=verify-full&sslrootcert=system&channel_binding=require
DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST=1
```

Le modèle laisse volontairement l'autorisation à 0 et la chaîne vide. Une URL manquante ou interdite ne provoque pas un repli SQLite. `DATABASE_URL` est un alias accepté en mode PostgreSQL si la variable DIAVIFIN est vide ; utiliser de préférence une seule chaîne. Ne jamais utiliser la base métier en recette.

### Cloudinary et clés

Le miroir est optionnel et désactivé par défaut. Renseigner `CLOUDINARY_CLOUD_NAME`, `CLOUDINARY_API_KEY`, `CLOUDINARY_API_SECRET` (ou `CLOUDINARY_URL` à la place des trois), un namespace réservé à la recette, puis `DIAVIFIN_CLOUD_MIRROR=1`. Les fichiers originaux chiffrés restent dans SQL ; la copie Cloudinary est authentifiée, vérifiée et non publique. Aucun secret ni URL signée n'est envoyé au frontend.

`DIAVIFIN_ARCHIVE_KEY_FILE` et `DIAVIFIN_BACKUP_KEY_FILE` désignent deux clés distinctes de 32 octets. Réutiliser impérativement les clés existantes. Seulement si aucune clé n'a jamais été créée, exécuter `INIT_ARCHIVE_KEY_WINDOWS.bat` puis `INIT_BACKUP_KEY_WINDOWS.bat` (ou `python -m backend.cloud_cli archive_key` et `python -m backend.cloud_cli encrypted_backup init-key` depuis l'environnement Python du projet). Garder une copie protégée hors du dépôt. Sur Linux, les clés exigent des permissions 0600 ; le générateur crée également `.env` avec 0600. Sous Windows, restreindre les ACL du dossier de travail aux administrateurs autorisés.

### Configuration publique du frontend

`DIAVIFIN_PUBLIC_ENV_LABEL=recette` (valeurs : `recette`, `developpement`, `demonstration`). Ce libellé n'active aucune fonctionnalité ni autorisation. La version provient de `backend/release.py`. Le frontend HTML/JS est servi par FastAPI et utilise des chemins API relatifs à la même origine (`/api`). Le endpoint `GET /api/public-config` expose uniquement : `app`, `release`, `environment_label`, `scope`, `api_base_path`, `production_authorized` (toujours faux). Pas de chaîne SQL, clé Cloudinary, chemin de fichier ou identifiant utilisateur. L'écran d'accueil et l'écran collaboration affichent cette configuration ; l'HTML autonome conserve son fonctionnement hors connexion, distinct du registre serveur.

Ne pas ajouter `VITE_*`, `NEXT_PUBLIC_*`, `JWT_SECRET`, `SESSION_SECRET` ou une URL API externe sans développement explicite : le frontend n'utilise ni Vite ni Next.js, les sessions sont gérées par le serveur, et le périmètre actuel n'autorise pas de backend exposé sur Internet.

### Vérification avant démarrage

```powershell
.venv\Scripts\python.exe -m backend.cloud_start --config-only
.venv\Scripts\python.exe -m backend.cloud_start --check
```

La première commande valide la syntaxe, le mode SQL, les flags, les chemins de clés (présence/format seulement), le port et la configuration Cloudinary **sans connexion réseau ni création de base**. La seconde effectue les diagnostics de connexion PostgreSQL et Cloudinary activés, sans créer les tables ; elle ne prouve pas qu'un upload Cloudinary ou une sauvegarde réelle réussit. Sous Windows `CHECK_CONFIG_WINDOWS.bat --check` enchaîne les deux diagnostics. Le démarrage `START_WINDOWS.bat`, `START_LINUX.sh` ou `python -m backend.server` utilise le lanceur local commun. `backend.cloud6_host` reste le parcours TLS isolé ; il ne charge pas le `.env` local et ne se connecte pas à Neon. Les paramètres MFA / politiques de lecture / écriture doivent être activés après configuration et enrôlement, en recette dédiée.

## Architecture et séparation des responsabilités

```text
Navigateur (HTML/CSS/JavaScript, meme origine)
    | GET /api/public-config : champs publics fixes
    | /api/collab/...       : session et habilitations serveur
    v
FastAPI (boucle locale, TLS de recette via proxy dedie)
    |-- backend/cloud_config.py       : lecture .env privee
    |-- backend/project_config.py     : validation + contrat public
    |-- backend/cloud_start.py        : demarrage et diagnostic
    |-- backend/collaboration.py      : transactions pilote, droits
    |-- services imports / comptabilite / fiscalite / BI
    |-- backend/document_vault.py     : chiffrement des originaux
    v
SQLite local OU Neon PostgreSQL de recette (registre pilote)
    |-- SQL normalise : cibles de recette separees, projections controlees
    |-- export BI : CSV / Power Query, sans DSN Neon
    `-- Cloudinary : miroir chiffre optionnel (pas une base relationnelle)
```

Les 19 tables du pilote constituent la persistance opérationnelle actuelle. Le modèle cible PostgreSQL normalisé (150 tables, 727 clés étrangères dans l'inventaire RC8) est distinct. Les URL de restauration, projection, migration et journal Cloud4 restent vides tant que les recettes dédiées n'ont pas été passées. Ne jamais les faire pointer vers la base active. Aucun changement SQL ni transfert automatique de données dans la RC9.

Les fichiers de configuration de lecteurs qui contiennent des DSN doivent être placés dans `secrets/` ou hors du dépôt avec permissions restrictives, jamais dans le dossier source frontend. `.gitignore`, `.dockerignore` et le générateur ZIP excluent les fichiers `.env` actifs ; seuls les deux modèles racine sont publiés. Attention : ignorer un fichier ne retire pas un fichier déjà suivi par Git. Si des secrets ont été publiés, les révoquer/renouveler auprès des fournisseurs et nettoyer l'historique de façon coordonnée.

## Validation et limites

Les tests de cette version sont décrits dans `docs/V4_RC9_TEST_RESULTS.json`. Le manifeste `SHA256SUMS.txt` vérifie les fichiers livrés (pas une signature de provenance). La recette PostgreSQL réelle, les comptes Neon/Cloudinary, Power BI Desktop et le déploiement distant restent à valider. Le ZIP ne constitue pas un environnement de production. Aucun identifiant externe n'a été saisi ni aucune donnée distante modifiée.
