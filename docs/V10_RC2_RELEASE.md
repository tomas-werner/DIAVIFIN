# DIAVIFIN V1.0 RC2 — Coffre documentaire et durcissement du pilote

**Version de recette locale uniquement. Pas de feu vert pour la production.** La RC2 conserve les 18 modules, 20 familles, 115 formulaires, 1 645 champs, 54 formules financières et les moteurs précédents. Elle ajoute un coffre documentaire serveur et deux tables du pilote (12 tables pilotes au total), ainsi qu'un renforcement ciblé de l'authentification. Aucun fichier réel, compte réel, base de données, clé ou mot de passe de production livré.

## Démarrer

- Mode autonome : ouvrir `DIAVIFIN.html` dans Chrome/Edge. Il ne contient pas le coffre serveur et ne bénéficie pas du chiffrement documentaire.
- Mode serveur local : utiliser `INIT_ADMIN_WINDOWS.bat` pour une base neuve uniquement, puis `START_WINDOWS.bat`. Fermer le serveur après installation des dépendances et lancer `INIT_ARCHIVE_KEY_WINDOWS.bat` une seule fois pour une nouvelle clé ; redémarrer le serveur. Sur un autre OS : `python -m pip install -r backend/requirements.txt`, `python -m backend.archive_key`, puis `python -m backend.server` depuis la racine du projet. Ne pas initialiser une nouvelle clé pour une base contenant déjà des documents chiffrés.
- Ouvrir `http://127.0.0.1:8080/collaboration`, se connecter, choisir un dossier affecté et cliquer **Coffre documentaire**. Le lien figure aussi dans le bandeau du dossier partagé. Le navigateur doit fonctionner sur la machine du serveur. Aucun service Internet n'est publié.
- Mise à jour RC1 : arrêter le serveur, faire une sauvegarde et restaurer dans une nouvelle base de recette selon `docs/PRODUCTION_GATE.md`. Pointer `DIAVIFIN_DATABASE_URL` vers la copie, démarrer RC2 : SQLAlchemy crée les deux nouvelles tables manquantes. La RC2 n'écrit pas dans le socle financier normalisé. Ne pas remplacer la base active sans recette et ne pas synchroniser SQLite sur un partage réseau.

## Coffre documentaire

| Fonction | Comportement |
|---|---|
| Formats | PDF, PNG, JPEG, TIFF, concordance extension/signature ; aucune interprétation ni validation complète du format |
| Dépôt | 20 Mio par fichier, 500 fichiers/250 Mio de contenu original par dossier, retirés compris |
| Classement | Catégorie, référence, exercice facultatif, ID de ligne déjà sauvegardée facultatif ; vérification serveur du dossier et de l'exercice au dépôt |
| Accès équipe | Consultation/téléchargement par tout membre affecté ; dépôt par editor/reviewer |
| Accès contrôleurs | Métadonnées et téléchargement visibles seulement par les reviewers affectés ; dépôt réservé à ces derniers |
| Original | Contenu chiffré AES-256-GCM, nonce aléatoire 96 bits par dépôt ; métadonnées immuables liées à l'authentification du contenu, SHA-256 vérifié au téléchargement |
| Doublons | Empreinte unique à l'intérieur du dossier et du niveau de confidentialité ; permet d'éviter une réponse de collision révélant un document réservé aux contrôleurs |
| Retrait | Contrôleur, motif obligatoire ; fichier conservé, téléchargement indisponible y compris pour le contrôleur, métadonnées/historique consultables par contrôleur |
| Journal | Dépôt, téléchargement réussi, retrait, auteur authentifié, date et motif du retrait ; consultation par contrôleurs |
| Restauration | Vérification de tous les blobs et événements de dépôt/retrait, y compris les documents retirés, sur copie ; refus de clé incorrecte, blob altéré ou état de retrait incohérent |

Le dépôt et l'historique sont enregistrés dans la même transaction SQL. Le téléchargement est forcé comme pièce jointe et n'est pas affiché en ligne. L'API reçoit le fichier brut par flux borné et les métadonnées JSON encodées dans l'en-tête `X-DIAVIFIN-Metadata` ; le coffre n'écrit pas intentionnellement les octets en clair dans un fichier temporaire multipart. Le contenu peut néanmoins se trouver en mémoire, dans un dump ou sur un poste utilisateur après téléchargement. L'OCR V0.7 reste indépendant : aucun traitement automatique ni transfert vers Sage depuis le coffre. Le contrôle de signature n'est pas un antivirus et les fixtures de test sont volontairement des octets fictifs avec signature PDF, pas des factures réelles. Un document archivé ne certifie pas son authenticité juridique.

