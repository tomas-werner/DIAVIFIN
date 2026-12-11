# V5 — Pilotage budgétaire multisociété

## Contrat API

- GET /api/collab/group-budget/workspaces : seuls les dossiers accessibles en lecture complète.
- POST /api/collab/group-budget/report : sélections explicites de 2 à 6 sociétés, révision, scénarios budget/forecast, arrêté, statut du budget, identifiant juridique déclaré, périmètre et conventions confirmés.
- POST /api/collab/group-budget/export : même sélection, expected_digest, format xlsx ou csv (ZIP).

Les dossiers sont verrouillés en ordre stable et les révisions vérifiées. Les mois sont alignés par dates, pas par identifiants locaux. Même exercice, calendrier, arrêté, statut du budget, MAD, CGNC ; aucun prorata ni conversion. Doublons juridiques déclarés ou identifiants fiscaux disponibles contrôlés. Les montants restent partiels. Chaque indicateur présente le nombre de sociétés contribuant et le nombre de lignes ; les écarts et pourcentages reprennent uniquement les paires au grain société/compte/projet/centre/mois. Aucun zéro implicite. Ne pas additionner détail et agrégats, ni cumuler les ratios.

BudgetDetail garde les identifiants locaux et la traçabilité du réalisé ; Members identifie les scénarios, révisions et empreintes ; Periods aligne les dates ; MemberMonthly, GroupMonthly et GroupTotals sont des synthèses ; ActualExclusions documente le réalisé exclu. Les exports utilisent le moteur typé existant et le manifeste Power BI. Aucun retraitement des titres, élimination intragroupe, minoritaires ou consolidation réglementaire. Pas de nouvelle validation métier, ni migration. Interface graphique disponible à /group-budget. Test API synthétique ajouté ; CI et Power BI Desktop non validés.


## Poste de travail

Depuis le cockpit, la préconsolidation ou le tableau de bord budgétaire, ouvrir Budget multisociété. Sélection explicite de dossiers en accès complet, statut commun, scénarios, arrêté et identité distincte ; les modifications de périmètre invalident les confirmations et le rapport. Comparatif charges/produits, horizon complet ou cumul à l'arrêté, synthèse mensuelle groupe et sociétés, sources, exclusions et détail paginé (100 lignes). Les filtres locaux ne modifient pas le périmètre exporté. Les requêtes d'export sont revérifiées avec l'empreinte du rapport. Test navigateur synthétique ajouté à la recette. Éliminations intragroupe budgétaires à traiter séparément, aucune déduction automatique. CI à confirmer.


## Ajustements intragroupe

API /intercompany/report et /intercompany/export, liées à l'empreinte du rapport brut. Un premier appel sans rapprochement fournit les clés des lignes. Paires explicites de sociétés distinctes, même mois, bases budget/actual/forecast, références justificatives déclarées. Racines opérationnelles 711/712 et 611–614, financières 738/631. Montants égaux uniquement, contrôle de capacité et de réutilisation des justificatifs. Écarts non éliminés. Conservation du résultat net et des inconnues. Brut/net séparés, rolling recalculé. Aucun mouvement comptable, aucune migration, aucune certification. Interface et recette CI à confirmer.


### Interface des ajustements intragroupe

Dans /group-budget, calculer d'abord le rapport brut, puis charger les lignes sources. Choisir la base, la nature, le mois, les deux sociétés et les lignes précises ; saisir deux montants positifs et deux références justificatives. Les propositions restent en mémoire de la page, sans persistance serveur. L'ajout ou le retrait impose de confirmer de nouveau les justificatifs et invalide le résultat ajusté. Les montants bruts, éliminations et nets restent distincts ; les différences ne sont pas éliminées. Les exports utilisent l'empreinte du rapport ajusté et les paramètres exacts. Un changement du périmètre efface les propositions. Sélection limitée à 200 lignes compatibles par filtre, 200 paires maximum. Test navigateur synthétique étendu ; CI à confirmer. Aucune certification ni écriture, aucun changement Neon.


## Historique intragroupe — étape isolée (non activée)

Le registre multisociété ne doit pas être ajouté à l'état JSON d'un seul dossier, car ses lecteurs pourraient obtenir des données des autres sociétés. Le module backend/group_budget_history.py prépare une table distincte pilot_group_budget_snapshots, clé (scope_key, version_no), reçus chaînés, auteur, date et données figées. Les sociétés, scénarios, arrêtés et statut constituent le périmètre stable ; les révisions sources sont conservées dans chaque version. Les lectures vérifient les accès complets actuels à toutes les sociétés ; l'écriture exige un rôle éditeur/relecteur et le droit de création famille 17 sur chacune, puis une session active. Le moteur de calcul accepte désormais une connexion transactionnelle fournie par le service appelant. Comparaison exacte Decimal et null préservés. Limites initiales 50 versions par périmètre, 2 Mio par snapshot. Tests isolés de chaînage, intégrité, droits et écarts ajoutés à la recette. Le registre n'est pas enregistré dans les métadonnées runtime et aucune route n'est ouverte à ce stade. Avant activation : migrer le contrat 19 vers 20 tables, DDL, grants INSERT/SELECT seuls, transfert, sauvegarde/restauration et vérification des historiques, tests PostgreSQL isolés, intégration API et UI. Aucune migration réelle exécutée.


