# Mission Antigravity — DIAVIFIN V5.0 RC07.1

## Objectif et fichiers de référence

Agis comme architecte logiciel, développeur full-stack, administrateur PostgreSQL et ingénieur DevOps spécialisé en applications financières. Reprends DIAVIFIN V5.0 RC06.5 et prépare la RC07.1 : infrastructure, Neon, Cloudinary, sauvegarde, restauration et recette de déploiement. Effectue les travaux réalisables, pas seulement un plan. Le produit n'est pas autorisé en production à ce stade.

Dans le dossier de travail ouvert, lis d'abord `00_LIRE_AVANT_DE_COMMENCER.md`, puis :

- `DIAVIFIN_V4_RC22/` : code source cumulatif RC06.5 (le nom historique du dossier et le build HTTP 4.0-rc22 sont conservés).
- `KIT_NEON_CLOUDINARY/` : kit RC06.5 d'installation, sources SQL, configuration, outils de sauvegarde et preuves.
- `REFERENCES/DIAVIFIN_V5.0_RC06.5_Guide.md` : procédure technique complète, garde-fous et limites.
- `REFERENCES/DIAVIFIN_V5.0_RC06.5_Recette_Locale.json` et `REFERENCES/DIAVIFIN_V5.0_RC06.5_Controle_Archive.json` : preuves locales de la version livrée.
- Dépôt de référence, si accessible : https://github.com/tomas-werner/DIAVIFIN.git. Comparer sans écraser les modifications locales ni publier de données.

Le projet vise tous types de sociétés et secteurs, notamment au Maroc : CGNC, comptabilité, finance, contrôle de gestion, budgets, FP&A, projets, marchés, décomptes, commerce, risques, juridique/fiscal, reporting, BI, workflows et isolation multisociété. Préserver tous les modules, formulaires et développements historiques, la séparation frontend/backend et les interfaces existantes. Sage et Power BI restent des intégrations à préserver pour la suite.

## 1. Audit initial et environnement

- Vérifier le manifeste SHA-256 du code avant toute modification (`python -m tools.verify_release` depuis la racine du code). Conserver l'archive de référence et un état de départ.
- Inventorier l'architecture, les dépendances, endpoints, formulaires, relations SQL, workflows, migrations, tests, configuration, authentification, sauvegardes et intégrations. Vérifier le dépôt Git si disponible et identifier les écarts. Ne pas remplacer l'existant en bloc.
- Détecter le système d'exploitation, les outils et versions disponibles. Les nouveaux outils RC06.5 de sauvegarde exigent Linux/POSIX, notamment fcntl et permissions privées. Sur Windows, préparer WSL2/Linux ou un environnement compatible; ne pas supposer que la recette fonctionne nativement sous Windows.
- Utiliser une branche Git dédiée ou un worktree isolé si un dépôt valide est disponible. Ne pas pousser, fusionner ou déployer sans accord. Documenter les changements et les tests.
- Installer les dépendances d'après les fichiers existants, notamment `backend/requirements-cloud.txt`, et prévoir Psycopg, `psql`, `pg_dump`, `pg_restore` compatibles avec le serveur. Utiliser un environnement virtuel; demander l'accord avant installations système ou dépenses.
- Vérifier les variables réellement lues dans le code, `.gitignore`, les modèles `.env.example` et les environnements développement/recette/production. Ne jamais afficher ni transmettre les secrets; ne pas lire ou copier des clés privées inutiles. Ne pas inventer des identifiants.

## 2. Neon : diagnostic, installation et migration

Distinguer absolument le registre pilote (source de vérité) de la base normalisée cible. Inventaire statique à vérifier : 20 schémas, 162 tables normalisées, 2 507 colonnes, 778 FK, 365 formes de clés uniques, 28 vues historiques; 19 tables pilotes distinctes; 115 formulaires et 1 645 champs.

Dans `KIT_NEON_CLOUDINARY/01_SQL_NEON/` :

