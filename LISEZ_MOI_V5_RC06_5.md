# DIAVIFIN V5.0 RC06.5 — Sauvegarde, restauration et préparation de la bascule

**NO-GO production.** Livraison cumulative de recette. Aucun SQL nouveau de modèle métier. Aucun déploiement, aucune migration réelle, aucun accès Neon ou Cloudinary effectué. Le registre pilote reste la source de vérité. Le build HTTP historique reste 4.0-rc22. Ne pas remplacer la base active, ses clés, les identifiants ou ses données par les fichiers de recette.

## 1. Livrables et ordre de mise en place

1. Décompresser le projet complet dans un **nouveau** dossier, conserver le dossier RC06.4 et sauvegarder séparément les données et clés existantes. Ne pas copier `.env.example` sur `.env` existant. Les archives ne contiennent pas les données réelles ni les clés.
2. Depuis la racine du projet, vérifier `python -m tools.verify_release`, installer les dépendances via `python -m pip install -r backend/requirements-cloud.txt`. Les nouveaux outils sont destinés à Linux (permissions POSIX et verrouillage historique fcntl). Installer les clients PostgreSQL 16 (`psql`, `pg_dump`, `pg_restore`) et utiliser une version compatible avec le serveur. Pour les recettes physiques RC06.4, suivre aussi le guide RC06.4 (Docker et Psycopg). L'installation des dépendances seule ne lance aucune migration.
3. Dans Neon, choisir la base actuelle et exécuter **seulement** `integrations/neutral/v5_rc065_setup/00_DIAGNOSTIC_NEON.sql` puis les contrôles 02 et 03 si pertinents. Ces requêtes de catalogue sont en lecture seule. Ne pas exécuter l'installation cumulative sur une base existante. Fournir les résultats expurgés des informations privées pour une migration différentielle.
4. Pour installer une nouvelle cible de recette, créer un projet Neon **séparé** (données fictives uniquement) et une base vide exactement nommée `diavifin_test_normalized_cloud4`. Exécuter le fichier complet `01_INSTALLATION_CUMULATIVE_RECETTE.sql`, puis les scripts 02 et 03. Le SQL rassemble 33 sources RC06.4; il est inchangé et son exécution physique est encore à valider. Ne pas contourner ses garde-fous. Consulter `integrations/neutral/v5_rc065_setup/GUIDE_NEON_CLOUDINARY.md` pour les détails. Le kit séparé fournit aussi les 33 sources originales. Le registre pilote (19 tables) et la cible normalisée (162 tables déclarées) restent distincts. Ne jamais utiliser la nouvelle cible comme `DIAVIFIN_DATABASE_URL` du pilote.
5. Préparer les variables privées supplémentaires de `CONFIG_BACKUP.example`, sans dupliquer les variables déjà présentes. Pour les nouveaux scripts, le namespace Cloudinary doit se terminer par `-recette` ou `_recette`, dans un compte/environnement de test distinct. Vérifier le plan et ses quotas. La configuration seule ne prouve pas la connexion. Utiliser les commandes de diagnostic et canari du guide RC06.4.

## 2. Répertoires et clés

Créer en tant qu'opérateur de recette des répertoires **existants**, absolus, privés (0700), non imbriqués, sur des volumes protégés. Exemple (adapter les chemins):

```sh
umask 077
mkdir -p /srv/diavifin-recette/{repo,work,remote-journal,recovered,source}
chmod 700 /srv/diavifin-recette/{repo,work,remote-journal,recovered,source}
```

`work` doit être sur un volume chiffré; le dump natif y est temporairement en clair. Le répertoire des clés existantes est séparé de tous ces volumes. Permissions des fichiers 0600, chemins absolus dans les variables `DIAVIFIN_ARCHIVE_KEY_FILE` et `DIAVIFIN_BACKUP_KEY_FILE`. La clé du coffre et celle de sauvegarde sont distinctes. Ne pas les régénérer si elles existent. Conserver les clés hors ligne avec contrôle d'accès et une copie indépendante; ne jamais les envoyer à Cloudinary, Neon SQL Editor, GitHub ou dans le chat. Un nouveau jeu de données fictives requiert ses propres clés, à provisionner selon `backend.archive_key` et `backend.encrypted_backup`.

Les commandes suivantes sont des recettes Linux, pas un programme de bascule automatique. Ne pas exécuter `--apply` avec des données réelles. Les chemins sont des exemples, les IDs proviennent des résultats précédents. Toutes les commandes de transfert et de restauration nécessitent une action explicite.