### Contrat SQL candidat et sauvegarde

Le module group_budget_schema produit une copie isolée des métadonnées 19 tables avec la vingtième table d'historique. Les fonctions de transfert, sauvegarde et restauration acceptent explicitement ces métadonnées candidates ; les appels existants conservent le contrat opérationnel 19 tables. Le script de droits SQL candidat est limité aux bases jetables et retire UPDATE/DELETE sur le registre historique. Le journal d'audit contient seulement la clé de périmètre, la version et l'empreinte, sans données financières. La restauration vérifie les chaînes et la correspondance exhaustive avec les marqueurs, y compris si une dernière version ou la table entière manque. L'activation opérationnelle et la recette complète de migration restent distinctes. Aucun SQL exécuté sur Neon.


### Recette isolée de migration et restauration

`group_budget_schema.migrate_candidate(conn)` ajoute uniquement la table candidate après contrôle exact des 19 tables et conserve leurs empreintes. PostgreSQL est limité à une base de recette locale explicitement autorisée, version 16 ; SQLite exige une transaction explicite et les clés étrangères. `python tests/test_group_budget_schema_v5.py` prépare deux versions auditées, sauvegarde les 20 tables sans sessions, chiffre et restaure le snapshot, compare toutes les empreintes, refuse l'écrasement et détecte une suppression de tête, une modification de payload, une table absente ou un journal incomplet. `--postgres` ajoute une vérification des droits effectifs d'un rôle de recette INSERT/SELECT, sans UPDATE/DELETE/TRUNCATE. Le script de grants candidat protège également le journal d'audit. Ces contrôles ne sont pas une preuve contre un administrateur SQL capable de réécrire simultanément les données et le journal. Aucune activation runtime ni migration Neon ; exécution CI à vérifier.


### Routes historiques en recette isolée

Le module group_budget_history_api expose une fabrique de routeur testée après migration à 20 tables, jamais montée dans backend.server. Routes POST /api/collab/group-budget/intercompany/save, /history, /load, /compare. Les écritures recalculent le papier de travail dans la transaction, vérifient les révisions, la chaîne, l'empreinte et les habilitations de création famille 17 sur toutes les sociétés. Les lectures vérifient les droits complets actuels, la session, la société liée à chaque dossier et le journal indépendant ; une version manquante bloque l'accès. Les sauvegardes ne modifient pas les révisions des dossiers sources. Les comparaisons restent historiques, les inconnues ne deviennent pas zéro. La recette synthétique inclut les refus d'accès partiel, de versions périmées, de droits insuffisants et de suppression d'historique. Le nouveau profil PostgreSQL group-budget-history exécute explicitement le test de migration et de restauration du schéma candidat, avec relecture physique des deux versions et marqueurs. Le profil passe le total Cloud8 de 53 à 54. Les tests de ces changements doivent encore réussir ; aucune migration Neon, aucune route activée dans le serveur opérationnel.


### Interface historique en attente d'activation

Le poste /group-budget propose une vérification explicite de la disponibilité de /intercompany/history après calcul brut. Sur le serveur opérationnel à 19 tables, la route est absente : le panneau historique reste fermé et la sauvegarde désactivée. En recette, l'API history renvoie can_save après contrôle des droits sur chaque société ; le serveur revalide les droits lors du save. Le périmètre historique utilise les identifiants de société renvoyés par le rapport et les scénarios/arrêtés sélectionnés, non les révisions courantes. Les reçus chaînés sont vérifiés avant affichage, le numéro attendu et l'empreinte du calcul avant sauvegarde, puis l'historique est rechargé. Consultation des sources, justificatifs et comparatif brut/net mensuel, comparaison des versions et écarts sans imputation des inconnues. L'historique ne remplace jamais le calcul courant. Un changement de périmètre efface l'historique chargé ; une erreur de sauvegarde exige une nouvelle lecture avant réessai. Tests navigateur synthétiques et API étendus, aucune activation du routeur dans backend.server, aucune migration Neon.


### Recette CI sans Docker Hub

Les logs GitHub du 11/12/2026 montrent des échecs au téléchargement de postgres:16 (HTTP 500/504 de Docker Hub). Le runner Cloud8 accepte désormais --runner native, avec PostgreSQL 16 installé par APT sur Ubuntu 24.04. Un cluster non-root indépendant est initialisé dans un répertoire privé, authentification SCRAM, écoute 127.0.0.1, mot de passe éphémère, base de recette par profil. Aucun cluster système, aucune URL Neon et aucune donnée réelle. Les 54 profils, contrôles d'identité, relectures physiques et gates sont conservés. Le rapport distingue les étapes natives des étapes Docker, et refuse toute preuve incomplète ou nettoyage non confirmé. Docker reste disponible pour la recette locale. Tests simulés de cycle de vie, de refus de nettoyage et de contrat de preuve ajoutés ; résultat CI réel à vérifier. Aucune autorisation de production.


