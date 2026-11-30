# DIAVIFIN V2.0 RC14 — Database Integration

**Version candidate de recette, pas de production.** Le nom de la version finale devient DIAVIFIN V2.0. Cette RC14 fait suite à V1.0 RC13, dont les archives et guides historiques restent identifiables. Le numéro logiciel de l'API devient `2.0.0rc14` ; les formats d'état, identifiants et versions de modèles restent inchangés.

## 1. Architecture et périmètre

Le pilote canonique utilise 18 tables collaboratives. Le transfert de cette RC14 porte sur **ces 18 tables**, non sur la migration fonctionnelle vers les 132 tables du socle métier normalisé (135 objets tables proposés si on inclut les trois tables techniques de projection). Le pont RC13 reste couvert sur 12 tables métier. Aucune double écriture, synchronisation continue, bascule automatique ni nouvelle table métier n'est introduite.

```mermaid
flowchart LR
 A[(Pilote SQLite)] --> B[Copie cohérente isolée]
 B --> C[Contrôles de restauration et schéma]
 C --> D[Copie SQL transactionnelle]
 D --> E[(Pilote PostgreSQL jetable: 18 tables)]
 E --> F[Relecture exacte et contrôle des rôles]
 F --> G[Recette de l'API]
 A -. reste canonique .-> H[FastAPI]
 A -. projection séparée RC13 .-> I[(12 tables normalisées couvertes)]
```

## 2. Transfert développé

`backend/pilot_transfer.py` utilise une copie cohérente SQLite via l'API de sauvegarde, dans un répertoire temporaire privé. L'original n'est pas modifié. `restore_copy.verify` contrôle l'intégrité physique, les clés étrangères, les instantanés, le registre, les événements récents, les preuves financières, les politiques, le coffre chiffré, le MFA et les tâches. La clé documentaire/MFA d'origine doit être disponible séparément pour vérifier et relire les secrets et documents. Elle n'est ni copiée dans SQL ni incluse dans l'archive. La copie candidate révoque les sessions, conserve les compteurs MFA et les limites de connexion, et exige des connexions nouvelles après reprise.

Le transfert exige les 18 tables et leurs colonnes attendues. Les types sont vérifiés : chaînes limitées, UTF-8 sans caractère NUL, entiers 32 bits, booléens canoniques, binaires et NULL autorisés. Les valeurs JSON restent textuellement identiques ; pas de conversion flottante des données financières. Les données sont transférées dans l'ordre des dépendances, par lots de 64 lignes / environ 8 Mio (une ligne volumineuse est transférée seule). Chaque table est relue dans la transaction et son nombre de lignes et empreinte SHA-256 d'enregistrements typés sont comparés, indépendamment de la collation. Toute erreur annule la transaction. Les empreintes de contenu ne sont pas publiées ; le rapport agrégé contient les nombres et résultats, pas les lignes. Les tables de sessions sont créées mais vides.

Le transfert CLI n'accepte qu'un DSN PostgreSQL `postgresql+psycopg` avec hôte, utilisateur et mot de passe explicites, une base neuve `diavifin_test_*`, PostgreSQL 14+ UTF-8 (profil 16 recommandé), aucune option de redirection d'hôte et TLS `verify-full` hors loopback. Le nom de la base réelle est vérifié. L'accord `DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST=1` et l'option `--apply-synthetic` sont indispensables. La cible doit être vide, sans schémas métiers, tables ou autres objets relationnels / types / fonctions dans public. Verrou consultatif transactionnel pour les migrations coopérantes ; cible exclusivement réservée à la recette. Aucun écrasement, fusion ou mise à jour incrémentale. Le transfert n'est pas un outil de migration de production validé.

## 3. Schéma et droits PostgreSQL

- Le moteur enregistre toujours les 18 tables, y compris lors de l'initialisation CLI de l'administrateur. Cela corrige un risque d'initialisation partielle par le CLI.
- Le démarrage PostgreSQL est réservé aux bases de recette avec accord explicite. Les bases pilote et normalisée restent séparées. Un schéma existant incomplet ou comportant des tables inattendues est refusé ; pas de recréation silencieuse d'une table d'habilitation manquante. Une base test complètement vide peut être initialisée pour les anciennes suites. Le bootstrap SQLite conserve les migrations additives historiques.
- `database/RC14_pilot_runtime_grants.sql` est un script de recette **pour cluster jetable**. Il crée un rôle groupe sans LOGIN `diavifin_pilot_runtime`, accorde les droits DML sur le pilote et retire les privilèges publics CREATE / CONNECT / TEMPORARY / droits sur les tables. Le compte applicatif n'a ni propriété des tables, ni DDL, ni TRUNCATE, ni TRIGGER ; créer un LOGIN non privilégié séparément et lui accorder uniquement le rôle. Ne pas lancer ce script sur un cluster partagé, et ne jamais transmettre les identifiants SQL aux collaborateurs.
- `backend/postgres_readiness.py` vérifie en lecture seule l'identité de base, le schéma physique, UTF-8, la version, les droits DML, l'absence de droits privilégiés, de propriété ou de création. Il ne valide pas toute la sécurité de l'instance. La séparation propriétaire / runtime est vérifiée dans la nouvelle recette PostgreSQL préparée, non exécutée ici. Le compte runtime pilote a un accès DML global aux tables pilotes : l'isolation par dossier reste assurée par l'API. Les politiques RLS RC13 portent sur la projection distincte, pas ce pilote. Un audit indépendant reste indispensable.