1. `00_DIAGNOSTIC_NEON.sql` : exécuter uniquement en lecture seule sur la base actuelle si accès disponible et autorisé. Identifier le projet/branche/base/rôle et les objets présents, sans exporter les données sensibles. Les contrôles 02/03 peuvent compléter l'inventaire en lecture seule.
2. `01_INSTALLATION_CUMULATIVE_RECETTE.sql` : installation réservée à un projet Neon de recette séparé, base vide nommée exactement `diavifin_test_normalized_cloud4`, données fictives seulement. Ne jamais exécuter sur la base actuelle; ne pas contourner les garde-fous. Comparer avec les 33 sources historiques.
3. `02_CONTROLE_STRUCTURE_162_TABLES.sql` et `03_CONTROLE_DROITS_RLS.sql` : inspecter les résultats, identifier les BLOCK/REVIEW et corriger les scripts de recette de manière justifiée. Contrôler colonnes, PK, FK, contraintes, index, vues, fonctions, triggers, droits et RLS; ne pas se contenter de compter les objets.
4. Préparer un script différentiel transactionnel adapté à la structure effectivement observée sur Neon (pas de script de production inventé). Prévoir préconditions, ordre des dépendances, sauvegarde et rollback. Tester en recette. L'exécution sur la base réelle nécessite validation explicite, après preuve de restauration. Aucun DROP, TRUNCATE, désactivation de sécurité ni écrasement des données réelles.
5. Reprendre les recettes RC06.1–RC06.4 : cartographie, transformations, correspondances d'identifiants, références, parcours spécifiques, réconciliation financière, débit/crédit, soldes, rapprochements, historiques et documents. Tester rollback, idempotence, isolation multisociété et restrictions d'accès avec rôles non privilégiés. Aucune activation comptable ni rejeu d'approbations sans procédure validée.

## 3. Cloudinary : documents et copies distantes

- Cloudinary est un miroir documentaire et un stockage de copies chiffrées, non le moteur de base de données. Conserver les relations et métadonnées dans SQL. Conserver aussi une sauvegarde indépendante de Neon et Cloudinary.
- Vérifier les variables de `KIT_NEON_CLOUDINARY/02_CONFIGURATION/CONFIG_BACKUP.example` et les références historiques : `DIAVIFIN_CLOUD_MIRROR`, `DIAVIFIN_CLOUD_NAMESPACE`, `CLOUDINARY_CLOUD_NAME`, `CLOUDINARY_API_KEY`, `CLOUDINARY_API_SECRET`, `DIAVIFIN_RC065_PG_SOURCE_URL`, `DIAVIFIN_RC065_PG_RESTORE_URL`, chemins des clés existantes. Ne pas modifier `DIAVIFIN_DATABASE_URL` du pilote pour le pointer vers la cible normalisée. Ne pas écraser le .env actif. Les secrets restent côté serveur uniquement.
- Utiliser un compte/environnement Cloudinary de recette dédié et un namespace finissant par `-recette` ou `_recette`. Vérifier quotas, limites de fichiers, droits, conservation, localisation et coûts; aucune souscription ni dépense sans accord.
- Exécuter les diagnostics et canaris du guide, uniquement avec données fictives sur les ressources de recette autorisées : API, upload raw/authenticated, téléchargement autorisé, refus des accès non autorisés, AES-GCM, SHA-256, non-écrasement, contrôle des métadonnées, reprise sur erreur, synchronisation et restauration.
- Proposer une organisation logique par environnement et société, type documentaire et sauvegarde, compatible avec les références existantes. Ne déplacer aucun fichier historique et ne modifier aucune ACL réelle. Les métadonnées et identifiants de sociétés ne doivent pas être exposés dans les objets distants.

## 4. Sauvegardes et restauration RC06.5

Réutiliser les moteurs `backend/backup_job.py`, `backend/encrypted_backup.py`, `backend/cloud_backup.py`, `backend/cloudinary_storage.py`, `backend/cloud_sync.py`, `backend/document_vault.py`, `backend/restore_copy.py` et les nouveaux outils :
- `tools/v5_rc065_pg.py` : dump natif chiffré PGDFB.
- `tools/v5_rc065_remote.py` : copie distante et récupération d'archives chiffrées.
- `tools/v5_rc065_documents.py` : contrôle du miroir documentaire et relances explicites.
- `tools/v5_rc065_freeze.py` : comparaison d'une copie figée et d'une sauvegarde fraîche.

