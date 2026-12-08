# DIAVIFIN V4.0 RC13 — Hébergement privé de recette

**NO-GO production.** Deux profils restent strictement séparés :
- le profil local RC9–RC12 (`.env`, `backend.cloud_start`) accepte SQLite ou une base Neon de recette `diavifin_test_*` et un miroir Cloudinary chiffré facultatif ;
- le nouveau profil Linux privé utilise une **base SQLite synthétique existante**, HTTPS sur loopback et un tunnel SSH. Il refuse les DSN PostgreSQL, les projections SQL et les identifiants Cloudinary. Ne pas utiliser de données réelles dans cette recette. Aucun hébergement distant n'a été exécuté ici.

## Architecture

Navigateur -> HTTPS localhost:8443 -> tunnel SSH authentifié -> loopback du serveur :8443 (Nginx) -> loopback :8080 (FastAPI) -> pilote SQLite. Les lanceurs natif et Docker partagent le même superviseur : création d'un jeton interne de 256 bits à chaque démarrage, injection par Nginx (écrasement de l'en-tête fourni par un client), refus par FastAPI si absent ou différent, contrôle TLS vérifié avec la CA et la version exacte, arrêt des deux processus. Ce jeton n'est pas une authentification utilisateur ; MFA et politiques de lecture/écriture restent obligatoires. Les anciens démarrages TLS manuels sont conservés pour compatibilité de recette, mais **utiliser exclusivement le nouveau lanceur** ou le conteneur Cloud6 pour bénéficier du jeton. L'OS et le compte de service doivent être de confiance. La clé privée TLS et le jeton interne ne sont jamais destinés au navigateur ni à Git.

## Installation sur un Linux de recette (à effectuer et valider par IT)