## 4. Recette réelle sur un PC ou serveur de test

**Conditions :** instance PostgreSQL 16 dédiée et jetable, Python 3.11+ (3.12 proposé), Node 22, Docker si l'on utilise Compose. Ne jamais y charger de données réelles. Depuis le dossier extrait :

```bash
python -m pip install -r backend/requirements-postgres.txt httpx
python build.py
# Utiliser un mot de passe synthetique fort; ne pas l'inscrire dans Git.
read -rsp 'Mot de passe de recette: ' DIAVIFIN_RECIPE_PASSWORD; echo
export DIAVIFIN_RECIPE_PASSWORD
docker compose -f compose.transfer.rc14.yaml up -d --wait
export DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST=1
export DIAVIFIN_TEST_DATABASE_URL="$(python -c 'import os; from urllib.parse import quote; print("postgresql+psycopg://diavifin_test:"+quote(os.environ["DIAVIFIN_RECIPE_PASSWORD"],safe="")+"@127.0.0.1:55433/diavifin_test_transfer_rc14")')"
bash database/recipe_pilot_transfer_rc14.sh
```

Sous Windows, installer Python, Node et Docker Desktop ; lancer Compose et configurer les deux variables dans PowerShell, puis exécuter `python tests/test_pilot_transfer_rc14.py`. Le fichier Compose publie uniquement le port local 55433. Le script crée la base source de test en local, prépare et transfère les 18 tables dans la cible neuve, puis installe les privilèges, crée un LOGIN synthétique aléatoire, vérifie le diagnostic et tente un DDL interdit. Il reprend ensuite l'API avec le nouveau rôle, vérifie les sessions, MFA, coffre, preuves, tâches, droits et écritures concurrentes. Le cluster et les rôles sont jetables. Le deuxième lancement sur la même base doit être refusé ; recréer une nouvelle instance de recette, pas supprimer une base utilisée. `docker compose -f compose.transfer.rc14.yaml down -v` détruit uniquement le cluster de ce Compose et ses données de test : vérifier le nom du projet et l'instance avant exécution. Les anciens tests de la projection utilisent une autre instance ; ne pas les mélanger. Le workflow GitHub comporte un job dédié, mais il n'a pas été publié ni exécuté dans GitHub ici.

### Contrôle sans transfert, puis transfert de données fictives

```bash
python -m backend.pilot_transfer --source /chemin/pilote-synthetique.sqlite3
# Appliquer seulement sur une autre cible neuve distincte, jamais sur une base active.
export DIAVIFIN_MIGRATION_TARGET_URL='postgresql+psycopg://.../diavifin_test_migration'
export DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST=1
python -m backend.pilot_transfer --source /chemin/pilote-synthetique.sqlite3 --apply-synthetic
# Apres provisionnement d'un compte non privilegie, utiliser son DSN prive.
python -m backend.postgres_readiness
```

Le diagnostic utilise la variable privée `DIAVIFIN_RECIPE_RUNTIME_URL`, et non l'URL d'administration. L'outil d'application utilise uniquement `DIAVIFIN_MIGRATION_TARGET_URL`, jamais l'URL courante. La recette n'expose pas les DSN dans les sorties. En cas de coupure réseau au commit, l'état peut être ambigu : ne pas relancer sur la même cible sans l'inspecter. Le rapport ne certifie pas les données ni une bascule. Préserver l'original et les clés.

## 5. Plan de bascule futur (non exécuté, V2.0 uniquement après validations)

1. Recette PostgreSQL isolée et validation des rôles, RLS et SQL métier. Recette de sauvegarde PostgreSQL native (pg_dump/pg_restore) et restauration chiffrée, y compris les clés séparées. Test sur volumes réels autorisés dans infrastructure sécurisée.
2. Préparer une fenêtre d'arrêt des écritures, sauvegarde source vérifiée et environnement cible, copies et relecture, rapprochement métier. Pas de modification de la base originale pendant la coupure ; contrôler une révision finale stable. Le transfert actuel ne peut garantir une absence de nouvelles écritures après l'instantané si les utilisateurs restent actifs.
3. Autorisation IT et direction, configuration contrôlée des comptes et clés, contrôles de non-régression, connexions nouvelles. Retour arrière documenté : avant toute nouvelle écriture sur la cible, retour à l'original possible ; après de nouvelles écritures, un retour nécessite un plan de réconciliation, non implémenté. Ne jamais démarrer les deux bases en écriture simultanément.
4. Intégrer progressivement les tables relationnelles métier, réviser les autorisations et désigner une seule source de vérité par domaine. Ne pas considérer le transfert physique pilote comme la migration normalisée métier.

## 6. Limites

PostgreSQL, psycopg, psql et Docker sont absents de l'environnement actuel. Les tests réels PostgreSQL, SQL de privilèges, sémantique RLS, performance/volumétrie, sauvegardes natives et bascule ne sont pas exécutés. Les essais de transfert sur SQLite vérifient l'algorithme, les contraintes, le contrôle des valeurs et la reprise de l'API, pas le moteur PostgreSQL. Les copies temporaires contiennent des données sensibles (stockage privé, pas d'effacement sécurisé garanti) ; prévoir un disque protégé. Les scripts et la sécurité ne sont pas audités indépendamment. Le diagnostic ne certifie pas l'infrastructure. Aucune donnée MPI ou clé réelle incluse. Le plan comptable et les états officiels restent à obtenir/valider.