Suivre strictement `REFERENCES/DIAVIFIN_V5.0_RC06.5_Guide.md` pour les commandes, chemins privés et restrictions de recette. Utiliser des clés indépendantes dédiées aux données fictives; préserver et sécuriser séparément les clés historiques, sans les régénérer. Ne jamais transférer les clés, SQL en clair ou données réelles sur Cloudinary sans autorisation.

Exécuter une vraie restauration en base isolée vide `diavifin_test_restore_*`, distincte de la source. Vérifier aussi les rôles, propriétaires, ACL, RLS et séquences qui ne sont pas intégralement rétablis par le dump de recette. Tester une archive DFB, une archive PGDFB, le transfert distant, le téléchargement, la réconciliation, la révocation des sessions, la détection des modifications après gel, les preuves et le plan de retour arrière. Ne jamais restaurer par-dessus une base active. Ne jamais considérer la restauration native seule comme une recette métier.

Préparer les sauvegardes quotidiennes, contrôles d'intégrité, alertes et tests mensuels de restauration; proposer une rétention de 30 jours à valider, sans activer d'effacement automatique. Préparer une supervision et des jobs adaptés à l'hébergement réel. N'activer les tâches distantes qu'après validation des ressources et des coûts.

## 5. Frontend/backend, infrastructure et sécurité

Installer et démarrer en environnement de recette, compiler/tester le frontend, les APIs et leurs connexions. Vérifier formulaires, CRUD, navigation, imports/exports, workflows, permissions, sessions, rôles, journaux, sécurité (injections SQL, XSS, CSRF selon architecture, dépendances vulnérables, isolation et protection documentaire). Préserver le design et les fonctions historiques. Corriger les anomalies reproductibles sans masquer les erreurs ni affaiblir les protections.

Préparer configuration de déploiement, health checks, supervision et un tableau de bord d'administration (Neon, Cloudinary, migrations, sauvegardes, restaurations, erreurs, disponibilité). Utiliser des mesures réelles lorsque connectées et distinguer clairement les simulations. Ne pas publier de secrets ou de données de recette privées dans le dashboard.

## 6. Recette et livrables

Séparer preuves statiques, tests unitaires, simulations, intégration locale, tests physiques Neon/Cloudinary, sécurité, restauration et non-régression. Exécuter les tests historiques pertinents et les nouveaux tests; indiquer commandes, résultat, erreurs et preuves expurgées. Ne jamais déclarer un test distant réussi sans exécution réelle. Si un accès ou outil manque, préparer les scripts et documenter exactement le blocage; poursuivre les tâches indépendantes.

Livrer dans un dossier de sortie distinct :
- Projet complet RC07.1 et ZIP cumulatif, manifeste d'intégrité et inventaire des changements/suppressions.
- Kit Neon complet, diagnostic et migration différentielle conditionnée à l'inventaire réel; scripts Cloudinary et sauvegarde/restauration; modèles de configuration sans secrets.
- Rapport d'audit, tests et preuves, registre des anomalies et corrections, schémas d'architecture/SQL/modules, guides d'installation et de déploiement, checklist et éléments restants.
- Décision GO/NO-GO séparée pour la recette et la production. Ne pas autoriser une bascule, une migration réelle, une publication GitHub ou une modification destructive/coûteuse sans validation explicite de l'opérateur.

Nom de la livraison : **DIAVIFIN V5.0 RC07.1 — Infrastructure, Neon, Cloudinary et préparation du déploiement**.

Commence par un audit en lecture seule et par un plan fondé sur les fichiers disponibles. Réalise ensuite les étapes locales et de recette autorisées, conserve toutes les preuves et arrête les actions sensibles en attente d'approbation. Le registre pilote reste la source de vérité tant qu'une décision de bascule documentée n'a pas été prise.
