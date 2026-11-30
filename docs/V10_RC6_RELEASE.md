# DIAVIFIN V1.0 RC6 — Data & Security : confidentialité des lectures

**Version de recette sur données synthétiques, non autorisée pour la production.**

## Périmètre livré

Reprise de l'archive publiée RC5. Conservation des formulaires, moteurs, données de recette et outils de migration existants. Nouvelle table additive `pilot_read_policies` (16 tables du registre collaboratif). Le catalogue propose 109 formulaires et 836 champs standard éligibles à la consultation filtrée. Les 115 formulaires et 1 645 champs du catalogue complet restent disponibles dans le mode complet, selon les permissions d'écriture. La passerelle RC4 reste limitée à cinq tables normalisées : aucune nouvelle synchronisation PostgreSQL n'est réalisée.

## Installation et mise à niveau

1. Décompresser le ZIP dans un **nouveau dossier** ; ne pas écraser la RC5 ni une base active. Conserver les clés existantes (coffre, MFA dérivée, sauvegarde). Effectuer une sauvegarde et une restauration de recette selon `docs/V10_RC4_RELEASE.md` et `docs/V10_RC5_RELEASE.md`.
2. Installer les dépendances en suivant ces deux guides. Le moteur financier serveur nécessite Node.js 22. Démarrer `python -m backend.server` en utilisant une base de recette isolée. Le serveur reste local par défaut ; le profil TLS est réservé aux données fictives. Les scripts Windows et le réseau cible ne sont pas validés ici.
3. Le démarrage crée la table additive via SQLAlchemy `create_all`. Le DDL de référence est `database/migrations/014_pilot_read_policies.sql` ; l'exécuter uniquement sur une base candidate. Aucun changement de données métiers n'est effectué par cette migration.
4. Aller sur `/collaboration`, se connecter avec le compte administrateur déjà créé et ouvrir **Confidentialité des lectures** (`/read-permissions`). Créer une politique explicite pour chaque affectation avant d'activer le mode obligatoire. Configurer MFA et droits d'écriture comme décrit dans la RC5.
5. Après vérification des politiques, démarrer avec `DIAVIFIN_REQUIRE_READ_POLICY=1` (dans l'environnement du serveur, puis redémarrage). Dans ce mode, l'absence de politique équivaut à une consultation filtrée vide, y compris pour un administrateur affecté au dossier. Le panneau administratif reste disponible. L'exemple `deployment/recipe.env.example` active ce mode ; il s'agit d'une configuration de recette synthétique, pas d'une autorisation de production.

## Choisir une politique

- **Complet** : le dossier brut, les versions et les autres API historiques restent accessibles selon le rôle et les règles existantes. Les habilitations d'écriture RC5 continuent de s'appliquer. Accorder ce mode uniquement aux utilisateurs habilités à consulter l'ensemble du dossier.
- **Filtré** : le collaborateur est dirigé vers un registre de lecture seule. Sélection explicite des formulaires et champs, par famille, sans joker. `approved_only=true` par défaut : seuls les enregistrements actifs et approuvés sont visibles. Si cette case est décochée, les enregistrements actifs des autres statuts peuvent être consultés. Aucun enregistrement retiré n'est transmis. L'administrateur doit vérifier la sensibilité de la valeur elle-même (un champ libre peut contenir des informations confidentielles).

Le mode filtré est volontairement distinct du dossier complet : aucun instantané brut, import, métadonnée de ligne, historique, rapport dérivé, document ou calcul financier n'est fourni. Les relations, JSON, textes longs, champs techniques en lecture seule et formulaires personnalisés sont exclus de la liste de sélection ; les espaces `reporting.*` et `documents.*` sont exclus. Les valeurs imbriquées et chaînes de plus de 512 caractères sont omises (null), même si le champ a été sélectionné. Les champs sélectionnés ne sont pas une garantie de classification correcte de leur contenu. Tous les exercices accessibles du formulaire sont inclus, sans filtre supplémentaire de ligne/exercice dans cette RC. La pagination du registre est de 50 lignes par défaut côté interface, maximum 100 côté API.

Le serveur vérifie la politique à chaque accès, indépendamment du rôle d'écriture. Un éditeur ou contrôleur dont la lecture est filtrée ne peut pas écrire dans ce dossier. Le contrôle utilise la même frontière transactionnelle que le registre pour la consultation filtrée et les changements de politique. Le retrait des droits est effectif pour les nouvelles requêtes ; il ne révoque pas les informations déjà livrées ou copiées ni une requête qui était déjà autorisée en cours d'exécution. L'interface vide sa grille lors de l'actualisation. Un administrateur de confiance peut configurer les droits, donc le système ne protège pas contre un administrateur malveillant. Les outils auxiliaires de conversion travaillent sur des données fournies par le client et ne lisent pas le dossier.

## Compatibilité et défauts de sécurité

En mode local compatible (`DIAVIFIN_REQUIRE_READ_POLICY=0`, défaut), les anciennes affectations sans politique explicite gardent l'accès complet. Le retrait d'affectation supprime sa politique par cascade ; si l'affectation est recréée, les valeurs par défaut s'appliquent. Configurer le mode obligatoire avant toute recette collective : il évite un accès complet implicite après réaffectation. Une politique explicite survit à un changement de rôle. Les modes de lecture et d'écriture sont cumulatifs : la consultation filtrée ne donne aucune autorisation de modification. Il n'existe pas encore d'API CRUD partielle pour les utilisateurs à confidentialité restreinte.

Une politique invalide en base est refusée (503), et la restauration vérifie les politiques présentes. La restauration d'un ancien schéma sans cette table reste admise pour la migration. Ne pas supprimer les tables de sécurité d'une installation existante. Les guides RC5 et précédents restent historiques ; le présent guide prévaut.

## API

- GET `/api/collab/admin/read-policies` : liste des affectations et catalogue de champs éligibles, administrateur seul.
- PUT `/api/collab/admin/workspaces/{wid}/members/{uid}/read-policy` : politique explicite, administrateur + en-tête d'écriture, modes `full`/`filtered`.
- GET `/api/collab/workspaces/{wid}/filtered` : uniquement les formulaires et colonnes autorisés au membre filtré.
- GET `/api/collab/workspaces/{wid}/filtered/records?form_code=...&offset=0&limit=50` : projection scalaire uniquement, sans identifiant de ligne ni version brute.
- GET `/api/collab/workspaces` : mode d'accès pour guider le portail ; la révision globale n'est pas transmise au membre filtré.

La méthode commune `collaboration.access` bloque les voies historiques pour les membres filtrés. Les API de dossiers complets, de registres bruts, d'historiques, de coffre, de révision financière, de calcul, de création de rapport et de sauvegarde sont notamment refusées. La liste des politiques administratives est réservée à l'administrateur. Une empreinte SHA-256 de chaque changement est inscrite dans le journal d'administration ; ce journal n'est pas un historique intégral et infalsifiable des politiques.

## Recette PostgreSQL

Le job `postgres-read-recipe` dans `.github/workflows/recipe.yml` utilise une base vide jetable dédiée `diavifin_test_read_acl`. Lancer `tests/test_read_access_rc6.py` avec `DIAVIFIN_TEST_DATABASE_URL` pointant vers cette base et `DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST=1`. Le test refuse les noms de base hors préfixe `diavifin_test_` et exige une base sans comptes. Les branches de migration/restauration SQLite restent spécifiques à SQLite. Aucun serveur PostgreSQL, client psql, pilote psycopg ou Docker n'était disponible dans l'environnement de développement de cette RC ; la recette PostgreSQL et l'exécution GitHub sont **préparées, non exécutées**. Ne pas exécuter les tests sur une base réelle. La passerelle normalisée RC4 est inchangée.

## Résultats et prochaine priorité

Voir `docs/TEST_RESULTS_RC6.md`. Les 24 scripts rapides et 3 recettes Chromium ciblées ont terminé avec succès (API en mémoire, base SQLite temporaire et données synthétiques). La confidentialité des lectures est mise en oeuvre pour le mode de consultation seule, pas encore pour un poste de travail complet à accès partiel. Les API de saisie par champ et lignes avec filtrage, intégration PostgreSQL réelle, interconnexion normalisée, CGNC, recette métier, audit indépendant, sécurité réseau et capacité cible restent à traiter. Pas d'utilisation réelle avant validation conjointe IT/métier. Aucune donnée confidentielle MPI, aucun compte ni clé réels ne font partie du ZIP.
