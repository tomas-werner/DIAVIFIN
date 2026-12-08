# DIAVIFIN V4.0 RC10 — Performance et concurrence

## Configuration

Les anciens `.env` restent utilisables. Les deux modèles RC10 ajoutent cinq paramètres facultatifs. Ils sont privés et ne sont pas transmis au navigateur.

| Variable | Défaut | Bornes |
|---|---:|---:|
| `DIAVIFIN_DB_POOL_SIZE` | 5 | 1–10 |
| `DIAVIFIN_DB_MAX_OVERFLOW` | 3 | 0–10 |
| `DIAVIFIN_DB_POOL_TIMEOUT_SECONDS` | 5 | 1–30 |
| `DIAVIFIN_DB_LOCK_TIMEOUT_MS` | 10000 | 100–30000 |
| `DIAVIFIN_DB_STATEMENT_TIMEOUT_MS` | 60000 | 1000–120000 |

Le pool est limité par processus pour SQLite fichier et PostgreSQL pilote ; SQLite mémoire conserve sa sémantique existante. Le timeout de verrou est appliqué par PRAGMA SQLite ou par option de connexion PostgreSQL. Le timeout par instruction est PostgreSQL uniquement, et doit être au moins égal au délai de verrouillage. Il ne constitue pas un délai global de transaction. Garder un processus serveur et ne pas augmenter les valeurs sans mesure. `python -m backend.cloud_start --config-only` affiche les limites sans secrets.

## Architecture

Les données, révisions, événements et points de contrôle restent dans une seule transaction du pilote. Les nouveaux enregistrements et événements sont regroupés par lots de 128 ; les mises à jour restent contrôlées individuellement (révision attendue et rowcount). La vérification intégrale du registre demeure obligatoire. Les payloads JSON identiques sont comparés directement ; les variantes d'ordre et de présentation sont contrôlées sémantiquement. Le contrôle des nombres non finis reste actif.

Le verrou commun des dossiers est partagé par les éditions, les droits, les workflows et la migration d'index. Sur PostgreSQL, `SELECT ... FOR NO KEY UPDATE` remplace la mise à jour sans changement de révision. Sur SQLite, cette mise à jour reste nécessaire. Les droits et l'état sont relus après verrouillage. Les lectures intégrales restent sérialisées. Aucun cache de données métier, aucune double écriture, aucune nouvelle table ni migration SQL.

En cas de saturation du pool ou de verrou reconnu, le serveur retourne 503 sans divulguer de requête SQL. Les autres erreurs DBAPI retournent 500 générique. Aucune relance automatique : après une perte de connexion, l'issue d'une transaction peut être incertaine. Actualiser et vérifier la provenance / les reçus avant de réessayer.

## Recette et hébergement

`python tests/test_db_runtime_v4rc10.py` exécute les tests sur une base SQLite fictive temporaire. Il vérifie le nombre d'appels d'insertion, l'annulation d'un lot après une violation de clé primaire, le refus de lecture sous verrou, la saturation réelle du pool et la reprise sans perte de données. `python tests/test_load_rc303.py` exerce huit éditeurs simultanés. Les timings locaux ne constituent pas des garanties de capacité.

Le workflow GitHub `DIAVIFIN synthetic recipe` ajoute une base PostgreSQL CI isolée `diavifin_test_rc10_runtime` pour répéter les vérifications et lire les délais de session. Ne pas exécuter ce test contre la base de travail. La recette TLS synthétique et locale existante reste le seul parcours HTTPS prévu ; aucun hébergement public ni bascule vers le modèle normalisé n'est autorisé ici. La validation Neon et Cloudinary réels reste à effectuer.