## 3. Registre pilote SQLite : sauvegarde, contrôle et restauration

Arrêter les écritures selon la procédure IT, prendre une copie autonome du registre, et placer cette copie dans `/srv/diavifin-recette/source/pilot.sqlite3` (0600, sans fichiers WAL/SHM/journal). Ne jamais pointer les outils de gel vers une base en fonctionnement. Créer l'archive chiffrée et son reçu historique avec le moteur déjà présent :

```sh
python -m backend.backup_job create --recipe-only \
  --source /srv/diavifin-recette/source/pilot.sqlite3 \
  --repository /srv/diavifin-recette/repo --scratch /srv/diavifin-recette/work
python -m backend.backup_job status --repository /srv/diavifin-recette/repo --max-age-hours 24
python -m backend.backup_job reverify --recipe-only --run-id RUN_ID \
  --repository /srv/diavifin-recette/repo --scratch /srv/diavifin-recette/work
python -m tools.v5_rc065_freeze --offline-copy --run-id RUN_ID --max-age-hours 24 \
  --source /srv/diavifin-recette/source/pilot.sqlite3 \
  --repository /srv/diavifin-recette/repo --scratch /srv/diavifin-recette/work
```

Remplacer `RUN_ID` par le reçu `run_id`. L'archive est `repo/RUN_ID/snapshot.dfb`. Le contrôle RC06.5 ouvre réellement l'archive, restaure une copie et compare les empreintes typées de 18 tables persistantes. Les sessions sont exclues de la comparaison et révoquées lors de la restauration. Il contrôle l'âge du reçu et l'empreinte de la copie avant/après. Il ne verrouille pas le serveur, ne garantit pas l'absence de modifications entre contrôles, ne constitue pas une preuve signée d'approbation métier et n'autorise aucune bascule. Si une table diffère ou la sauvegarde est ancienne, refaire une sauvegarde après gel. Pour rattacher la preuve de sauvegarde au plan de migration, ajouter `--migration-preflight` à la commande de gel. Après rapprochement des 18 tables, ce contrôle reconstruit en mémoire le plan RC06.2 et l'inventaire RC06.3 des neuf parcours spécifiques, sans bindings explicites. Les empreintes de la source et du plan de base doivent correspondre ; les lignes spécifiques sont un sous-ensemble des lignes conservées hors projection de base, et ne doivent pas être additionnées à ces dernières. Le rapport affiche uniquement des agrégats et des empreintes. La section `coverage` détaille les 115 formulaires et 1 645 champs catalogués (y compris les formulaires sans données). Elle rapproche chaque ligne spécifique par son jeton et son empreinte avec le plan de base, et distingue les candidats, le sous-ensemble bloqué par dépendances et les lignes conservées sans candidat. Les formulaires personnalisés non catalogués sont agrégés sans noms ni valeurs. Les compteurs de candidats ne constituent pas une preuve d'insertion SQL : la couverture reste une classification privée hors ligne. Si la copie diverge ou la sauvegarde est périmée, les plans ne sont pas publiés. Cette option n'écrit aucune ligne dans PostgreSQL, ne transfère aucun droit ni approbation et ne certifie pas la migration intégrale. Conserver la preuve dans le dossier privé.

Pour revenir sur une nouvelle copie locale (jamais la source) :

```sh
python -m backend.encrypted_backup restore \
  --source /srv/diavifin-recette/repo/RUN_ID/snapshot.dfb \
  --destination /srv/diavifin-recette/recovered/pilot-restored.sqlite3
```

Le moteur historique CLI utilise un répertoire temporaire système pour cette dernière commande : configurer `TMPDIR` vers le volume chiffré `work` avant de l'exécuter. Garder la copie restaurée hors ligne. Une base pilote PostgreSQL dispose déjà de `python -m backend.cloud_backup create|restore --recipe-only --archive ... --scratch ...` (URL pilote dédiée et cible vide distincte `DIAVIFIN_RESTORE_DATABASE_URL`). Ce chemin ne sauvegarde pas les tables normalisées; sa recette physique reste ouverte. Sa copie DFB portable exclut les sessions vivantes à la création.

## 4. Cible normalisée Neon : dump natif chiffré

