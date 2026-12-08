# DIAVIFIN V4.0 RC15 — Conservation globale avant migration SQL

**Candidat de recette, NO-GO production.** Cette version traite la conservation préalable à la migration, pas la bascule définitive. Les 19 tables du registre pilote restent l'unique source opérationnelle ; les 150 tables normalisées sont une cible de recette. Aucun changement de schéma ni de paramètres `.env` n'est nécessaire.

## Nouveau contrôle opérateur

`backend/migration_preservation.py` fournit deux commandes hors ligne :

- `create` : contrôler une copie SQLite figée, inventorier tous les dossiers, copier et révoquer les sessions dans une zone temporaire privée, reconstruire cette copie (`VACUUM`), chiffrer avec la clé de sauvegarde existante, relire et restaurer l'archive, vérifier le schéma et comparer le contenu typé de toutes les tables hors sessions. Publier l'archive `.dfb` sans écrasement seulement après les contrôles.
- `inspect` : authentifier une archive `.dfb` existante (y compris les archives portables produites par `backend.cloud_backup`), restaurer dans un répertoire temporaire, vérifier les données et inventorier chaque dossier. Si une copie source figée est fournie, comparer également son contenu et rattacher la preuve à son SHA-256. Sans cette copie, aucune affirmation de fraîcheur par rapport à la source n'est possible.

Le rapport privé contient les compteurs par table et formulaire, les révisions, les empreintes des états, les lignes candidates à la projection, les lignes archivées ou non mappées, les brouillons de journal exclus, les dossiers non projetables, et les champs omis. Les droits, les documents et les historiques restent dans la sauvegarde du registre pilote : ils ne deviennent pas des données métier normalisées. Les identifiants de dossier et les diagnostics du rapport sont confidentiels.

## Prérequis impératifs

- Uniquement des données de recette fictives autorisées. Ne jamais travailler sur la base live : arrêter la source et disposer d'une copie autonome vérifiée, sans WAL ni journal SQLite non vide. Le programme contrôle son empreinte avant et après lecture et ne fait aucune bascule.
- Trois répertoires absolus distincts, appartenant à l'opérateur, en mode `0700` sous Linux : sources, espace temporaire chiffré, sauvegardes. Une copie source en `0600`. Le contrôle des permissions POSIX ne remplace pas les ACL Windows, le chiffrement du volume, ni une sauvegarde hors site.
- Les clés `DIAVIFIN_ARCHIVE_KEY_FILE` et `DIAVIFIN_BACKUP_KEY_FILE` existantes et distinctes, accessibles au processus, stockées séparément des volumes de sauvegarde et de travail. Ne pas régénérer les clés d'un dossier existant. Les documents et les secrets MFA nécessitent la clé de coffre, l'archive nécessite la clé de sauvegarde.
- Exécuter depuis la racine du projet, dépendances installées. L'exemple suppose des répertoires privés déjà préparés sur des volumes adaptés ; remplacer les chemins par les chemins absolus réels de recette.

## Commandes de recette

```bash
python -m tools.verify_release
python -m backend.migration_preservation create --offline-recipe \
  --source /srv/diavifin-recipe/sources/frozen.sqlite3 \
  --scratch /srv/diavifin-recipe/scratch \
  --archive /srv/diavifin-recipe/archives/preserved.dfb \
  --report /srv/diavifin-recipe/archives/creation.json
```

```bash
python -m backend.migration_preservation inspect --offline-recipe \
  --archive /srv/diavifin-recipe/archives/preserved.dfb \
  --scratch /srv/diavifin-recipe/scratch \
  --source /srv/diavifin-recipe/sources/frozen.sqlite3 \
  --report /srv/diavifin-recipe/archives/verification.json
```

Pour une base Neon de recette autorisée, la commande existante `python -m backend.cloud_backup create --recipe-only --archive /CHEMIN/ABSOLU/archives/neon.dfb --scratch /CHEMIN/ABSOLU/scratch` produit une archive portable après copie transactionnelle. Le nouvel `inspect` peut analyser cette archive sans connexion cloud. La comparaison avec une copie SQLite facultative prouve uniquement la parité avec cette copie, pas l'état courant de Neon. La connexion à Neon et le chemin PostgreSQL n'ont pas été exécutés dans cette étape de développement.

Codes de retour : `0` = archive vérifiée et plans préparables pour tous les dossiers ; `2` = archive vérifiée et au moins un dossier bloqué pour la projection ; `1` = erreur de contrôle. Même `0` n'autorise ni une migration intégrale ni une mise en production. Une archive ou un rapport existant ne sont jamais écrasés.

## Tests et réception

```bash
python tests/test_migration_preservation_v4rc15.py
python -m tools.reception_v3 --report ../plan-rc15.json
python run_recipe.py --jobs 4 --report ../local-rc15.json
python run_recipe.py --browser-only --report ../browser-rc15.json
```

Le nouveau scénario enregistre réellement des imports Sage, tiers, factures, règlements et banque, ainsi qu'un document chiffré et une politique de lecture. Il comprend trois dossiers, dont un vide non projetable. Il compare le contenu de 18 tables, contrôle la révocation de quatre sessions dans la copie et refuse une archive modifiée, une mauvaise clé, une source divergente, une base incohérente et un écrasement. Une sauvegarde portable issue du même moteur logique que le parcours cloud est aussi vérifiée localement. Les plans sont calculés mais aucune ligne n'est insérée dans le modèle normalisé par la nouvelle commande.

## Conditions restant à lever

1. Exécuter les 51 profils PostgreSQL sur des bases isolées et obtenir les preuves SQL réelles.
2. Compléter le mapping de tous les formulaires et de tous les historiques, droits, documents, statuts et reçus. Réconcilier la cible normalisée et les écritures, pas seulement la sauvegarde.
3. Développer et recetter la source d'écriture normalisée et le mécanisme de gel, delta, bascule et retour arrière. Ne pas activer de double écriture.
4. Achever les tests navigateur, les intégrations Sage natives et Power BI, les validations Neon/Cloudinary et l'hébergement distant.
5. Réception comptable/métier, sécurité indépendante et accord formel avant production.