1. Installer Python 3.11+ (préférer la version testée par CI 3.12), Node, Nginx, OpenSSL, Tesseract avec français et anglais. Installer les dépendances Python de `backend/requirements-cloud.txt` dans `.venv`. Vérifier `python -m tools.verify_release` avant installation. Copier le code et son environnement Python sous `/opt/diavifin-recipe`, en lecture seule pour le compte de service. Ne pas exécuter en root.
2. Créer un compte de service dédié sans accès interactif `diavifin-recipe` et un compte SSH distinct `diavifin-tunnel`. Créer, sur volumes chiffrés, les répertoires `/srv/diavifin-private/{data,keys,tls,backups,scratch}`, détenus par le service, mode 0700. Ne pas mettre les clés dans le dépôt de sauvegarde. Séparer également les supports et conserver une copie protégée des clés et des sauvegardes hors site. La séparation des chemins n'est pas une preuve de séparation physique des supports.
3. Préparer hors ligne un pilote **fictif** existant `data/recipe.sqlite3` (19 tables exactes, intégrité, utilisateurs actifs avec MFA, politiques explicites et approbateurs indépendants). Garder ses clés originales `keys/archive.key` et `keys/backup.key` (32 octets chacune, différentes). Fichiers 0600, appartenant au service, pas de liens symboliques ni liens physiques. Ne pas générer une nouvelle clé pour des documents déjà chiffrés. Le lanceur ne crée ni ne répare de base. Pour une nouvelle base synthétique, préparer d'abord les comptes et les politiques avec le profil local isolé, sans utiliser un ancien `.env` réel.
4. Provisionner un certificat HTTPS dont le SAN est `DNS:localhost`, sa clé et la CA de confiance (`tls/server.pem`, `tls/server.key`, `tls/ca.pem`), en mode 0600. Valider leur durée de validité, la correspondance des clés et la chaîne TLS. Installer uniquement la CA de confiance sur les postes autorisés après vérification indépendante de son empreinte. Ne pas désactiver la vérification TLS. Copier `deployment/private-host.env.example` vers `/etc/diavifin-private/host.env` (root:root, 0600) ; aucune donnée d'identification cloud dans ce profil. Les ports 8080 et 8443 sont les valeurs par défaut ; si modifiés, adapter l'origine exacte `https://localhost:PORT`, le tunnel et PermitOpen en conséquence.
5. Copier `deployment/diavifin-private.service.example` sous `/etc/systemd/system/diavifin-private.service` et les deux fichiers `diavifin-private-backup.*.example` sous les noms de services correspondants sans `.example`. Faire valider les fichiers (`systemd-analyze verify` sur l'hôte préparé), le sandboxing systemd, les permissions et le pare-feu. Ne jamais ouvrir 8080/8443 sur Internet. La configuration limite le processus à loopback et limite sa mémoire ; ce n'est pas un dimensionnement de production. Le répertoire scratch doit être chiffré, privé et accessible au service. `TMPDIR` y dirige les fichiers temporaires du serveur.
6. Après validation, `sudo systemctl daemon-reload`, puis `sudo systemctl start diavifin-private.service`. Consulter `sudo systemctl status diavifin-private.service`. La vérification TLS du lanceur teste la version et le profil, pas la disponibilité permanente de tous les modules SQL. L'option `python -m backend.private_host --check` réalise la recette de la base existante sous l'identité du service et avec ses variables OS ; `--health` contrôle HTTPS avec la CA locale. Ne pas transmettre les chemins ou clés via une commande distante non sécurisée.
7. Faire configurer et vérifier par IT `deployment/sshd-private.conf.example` avec une clé publique par collaborateur autorisé, restrictions de source et vérification de la clé hôte SSH. `sshd -t` avant rechargement, conserver une session d'administration séparée. Le compte tunnel ne doit pas être le compte de service. Une fois le serveur privé accessible via SSH/VPN :

```sh
ssh -N -o ExitOnForwardFailure=yes -L 127.0.0.1:8443:127.0.0.1:8443 diavifin-tunnel@VOTRE_HOTE_DE_RECETTE
```

Ouvrir `https://localhost:8443/collaboration` uniquement avec un certificat validé. Pour un contrôle sans navigateur : `curl --fail --cacert ca.pem https://localhost:8443/api/health`. MFA et habilitations sont vérifiées par l'application indépendamment du tunnel.

## Sauvegarde et supervision

Après préparation des volumes et de l'environnement, lancer une première sauvegarde avec `sudo systemctl start diavifin-private-backup.service`, vérifier son statut et le reçu de restauration, puis `sudo systemctl enable --now diavifin-private-backup.timer` (02:00 heure du serveur). Le job réutilise `backend.backup_job` : copie SQLite en ligne, chiffrement AES-GCM, restauration isolée, vérification, publication atomique. Aucun écrasement ou effacement automatique des sauvegardes. Contrôler les erreurs, le stockage disponible et la fraîcheur (`python -m backend.backup_job status --repository /srv/diavifin-private/backups --max-age-hours 24`, sous le compte de service). Cette vérification porte sur le reçu et l'empreinte du dernier backup, pas un RPO/RTO certifié. `reverify` permet une nouvelle restauration isolée. Programmer la rétention et une copie hors site avec IT ; la RC13 ne configure pas ce transfert.

## Neon et Cloudinary (diagnostic indépendant)

Ton `.env` RC12 reste compatible. Dans le profil local, et uniquement sur une base de recette dédiée, lancer :

```sh
python -m backend.cloud6_preflight
python -m backend.cloud6_preflight --cloudinary
```

Le premier diagnostic vérifie le serveur PostgreSQL (version >=16, UTF8, base attendue, transaction read-only, rôle non élevé, absence de schémas métiers supplémentaires, schéma exact et couverture MFA/politiques). Une adresse pooler est refusée avant connexion ; utiliser une URL directe vérifiée TLS. Le second ajoute un ping authentifié du miroir Cloudinary si activé et configuré. Le ping n'est **pas** une preuve d'upload/téléchargement ni un test de restauration. Les rapports n'incluent ni URL ni clé. N'autorise aucune mise en production, aucun DDL ni transfert de données. Le profil de lancement PostgreSQL reste celui de recette locale.

## Vérification

Le nouveau scénario `tests/test_private_host_v4rc13.py` lance réellement Nginx et FastAPI avec certificat temporaire et deux ports locaux libres, rejette les configurations non conformes, les clés ouvertes/symboliques, les en-têtes falsifiés, teste MFA et isolation, l'arrêt puis la sauvegarde/restauration chiffrée. Les vérifications Cloudinary utilisent un double de test ; aucune connexion externe. Les exemples systemd et SSH ne sont pas installés ici. La recette PostgreSQL, le vrai hôte, Docker, SSH distant, la rotation des clés, la restauration hors site et l'audit indépendant de sécurité restent à effectuer. Le modèle SQL normalisé demeure une cible de migration ; aucune DDL nouvelle.