Nouveau `tools.v5_rc065_pg.py`. Configurer `DIAVIFIN_RC065_PG_SOURCE_URL` vers la source synthétique normalisée `diavifin_test_normalized_*` et `DIAVIFIN_RC065_PG_RESTORE_URL` vers une **nouvelle** base isolée `diavifin_test_restore_*`. Utiliser hôte direct, TLS verify-full hors boucle locale, rôle source autorisé à lire toutes les tables, cible réservée exclusivement à la restauration. Le script refuse le pooler, un nom de production, une source pilote et une cible qui n'est pas vide selon le catalogue; la réservation exclusive doit être assurée par l'IT. Préparer les rôles référencés par les politiques RLS dans le cluster de recette avant restauration. Les mots de passe ne sont pas passés en argument au client PostgreSQL; fichier pgpass temporaire privé.

```sh
python -m tools.v5_rc065_pg create --recipe-only \
  --archive /srv/diavifin-recette/repo/normalized.pgdfb --scratch /srv/diavifin-recette/work
python -m tools.v5_rc065_pg verify --recipe-only \
  --archive /srv/diavifin-recette/repo/normalized.pgdfb --scratch /srv/diavifin-recette/work
python -m tools.v5_rc065_pg restore --recipe-only \
  --archive /srv/diavifin-recette/repo/normalized.pgdfb --scratch /srv/diavifin-recette/work
```

Le format `.pgdfb` est une enveloppe AES-256-GCM distincte du DFB pilote. Elle contient le dump `pg_dump --format=custom`, pas un SQL à coller dans Neon. Le dump est lu en transaction de sauvegarde native avec défaut lecture seule. La création vérifie le sommaire pg_restore et l'égalité SHA-256 du dump déchiffré, avant publication exclusive. La restauration utilise `pg_restore --single-transaction --exit-on-error --no-owner --no-acl --no-tablespaces`, sans `--clean` ni `--create`. Elle ne rétablit pas les rôles globaux, propriétaires, privilèges ou tablespaces. La commande peut échouer si la cible n'a pas les rôles nécessaires, si Neon refuse une instruction, ou si les dépendances manquent. Même en cas de réussite, vérifier structure, rôles, permissions, politiques RLS, séquences, comptes, soldes, relations, données et droits métier, via les recettes RC06.4; aucune validation exhaustive automatique n'est fournie. Le résultat `native_restore_completed` ne signifie pas validation métier. Le client PostgreSQL n'était pas disponible ici; commandes testées avec substitut local, et chiffrement/déchiffrement réellement exécuté sur un fichier fictif de 2 Mio. Ne pas utiliser en production tant que cette recette n'est pas passée.

## 5. Cloudinary : sauvegardes chiffrées et reprise

Nouveau `tools.v5_rc065_remote.py`. Il utilise des objets `raw/authenticated` avec lecture signée côté backend, identifiants par SHA-256 et `overwrite=False`. Les archives validées sont découpées en blocs de 8 Mio au maximum, jusqu'à 4096 blocs (32 Gio théoriques; limites de forfait, quota, durée et bande passante à vérifier). Un manifeste HMAC authentifié avec une clé dérivée de la clé de sauvegarde est publié après vérification de tous les blocs. Le manifeste contient uniquement taille, empreintes, type, horodatage et ordre des blocs. Seuls les octets chiffrés et le manifeste technique sont envoyés. Il ne transfère ni clés, ni SQL en clair, ni documents en clair, ni identifiants de société. Une tentative échouée peut laisser des blocs distants; aucune suppression ni écrasement automatique n'est effectué. Relancer une publication reprend par adresse de contenu et vérifie chaque bloc, mais crée un nouveau manifeste horodaté. Il faut conserver le nouvel ID. Un manifeste ou bloc corrompu est refusé.

```sh
python -m tools.v5_rc065_remote publish --recipe-only --apply \
  --archive /srv/diavifin-recette/repo/RUN_ID/snapshot.dfb \
  --scratch /srv/diavifin-recette/work --journal /srv/diavifin-recette/remote-journal
python -m tools.v5_rc065_remote recover --recipe-only --apply --recovery-id RECOVERY_ID \
  --archive /srv/diavifin-recette/recovered/remote-restored.dfb \
  --scratch /srv/diavifin-recette/work --journal /srv/diavifin-recette/remote-journal
```

