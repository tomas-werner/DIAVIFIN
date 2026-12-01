# DIAVIFIN V3.0 RC32.5A-cloud6 — préparation de l'hébergement

**Recette synthétique uniquement. Production non autorisée.** Le registre pilote reste la source de référence. Ce lot ne débloque pas le profil distant PostgreSQL et ne modifie pas les migrations comptables cloud4.

## 1. Deux parcours indépendants

| Parcours | Objet | Données | Accès |
| --- | --- | --- | --- |
| `backend.cloud_start --check` / `backend.cloud6_preflight` | Diagnostic de la base Neon de recette et de Cloudinary | Fictives uniquement | CLI locale, aucun serveur publié |
| `compose.cloud6.yaml` | Construction et recette privée FastAPI + Nginx HTTPS | SQLite synthétique existante et contrôlée | Hôte local `https://localhost:8443` seulement |

Ce choix maintient la restriction existante de `backend.commissioning` (SQLite uniquement en TLS). Le port FastAPI 8080 reste en loopback dans le conteneur et n'est pas publié. Le port TLS est publié exclusivement sur `127.0.0.1:8443` par Compose. Le conteneur n'est pas une plateforme SaaS et ne doit pas être exposé sur Internet. Utiliser une version Docker maintenue, un réseau de recette dédié sans autres clients, et vérifier le filtrage de l'hôte. Ne pas ouvrir le pare-feu, ni remplacer `127.0.0.1` par `0.0.0.0` dans le mapping hôte.

## 2. Diagnostic Neon sans modification des tables

Conserver le `.env` de cloud5; aucun identifiant ni base supplémentaire. Installer les dépendances cloud si nécessaire. Dans le dossier racine :

```bash
python -m backend.cloud_start --check
python -m backend.cloud6_preflight
```

Sous Windows, remplacer `python` par `.venv\Scripts\python.exe` si l'environnement virtuel n'est pas activé.

Le nouveau diagnostic vérifie l'URL de recette, la préférence pour un endpoint direct (sans `-pooler`), PostgreSQL >= 16 et UTF8, le schéma public, l'absence de schémas applicatifs supplémentaires, les attributs du rôle (pas de superuser, createdb, createrole, bypassrls ou replication), les 19 tables et leur structure, ainsi que la couverture agrégée des habilitations, MFA et candidats à la double validation. Il ouvre une transaction `REPEATABLE READ` en lecture seule avec des délais SQL bornés. Il ne crée aucun objet, ne charge aucune donnée, ne teste pas les écritures, ne vérifie pas cryptographiquement tous les justificatifs ou secrets MFA, et ne valide pas l'intégralité des ACL héritées du rôle PostgreSQL. Un compte de diagnostic dédié avec lecture des tables pilotes suffit; les comptes de migration et d'exploitation doivent être distincts et audités avant une vraie production.

`diagnostic_passed=true` ne signifie pas `tls_pilot_authorized=true`. Ces deux autorisations et `production_authorized` restent distinctes. Un état `empty_or_incomplete` signifie qu'une initialisation/recette est encore nécessaire; le diagnostic ne l'effectue jamais. Le message n'affiche ni DSN, ni compte, ni secrets. Il peut retourner un type d'erreur, à traiter localement sans transmettre la configuration privée.

## 3. Recette Docker HTTPS privée (Linux / Docker Compose v2)

Le Dockerfile apporte Python 3.12, Node.js 22, Nginx, OCR français/anglais/arabe, les dépendances PostgreSQL et Cloudinary. Les tags d'images et versions de dépendances restent à figer par digest/lockfile après validation IT. L'image n'inclut ni `.env`, ni données, ni clés privées. La configuration Docker impose un utilisateur non-root UID 10001, un système de fichiers racine en lecture seule, `cap_drop: ALL`, `no-new-privileges`, une zone temporaire et des limites CPU/mémoire/processus. Aucune variable du `.env` existant n'est injectée dans le service. La recette TLS n'utilise ni Neon ni Cloudinary.

### Préparer les données fictives

1. Créer une base **SQLite de test distincte** en mode local, jamais à partir de données de production. Préparer au moins un administrateur/reviewer et un éditeur distincts, au moins un dossier, les droits explicites pour chaque membre et le MFA TOTP de tous les comptes actifs. Les écrans de droits et les outils MFA existants restent utilisés. Le guide `LISEZ_MOI_CLOUD.md` explique les clés existantes; ne jamais écraser une clé.
2. Arrêter le serveur local, effectuer une copie de recette cohérente avec les outils existants (ou copier une base synthétique fermée et vérifiée, sans journal/WAL en attente). Conserver ses deux clés indépendantes dans un espace protégé. Ne pas créer de compte ou de clé automatiquement au lancement du conteneur.
3. Placer les trois fichiers dans `cloud6-recipe-data/` : `recipe.sqlite3`, `archive.key`, `backup.key`. Ne jamais inclure le répertoire dans Git ou un ZIP public. Le point de montage sera `/srv/diavifin/data`.

### Certificat HTTPS de recette