Les liens aux lignes financières servent à la provenance : le contrôle est effectué au dépôt, l'identifiant est conservé si la ligne change ultérieurement ou est archivée. Le retrait n'est pas une suppression réglementaire. Pas de reclassement, déverrouillage d'un retrait, purge, conservation légale configurable, antivirus ni rotation automatique de clé dans cette version. Les journaux du pilote ne sont pas inviolables vis-à-vis d'un administrateur de base de données. Le compte administrateur doit être affecté comme tout autre utilisateur au dossier concerné.

## Clé documentaire et sauvegardes

`DIAVIFIN_ARCHIVE_KEY_FILE` permet de définir un chemin de clé distinct, sinon `data/archive.key`. La commande `python -m backend.archive_key` crée 32 octets aléatoires, sans écrasement. Sur Unix, fichier 0600 exigé ; sur Windows, configurer les ACL NTFS du compte de service et la protection du dossier. Conserver une copie sécurisée de la clé, séparément des sauvegardes DB, avec accès limité et test de restauration. Ne jamais mettre une clé dans Git, le ZIP, les messages ou les logs. En cas de perte de clé, les documents ne sont plus récupérables par DIAVIFIN. Ne pas changer le fichier de clé existant : l'API refuse une clé qui ne correspond pas à celle des documents stockés. Une rotation contrôlée reste à développer.

La base contient les blobs chiffrés ; les noms, références, empreintes, états financiers, métadonnées et historiques ne sont **pas** chiffrés par l'application. Un stockage chiffré du volume et des sauvegardes reste requis. Les sauvegardes comprennent les documents mais pas le fichier de clé. Utiliser `backend.backup` et `backend.restore_copy` sur SQLite ; la restauration exige la bonne clé si des documents sont présents. Les copies utilisateur JSON ne contiennent pas le coffre. Pour PostgreSQL, prévoir `pg_dump`, `pg_restore`, tests de restauration et contrôle des documents avec la même clé ; non exécuté dans la RC2.

## Authentification et réseau

- Réservation atomique des tentatives de connexion par identifiant (8 sur 15 minutes). SQLite et dialecte PostgreSQL prévus. La limitation locale est testée en concurrence ; les mesures réseau, globales et par adresse restent à ajouter.
- Revalidation du mot de passe et du statut du compte dans la transaction de création de session pour éviter la création d'une session après rotation ou désactivation concurrente.
- En-têtes de protection contre l'encadrement, fuite du référent et accès caméra/micro/géolocalisation ; CSP partielle, pas de protection complète contre les injections. Le serveur reste uniquement sur loopback, pas de TLS/MFA ni SSO. Les API auxiliaires OCR/Office sont toujours locales et non authentifiées ; ne pas exposer ce serveur à l'équipe à distance.

## PostgreSQL et déploiement

`database/migrations/011_pilot_vault.sql` est le DDL PostgreSQL compilé des tables du coffre (pilote seulement, pas les tables financières). Une recette normalisée séparée est fournie (`database/recipe_normalized.sh`) pour exécuter le socle SQL, ses tests et les migrations métiers proposées 0002/009/010 dans une **base jetable vide nommée diavifin_test_***. `compose.recipe.yaml` permet de lancer un PostgreSQL de recette lié au loopback. Le workflow GitHub Actions comporte des jobs indépendants pour SQLite, PostgreSQL pilote et PostgreSQL normalisé. Aucun Docker, `psql` ou serveur PostgreSQL disponible lors de la livraison ; compose, SQL normalisé, migrations et jobs CI ne sont pas exécutés. Ils ne constituent pas une migration validée ni une connexion des 126 tables métiers.

## Tests et conditions de production

`python run_recipe.py --timeout 20` : 15/15 scripts terminés avec succès, voir `docs/TEST_RESULTS_RC2.md`. La recette `tests/smoke_vault.py` est concluante par transport en mémoire vers FastAPI (navigation HTTP réelle bloquée par l'environnement Chromium). La reprise additive des tables à partir d'une copie de schéma RC1 a été testée sur des données fictives. La suite intégrale navigateur n'est pas relancée dans cette livraison. Les captures des versions antérieures sont conservées à titre historique.

Voir la [grille de réception](PRODUCTION_GATE.md). Restent à faire : exécution PostgreSQL réelle, migration du pilote vers tables financières normalisées, calculs et approbation FI/FP&A côté serveur, MFA/TLS et audit de sécurité, protection globale du stockage, intégration antivirus et politique de conservation, vérification CGNC et fiscale, consolidation complète, React/TypeScript, intégration Avialux, Power BI direct, tests de charge et recette sur site. L'absence de données MPI dans ce pack est volontaire.
