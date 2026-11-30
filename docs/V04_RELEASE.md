# DIAVIFIN V0.4 — Registre SQL et transactions par enregistrement

## Portée et compatibilité

V0.4 reprend les sources de la V0.3b sans repartir de zéro. Les 18 modules métiers, 20 familles, 112 formulaires et 1 619 champs configurés, le moteur de saisie, les missions, imports Sage et fonctions financières indicatives sont conservés. Aucun fichier MPI, aucun compte de recette, aucune donnée réelle ni secret n'est fourni. Le HTML autonome reste individuel; le registre SQL et les transactions différentielles sont disponibles seulement dans le dossier partagé via le serveur local.

## Ce qui change

- Trois tables supplémentaires dans le pilote : `pilot_records` (enregistrements indexés par dossier, formulaire, exercice et statut), `pilot_record_events` (historique des lignes et auteur authentifié), `pilot_record_checkpoints` (révision de concordance). Les sept tables V0.3b sont conservées. Un enregistrement garde son JSON métier et dispose de colonnes relationnelles de contexte et de version.
- La version serveur de la ligne est distincte du compteur local `version` affiché par les formulaires. La version d'une ligne correspond à la révision du dossier dans laquelle elle a été modifiée pour la dernière fois.
- Sauvegarde différentielle automatique pour un lot de 1 à 500 lignes de formulaires, à partir de la dernière version chargée. Le client compare les enregistrements, pas les cellules. Une révision périmée du dossier peut être acceptée si les lignes concernées n'ont pas changé et que le contexte, les imports et la configuration sont identiques à ceux de la version de départ.
- Les changements de société, exercice, import, configuration et les lots plus grands restent en sauvegarde complète avec comparaison de la révision du dossier. Aucune fusion automatique de ces changements. Si deux utilisateurs modifient la même ligne, l'ensemble du lot est refusé avec HTTP 409, y compris ses lignes nouvelles. Les données non enregistrées restent côté client, exportables en JSON avant rechargement. Ne pas écraser le dossier manuellement avec une copie périmée.
- Les changements, l'index des lignes, l'historique individuel, la version complète du dossier et le checkpoint sont écrits dans une transaction unique. Le snapshot JSON de compatibilité reste la source utilisée par l'application ; l'index est une projection transactionnelle, et non une intégration aux 126 tables financières spécialisées. Toute modification directe des tables pilote en dehors des API est déconseillée.
- Le contrôle par un autre utilisateur, le verrouillage des lignes approuvées, les rôles et l'isolation par dossier restent vérifiés côté serveur. Ajout du contrôle du contexte obligatoire pour les formulaires modifiés. Les contraintes métier complètes (références internes, unicité par clé métier, montants, clôtures, workflow spécifique aux imports, validations de tous les champs) ne sont pas encore imposées par le serveur. Les lignes différentes peuvent partager une dépendance métier : la fusion par ligne ne prouve pas la cohérence financière.
- Le bouton **Registre SQL** du dossier partagé permet de filtrer le registre sauvegardé par formulaire, exercice, statut et corbeille, et de consulter l'historique d'une ligne avec ses valeurs, auteur, action et révision. L'historique par ligne commence à la V0.4. Pour les lignes reprises de V0.3b, l'événement `baseline` identifie l'état migré et le dernier auteur du dossier, pas nécessairement l'auteur initial de la ligne. Les anciennes versions complètes restent accessibles.

## Migration V0.3b -> V0.4

1. Arrêter le serveur V0.3b. Effectuer une sauvegarde SQLite indépendante avec `BACKUP_WINDOWS.bat` ou `python -m backend.backup`; conserver une copie hors du projet. En cas de stockage PostgreSQL pilote, effectuer une sauvegarde `pg_dump` et valider une restauration de test avec l'administrateur de la base.
2. Décompresser V0.4 dans un nouveau dossier. Copier **une copie de test** de `data/collaboration.sqlite3` vers `data/collaboration.sqlite3` sous la racine V0.4 ; si une URL de base personnalisée est utilisée, pointer V0.4 vers la base de test restaurée. Ne pas remplacer les fichiers d'une installation de production.
3. Installer les dépendances du projet (`pip install -r backend/requirements.txt`), ou `backend/requirements-postgres.txt` si PostgreSQL. Conserver l'administrateur existant ; ne pas le réinitialiser. Avec la même URL de test, exécuter `python -m backend.migrate_records --apply`, puis `python -m backend.migrate_records`. Le script initialise les tables additives si nécessaire ; le mode sans `--apply` contrôle et signale les dossiers en attente (code 2) sans remplir leurs lignes. Le script Windows `MIGRATE_RECORDS_WINDOWS.bat` est une alternative après installation des dépendances dans `.venv`.
4. Contrôler que `pending` est nul à la deuxième exécution et que le nombre d'enregistrements correspond aux dossiers. La reprise est idempotente. Une vérification incohérente échoue sans écraser l'index. Un dossier non migré est également repris à sa première lecture/écriture authentifiée. Une migration réussie ne change pas la révision ni le contenu historique de l'instantané V0.3b.
5. Démarrer le serveur `START_WINDOWS.bat` ou `python -m backend.server`, ouvrir `http://127.0.0.1:8080/collaboration`, se connecter et ouvrir un dossier. Vérifier les exercices, les lignes existantes, leurs historiques et les états financiers. Refaire la recette métier sur un environnement isolé.
6. En cas d'échec, arrêter V0.4 et restaurer la copie V0.3b antérieure. Ne jamais faire écrire V0.3b et V0.4 simultanément dans une même base : l'index deviendrait incohérent. Si des écritures ont eu lieu après migration, leur récupération demande une réconciliation explicite, et non un retour en arrière aveugle.