Sur une machine Linux de test, créer un certificat autosigné **uniquement pour localhost**, pas pour la production. Ou utiliser un certificat de recette fourni par l'IT, avec une chaîne de confiance appropriée. Dans le projet :

```bash
mkdir -p cloud6-recipe-data cloud6-recipe-tls
chmod 700 cloud6-recipe-data
chmod 755 cloud6-recipe-tls
# Une seule fois, uniquement si ces fichiers n'existent pas :
(umask 077; test ! -e cloud6-recipe-tls/server.key && test ! -e cloud6-recipe-tls/server.pem && openssl req -x509 -newkey rsa:2048 -nodes -days 30 -subj /CN=localhost -addext subjectAltName=DNS:localhost -keyout cloud6-recipe-tls/server.key -out cloud6-recipe-tls/server.pem)
# Pour le certificat autosigné ci-dessus uniquement :
cp -n cloud6-recipe-tls/server.pem cloud6-recipe-tls/ca.pem
chmod 600 cloud6-recipe-tls/server.key cloud6-recipe-data/recipe.sqlite3 cloud6-recipe-data/archive.key cloud6-recipe-data/backup.key
chmod 644 cloud6-recipe-tls/server.pem cloud6-recipe-tls/ca.pem
sudo chown -R 10001:10001 cloud6-recipe-data cloud6-recipe-tls
```

`server.pem` = certificat/chaîne du serveur, `server.key` = clé privée, `ca.pem` = ancre de confiance pour le test. Ne jamais copier la clé privée dans le navigateur ou installer aveuglément une autorité de certification. Le navigateur exige une confiance gérée par l'IT. Pour les commandes de recette, `curl --cacert` limite explicitement la confiance à ce certificat. Les ACL Windows/Docker Desktop doivent être adaptées et testées séparément; le mode POSIX 0600 des clés est obligatoire dans le conteneur Linux.

### Construire, démarrer, vérifier

```bash
docker compose -f compose.cloud6.yaml config --quiet
docker compose -f compose.cloud6.yaml up --build -d --wait --wait-timeout 150
docker compose -f compose.cloud6.yaml ps
curl --fail --cacert cloud6-recipe-tls/ca.pem https://localhost:8443/api/health
```

L'URL locale est `https://localhost:8443/collaboration`. Les clés, les comptes, le MFA, les droits explicites et l'intégrité de la base doivent satisfaire le contrôle existant. Le lanceur refusera tout autre profil, toute URL PostgreSQL, toute désactivation du MFA ou des politiques, ou tout miroir Cloudinary. Le serveur FastAPI refuse les origines étrangères, les requêtes sans HTTPS transmis par le proxy et les accès non loopback. Nginx valide l'autorité `localhost:8443`, remplace les en-têtes transmis, borne les requêtes, et n'écrit pas de journaux d'accès. Le test de santé Compose vérifie uniquement l'accès HTTPS au serveur avec certificat approuvé (liveness), pas l'état complet de la base; consulter les opérations réservées à l'administrateur et les diagnostics distincts. En cas de panne d'un processus le lanceur arrête l'autre. Arrêter :

```bash
docker compose -f compose.cloud6.yaml down
```

Ne pas supprimer les montages de données; la sauvegarde chiffrée reste séparée.

## 4. GitHub et validations

Workflow `cloud6-recipe.yml` : deux jobs indépendants, sans secrets réels. Le premier prépare une base SQLite synthétique, exécute le test TLS réel, construit Docker, contrôle le conteneur HTTPS et l'absence de port FastAPI publié. Le second crée une base PostgreSQL 16 jetable locale au runner, vérifie que le diagnostic laisse une base vide intacte, prépare les données fictives et vérifie le diagnostic d'un rôle de lecture non élevé. Le workflow n'est pas un déploiement et ne publie aucune image.

Le numéro de build figure également dans le statut administrateur `/api/ops/status`, sans modification de la version historique RC32.1E. Les tests TLS hors Docker et de non-régression sont consignés dans `docs/CLOUD6_TEST_RESULTS.json`. Les tests Docker et PostgreSQL doivent encore être exécutés sur un environnement autorisé. Le test TLS local couvre des dossiers distincts (pas une démonstration exhaustive de toutes les politiques multisociétés ni des RLS SQL).

## 5. Restant avant V3.0

- Vérifier les connexions réelles à Neon et Cloudinary avec des données fictives.
- Exécuter la suite PostgreSQL, la sauvegarde/restauration native, la projection et le journal transactionnel; passer de la recette pilote à la normalisation validée.
- Préparer un hébergement privé de recette PostgreSQL après analyse de sécurité, rôle de service à privilèges minimaux, limites de connexions et métriques. Ne pas augmenter le nombre de workers sans tests de concurrence et de limites Neon.
- Intégrer le journal normalisé au frontend et finaliser les workflows paramétrables; valider le connecteur Sage réel selon l'édition installée.
- Recette métier multi-secteurs, Power BI, tests de charge, supervision/alertes, durcissement, revue indépendante et autorisation formelle de production.

Aucune publication sur GitHub ni mise en production n'a été effectuée dans ce lot.