### Recette physique de l’API historique

Le profil isole `group-budget-api` complete `group-budget-history` (55 profils Cloud8). Le test HTTP existant peut etre execute contre une base PostgreSQL 16 loopback neuve, exclusivement `diavifin_test_rc301_group_budget_api` et avec opt-in explicite. Il cree deux societes fictives, teste les calculs et exports, migre le contrat 19 vers 20 tables, monte les routes uniquement dans le processus de recette et verifie les refus d'acces partiel, droits insuffisants, apercu perime et version obsolete. La suppression synthetique de la tete doit bloquer les lectures ; la restauration de la ligne exacte permet ensuite de verifier le journal et les deux versions par relecture physique. La recette de sauvegarde et des grants reste distincte. Aucune activation runtime, aucune connexion Neon/MPI, aucun GO production. Resultats CI a confirmer.


### Reouverture controlee du registre candidat

`verify_existing_candidate(conn)` verifie les 20 tables, toutes les versions et la correspondance exhaustive avec les marqueurs d'audit dans un instantane de lecture explicite. PostgreSQL reste limite au cluster 16 local jetable (READ ONLY, REPEATABLE READ ou SERIALIZABLE) ; SQLite exige transaction explicite, cles etrangeres et query_only. Aucun DDL/DML, aucune recreation de table ni activation du routeur. Le bootstrap SQLite historique refuse desormais le registre candidat ou les marqueurs historiques residuels plutot que de continuer avec les 19 tables. La recette existante groupe-historique inclut la fermeture/reconnexion du pool, la relecture d'une copie restauree, le refus d'une tete manquante et la restauration du jeu synthetique pour la preuve physique. Ce precontrole ne remplace pas un redemarrage complet du serveur candidat ni la validation Neon. Aucun changement de donnees reelles, aucun GO production ; resultats CI a confirmer.


### Garde de démarrage en présence de marqueurs orphelins

Le bootstrap historique refuse désormais sur PostgreSQL comme sur SQLite un registre de 19 tables qui conserve des marqueurs `group_budget_snapshot_created` sans la table candidate correspondante. Le journal est lu dans le schéma physique attendu (`public` ou `main`), sans réparation ni suppression automatique. La recette isolée supprime volontairement la table candidate fictive, exige le refus du démarrage historique et de la réouverture, puis restaure les deux versions exactes et contrôle leur empreinte. Ce garde ne permet pas de détecter une suppression simultanée de la table et de toutes ses preuves. Aucun changement de modèle, d'activation runtime, de Neon ou des données MPI ; résultats CI à confirmer.


### Réouverture de la recette API et diagnostic de connexion

Le diagnostic PostgreSQL en lecture seule utilise un instantané REPEATABLE READ et refuse explicitement le contrat historique si la table candidate ou ses marqueurs persistent. `verify_candidate_engine` factorise le contrôle en transaction de lecture, sans bootstrap, migration ni publication du moteur ; SQLite restaure son réglage query_only initial. La recette API prépare un nouveau moteur sur la même base jetable, vérifie les deux versions, puis monte le routeur historique sur une nouvelle instance FastAPI isolée. Les lectures, le comparatif, les refus d'écriture du lecteur et d'accès anonyme sont contrôlés après reconnexion. Il s'agit d'une recette de réouverture API en processus de test, non d'un démarrage de l'application complète ou d'une activation de production. Aucun changement Neon, Cloudinary ou MPI ; CI à confirmer.


### Redémarrage de l'application complète en recette isolée

La suite API budgétaire lance désormais deux interpréteurs Python enfants sur sa base jetable existante (SQLite temporaire ou PostgreSQL 16 loopback dédié). Le processus enfant ne charge pas le .env, exige un opt-in de recette et refuse les autres cibles ; il vérifie le contrat 20 tables et tous les reçus avant d'associer le moteur et de monter le routeur historique. Avec le serveur FastAPI complet et son lifespan, une nouvelle session de lecteur vérifie l'authentification, les en-têtes de sécurité, les deux versions, le comparatif, le refus d'écriture et la déconnexion. Un second démarrage, après suppression volontaire de la dernière version de la fixture, doit refuser le candidat avant tout montage ou publication du moteur. La suite parent restaure ensuite la version fictive. Les tests utilisent TestClient, sans port réseau, et sont inclus dans le profil API PostgreSQL existant. Ce chemin reste strictement une recette ; ni le bootstrap opérationnel, ni le serveur public, ni Neon, Cloudinary ou MPI ne sont modifiés. Résultats CI à confirmer.