Pour un projet vide : initialiser `INIT_ADMIN_WINDOWS.bat` une fois, puis démarrer normalement. Les tables sont créées automatiquement. Aucun mot de passe prédéfini.

## API nouvelles et adaptées

Toutes les routes utilisent l'authentification et les affectations de la V0.3b. Les écritures exigent `X-DIAVIFIN-Request: workspace` et le rôle `editor` ou `reviewer`.

| Méthode et route relative à `/api/collab/workspaces/{wid}` | Comportement |
|---|---|
| GET `/` (sans slash final nécessaire) | Dossier complet, révision globale et `row_revisions` |
| PUT `/` | Sauvegarde complète CAS compatible avec V0.3b ; réponse avec versions par ligne |
| PATCH `/records` | Lot atomique ; base et révisions attendues par ligne ; réponse avec état consolidé |
| GET `/records?form_code=...&year_id=...&status=...&include_deleted=false&offset=0&limit=100` | Liste filtrée et paginée ; limite 200 |
| GET `/records/{rid}/history?offset=0&limit=50` | Historique individuel paginé ; limite 100 |
| GET `/history` et `/history/{revision}` | Historique complet V0.3b conservé |

Exemple minimal de PATCH (identifiants fictifs, valeurs illustratives ; remplacer par les révisions effectivement lues) :

```json
{
  "base_revision": 5,
  "changes": [{
    "form_code": "core.establishment",
    "expected_revision": 4,
    "record": {"id":"row-a","company":"company-a","year":"","status":"draft","version":2,"values":{"code":"E1","name":"Agence de test"}}
  }]
}
```

Pour créer une nouvelle ligne, `expected_revision` doit être `null`. Une réponse 409 peut fournir `detail.record_ids` et `detail.current_revision`. Une modification locale ne doit pas être réessayée avec de nouvelles révisions sans contrôle humain si le conflit touche la même ligne. Les changements sont conservés dans la copie locale non sauvegardée.

## Tests et limites

- `python tests/test_collaboration.py` : succès (authentification, restrictions, historique, approbation, sauvegarde, réouverture).
- `python tests/test_records.py` : succès SQLite temporaire (reprise V0.3b simulée, idempotence, pagination, isolation, deux requêtes véritablement concurrentes sur lignes distinctes, collision même ligne, rollback atomique, corbeille, approbation, contexte périmé, vérification de la projection, reprise après redémarrage).
- `python tests/smoke_records_browser.py` : succès Chromium avec API FastAPI réelle via transport de test en mémoire. Portail, deux sessions, conflits, fusion, registre filtré, historique et versions. Pas de recette HTTP sur poste réel.
- Le DDL PostgreSQL additif `database/migrations/0003_pilot_records.sql` est compilé pour PostgreSQL ; pas d'exécution ici. L'adaptateur SQLAlchemy PostgreSQL est préservé. Le test `test_records.py` peut être exécuté sur une base PostgreSQL vierge dédiée dont le nom commence par `diavifin_test_`, en renseignant `DIAVIFIN_TEST_DATABASE_URL=postgresql+psycopg://...` et `DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST=1`. Installer `requirements-postgres.txt`. Le test crée des données synthétiques et les laisse dans cette base dédiée : ne jamais l'exécuter sur une base réelle.
- L'index est compatible avec le pilote, mais ne remplace pas le mapping des tables du socle financier et ne supprime pas le coût de lecture/écriture des instantanés entiers. Les lectures multirequêtes du registre prennent aussi un verrou de dossier pour la cohérence. Lots limités à 500 lignes ; pas de dimensionnement ni de test de charge à grande échelle. Avant généralisation, prévoir la normalisation métier, la gestion fine des dépendances et des transactions, des migrations versionnées, des performances, et une validation de sécurité complète.
- Le serveur est strictement local (loopback). Pas de HTTPS, MFA, SSO, RLS, chiffrement des sauvegardes ni déploiement collectif en production. Les services OCR/Office restent auxiliaires locaux. Ne pas rendre le serveur accessible sur le réseau ni utiliser des données réelles avant la recette de sécurité.
- Toujours tester la migration et la restauration avec une copie, puis faire approuver les règles d'accès, de conservation et d'exploitation. La fusion Avialux reste bloquée par l'accès/licence, le plan comptable MPI est reporté comme demandé. V0.4 est un pilote, non une V1.0 certifiée.

### Non-régression complémentaire

`python tests/smoke_api.py` : succès (santé, HTML, import XLSX, export XLSX/DOCX/PPTX). Compilation Python et syntaxe JavaScript réussies. La relance de `smoke_missions.py` a dépassé le délai de recette combiné ; son résultat n'est pas reconfirmé dans V0.4. Les tests autonomes complets et la recette HTTP réelle restent à rejouer sur poste cible.