Même procédure pour `.pgdfb`, avec destination de même extension. `RECOVERY_ID` = champ `recovery_id` renvoyé à la publication, à conserver dans un inventaire privé indépendant (avec namespace et compte de recette, date et empreinte; pas les secrets). Une archive récupérée est réassemblée, déchiffrée et vérifiée localement avant publication exclusive. Pour un DFB pilote, la restauration isolée et la révocation des sessions sont testées; pour PGDFB, la lecture du sommaire est vérifiée mais la restauration physique reste distincte. Les reçus de succès/échec sont enregistrés en JSON privés et ajoutés sans écrasement; aucun URL signé n'est écrit. Ils ne sont pas inviolables face à un administrateur local, ni une solution de journalisation WORM. Ne pas utiliser Cloudinary comme seule copie de sauvegarde. Prévoir un stockage indépendant et une copie hors site approuvée, vérifier la politique de conservation de la plateforme, la région, la conformité, les quotas, et l'accès aux clés avant tout transfert réel.

## 6. Documents : contrôle du miroir historique

Nouveau `tools.v5_rc065_documents.py`. Depuis une copie pilote figée, valide les documents localement avec le moteur AES-GCM et leurs métadonnées, compare le contenu distant chiffré, conserve un reçu privé avec empreintes d'assets et statuts. Par défaut, lecture seule, sans envoi; `--apply` autorise explicitement une relance des objets manquants/non vérifiés, jamais un écrasement. Un échec de réseau, de droit ou d'intégrité reste `pending`, sans conclure automatiquement à une suppression. Le rapport ne modifie pas SQL. Un document peut être récupéré par restauration DFB complète; une réparation individuelle du registre à partir du miroir Cloudinary n'est pas automatisée. Les politiques ACL et les métadonnées nécessaires au déchiffrement restent dans le registre.

```sh
python -m tools.v5_rc065_documents --recipe-only \
  --source /srv/diavifin-recette/source/pilot.sqlite3 \
  --scratch /srv/diavifin-recette/work --journal /srv/diavifin-recette/remote-journal
# Ajouter --apply uniquement pour relancer les objets fictifs non verifies.
```

## 7. Plan de reprise (PRA) et points de décision

| Phase | Action | Condition |
|---|---|---|
| A | Diagnostic Neon 00, inventaire des bases, versions, droits et clés | Aucune écriture sur base actuelle |
| B | Installation nouvelle cible de recette + contrôles 02/03 | Aucun BLOCK/REVIEW non résolu, recette physique RC06.4 |
| C | Sauvegardes DFB + PGDFB, copies hors site, reçus | Vérification locale et distante réelle, conservation des clés |
| D | Exercice de restauration en cible isolée, inventaire et rapprochement | Concordance SQL, documents, droits, écritures, totaux et historique |
| E | Arrêt des écritures, sauvegarde fraîche, comparaison de la copie figée, contrôle des deltas | Toute divergence impose arrêt, nouvelle sauvegarde et nouvelle recette |
| F | Décision de bascule | Autorisation écrite IT/métier, plan de retour arrière, sauvegardes restaurables, aucune anomalie bloquante |
| G | Retour arrière si anomalie | Conserver la source, arrêter la cible, réconcilier les opérations effectuées après bascule avant réouverture; ne pas écraser un registre contenant des données nouvelles |

Paramètres proposés à valider : sauvegarde quotidienne, seuil d'âge 24 h, rétention quotidienne 30 jours et exercice mensuel. Ce sont des objectifs, non des mesures RPO/RTO. Les timers historiques sont des exemples; aucun planning automatique, alerte envoyée, rétention ou effacement activé. Les nouveaux outils retournent un code non nul en cas de blocage pour permettre une supervision future; la RC07 intégrera l'orchestration, la planification, les alertes et la recette hébergée. Le journal privé et le diagnostic HTML sont des supports d'exploitation, pas un tableau de bord connecté au backend.

## 8. Sources techniques et limites

- Cloudinary, [Upload API](https://cloudinary.com/documentation/image_upload_api_reference) et [contrôle d'accès](https://cloudinary.com/documentation/control_access_to_media) : type authenticated, IDs raw avec extension, overwrite false, URL signée. Aucun SDK installé ni accès au compte pendant cette recette; l'adaptateur doit être éprouvé sur un objet fictif.
- Neon, sauvegardes natives et fenêtre de restauration du forfait à contrôler sur le compte. Les scripts PostgreSQL et les 33 sources SQL ne sont pas certifiés physiquement ici; aucune connexion et aucun dump réel. Les rôles, ACL, RLS et rapprochements restent à valider séparément.
- Les preuves locales sont dans `docs/v5_rc06_5/RECETTE_LOCALE.json`; le diagnostic HTML est statique et fictif. Le projet garde tous les fichiers historiques, à l'exception de modifications techniques déclarées (README, manifeste et packager). Aucun élément historique supprimé.
