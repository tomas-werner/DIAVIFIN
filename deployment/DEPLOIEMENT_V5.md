# DIAVIFIN V5.0 — préparation de déploiement indépendante de l'hébergeur

Statut : **recette privée uniquement / NO-GO production**. Aucun serveur n'est choisi,
provisionné ni publié par ce kit. Le profil existant est étendu au registre
collaboratif PostgreSQL à 19 tables ; les 162 tables normalisées et le candidat
historique à 20 tables ne sont pas substituables. Ce dossier ne valide ni leur
migration métier ni le budget MPI.

## 1. Choisir l'hôte ultérieurement

Hôte Linux (VM/VPS ou infrastructure interne) avec réseau privé, Python 3.11+
(recommandé 3.12), Node.js, nginx, certificats TLS, Tesseract fra/eng, accès
sortant contrôlé à Neon et, si activé, Cloudinary. Deux alternatives :
installation native avec systemd, ou Docker Engine Linux. Les services PaaS
qui imposent un port public nécessiteront une adaptation de réseau validée.
Le serveur final, domaine, certificats, règles de pare-feu, capacité et coûts
restent à déterminer par l'exploitant. Ne pas ouvrir de port public.

## 1 bis. Précontrôle de l'hôte V5.1

Voir [PRECONTROLE_HOTE_PRIVE_V51.md](PRECONTROLE_HOTE_PRIVE_V51.md). Le précontrôle opérateur et la vérification administrative des métadonnées sont séparés ; ils ne lisent pas les secrets et ne démarrent aucun service.

## 2. Préparer les paramètres privés

- Figer le SHA Git et contrôler sa réception consolidée ; conserver un package
  et manifeste exacts. Ne pas copier un ancien rapport de CI sur un nouveau SHA.
- Copier `deployment/neon-host.env.example` dans
  `/etc/diavifin-private/neon.env`, mode 0600, hors dépôt. Ne jamais afficher
  son contenu ni exécuter `docker compose config` avec des secrets dans un log.
- Renseigner une URL directe de base de recette `diavifin_test_*` préinstallée,
  à partir du compte technique non propriétaire ; TLS verify-full et channel
  binding require. Ne pas utiliser la base normalisée ni un rôle administrateur.
- Créer quatre répertoires distincts, canoniques et privés (0700) sous
  `/srv/diavifin-private` : data, scratch, keys, tls. Le scratch doit être
  chiffré. Les répertoires et fichiers sont détenus par le compte de service
  (UID 10001 pour Docker). Fournir les clés existantes archive.key/backup.key
  (32 octets chacune, différentes, 0600) ; jamais les remplacer en cas de
  reprise. Certificats server.pem, server.key, ca.pem pour localhost, 0600.
- Le miroir Cloudinary reste désactivé par défaut. Pour le tester, utiliser un
  namespace distinct diavifin-recipe-* et les secrets hors Git ; le ping
  authentifié ne prouve ni le dépôt ni la restauration.
- Avant lancement, utiliser une source exclusivement synthétique, transférer
  le registre vérifié avec l'outil existant (option --preinstalled-empty si
  toutes les tables cibles sont vides), puis rapprocher toutes les tables.
  Provisionner des comptes de recette, les MFA et politiques de lecture /
  écriture explicites avec les procédures existantes. Une base vide ne doit
  pas démarrer en HTTPS. Les trois rôles de validation budgétaire restent
  une recette métier séparée.

## 3. Préparer, puis lancer uniquement sur l'hôte choisi

### Linux natif

Installer les dépendances système et `python -m pip install -r
backend/requirements-cloud.txt` dans un environnement virtuel. Vérifier les
versions, empreintes et vulnérabilités avant toute production. Adapter les
chemins du modèle `deployment/diavifin-neon-private.service.example`, le
copier dans systemd, faire daemon-reload. Le service vérifie la configuration
et la base avant chaque lancement. N'activer le service de recette qu'après
mise en place de toutes les conditions ci-dessus. Ne pas utiliser un compte root.

### Docker Engine Linux

Réutilise Dockerfile.cloud6 et l'image non-root. L'exemple utilise le réseau
hôte Linux pour garder nginx et FastAPI sur 127.0.0.1 ; vérifier que les ports
sont libres. Il ne publie aucun port et n'est pas compatible avec tous les PaaS.

```sh
export DIAVIFIN_HOST_ENV_FILE=/etc/diavifin-private/neon.env
docker compose -f compose.neon-private.yaml build
docker compose -f compose.neon-private.yaml run --rm recipe python -m backend.private_neon_host --check
# Seulement après succès et autorisation d'ouverture de la recette :
docker compose -f compose.neon-private.yaml up -d
docker compose -f compose.neon-private.yaml ps
```

Le précontrôle est en lecture seule : droits physiques, schéma complet,
transport client TLS vérifié, absence de bootstrap, MFA et couverture des
politiques, clés, runtime et ping Cloudinary optionnel. Le serveur réexécute
les contrôles avant ouverture. Le contrôle --health confirme HTTPS et le
build ; il ne certifie pas la disponibilité permanente de Neon.

## 4. Accès, sauvegarde et retour arrière

Se connecter par tunnel SSH autorisé (transfert local 8443 vers
127.0.0.1:8443 sur l'hôte) et vérifier le certificat de recette. Ne pas
désactiver sa vérification. Vérifier refus des accès directs au backend,
MFA, séparation des sociétés et versions. Ne pas ouvrir 8080/8443 sur Internet.

Utiliser les procédures existantes de sauvegarde chiffrée PostgreSQL
(`backend.cloud_backup`, --recipe-only) avec le scratch chiffré et une
nouvelle archive dans un emplacement privé distinct. Restaurer sur une
base de recette distincte vide, et contrôler le rapprochement. Cette
sauvegarde portable ne couvre pas les rôles/ACL ni les autres schémas.
Conserver leurs sauvegardes natives et les clés séparément ; tester le
coffre Cloudinary et définir RPO/RTO sur la vraie cible.

En cas d'écart : arrêter le service, conserver les preuves, ne pas supprimer
la source, ne pas réutiliser une base non vide et ne pas faire de downgrade
automatique sur un schéma incompatible. Revenir au package antérieur
seulement après vérification de sa compatibilité et restauration isolée.

## 5. Production : opérations non autorisées par ce kit

Après choix de l'hôte, clôturer les portes T1-T11 de
[V5.0_PRODUCTION_HANDOFF.md](../docs/V5.0_PRODUCTION_HANDOFF.md) : historique
privé, migration complète, droits, recette budget MPI, réception générale,
restauration réelle, profil de production dédié et réseau, revue sécurité,
PV et GO explicite. Le profil de recette refuse les bases de production.
Aucune activation, aucun hébergement acheté ou configuré, aucune publication
d'une URL réelle ni aucun transfert MPI officiel.

## Premier essai Web sans Neon

Pour une première prise en main sur une VM privée, suivre [ESSAI_WEB_PRIVE_V51.md](ESSAI_WEB_PRIVE_V51.md) : SQLite synthétique, tunnel SSH et HTTPS, sans transfert cloud ni exposition publique. La recette navigateur via le conteneur est distincte de la validation de ton hébergeur.
