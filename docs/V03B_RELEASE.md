# DIAVIFIN V0.3b — Pilote de collaboration centralisée

## Livrables et portée

Cette version conserve les 18 modules, 112 formulaires, les champs et moteurs existants de la V0.3a. Elle ajoute un portail de collaboration et un stockage central des dossiers par instantanés JSON versionnés. Les dossiers sont séparés par société, multi-exercices. La page HTML autonome reste utilisable comme prototype individuel : elle ne se connecte pas au stockage partagé hors serveur.

L'environnement de recette est volontairement local, à données fictives. Aucune donnée MPI, aucun compte de test persistant et aucun mot de passe initial ne sont livrés. Ne pas exposer ce serveur au réseau, ne pas l'utiliser comme source de production.

## Démarrage Windows

1. Décompresser l'intégralité du ZIP, installer Python 3.11 ou 3.12 si nécessaire.
2. Exécuter `INIT_ADMIN_WINDOWS.bat` une seule fois. Choisir un mot de passe personnel de 12 caractères minimum. Le login est `admin`. Ne pas réutiliser un mot de passe d'entreprise.
3. Exécuter `START_WINDOWS.bat`. Le serveur écoute seulement sur `127.0.0.1:8080`.
4. Ouvrir `http://127.0.0.1:8080/collaboration` et se connecter. Créer un dossier société, créer les comptes et affecter leurs droits. L'administrateur est initialement contrôleur du dossier qu'il crée.
5. Ouvrir le dossier, créer la fiche société puis l'exercice. Après chaque traitement, cliquer **Enregistrer au serveur**. Aucun autosave serveur n'est activé : les modifications non enregistrées restent dans la mémoire de la page et une alerte s'affiche lors de la fermeture.
6. Pour tester plusieurs utilisateurs sur la même machine, utiliser des profils navigateur indépendants ou un autre navigateur. Deux onglets du même profil partagent la session.

## Démarrage Linux/macOS

```sh
python3 -m venv .venv
. .venv/bin/activate
pip install -r backend/requirements.txt
python -m backend.collaboration init-admin --login admin --name "Administrateur DIAVIFIN"
python -m backend.server
```

Mode individuel : `DIAVIFIN.html` directement dans le navigateur, ou `/` via le serveur. Ce mode conserve l'ancien IndexedDB et ne bascule jamais automatiquement les données privées vers un dossier partagé.

## Droits et validations du pilote

| Rôle | Droits |
|---|---|
| Consultation | Lecture de tout le dossier affecté et de ses versions, exports; aucune écriture serveur |
| Saisie | Création/modification/suppression réversible de brouillons, soumission, import Sage; pas de configuration partagée ni d'approbation |
| Contrôle | Saisie, configuration des formulaires/modules/formules, contrôle d'une ligne soumise par un autre utilisateur, approbation et retour brouillon |
| Administrateur | Création de comptes et dossiers, affectations, désactivation. Accès au contenu via affectation explicite comme les autres utilisateurs |

Le circuit standard serveur est `draft -> submitted -> reviewed -> approved`. Une nouvelle ligne doit d'abord être enregistrée au serveur en brouillon, puis soumise dans une nouvelle sauvegarde. Le contrôleur doit être distinct du dernier éditeur/soumetteur, ne peut pas modifier les valeurs lors du contrôle, et les lignes approuvées sont verrouillées. Une nouvelle révision fonctionnelle crée une nouvelle ligne; elle ne remplace pas silencieusement l'ancienne. Le même contrôleur peut contrôler puis approuver dans ce pilote. Les workflows personnalisés restent disponibles uniquement en mode local. Le circuit hiérarchique complet par type de mission, les habilitations par champ, les approbations des imports, les clôtures d'exercice et la séparation complète des pouvoirs restent à construire.

## Stockage et sauvegardes

- SQLAlchemy et SQLite sont utilisés pour la recette (`data/collaboration.sqlite3`). Tables `pilot_users`, `pilot_sessions`, `pilot_workspaces`, `pilot_memberships`, `pilot_versions`, `pilot_admin_events`, `pilot_login_limits`. Le stockage est **par instantané JSON**, et non encore dans les 126 tables métiers normalisées du socle SQL.
- Une sauvegarde est atomique : le serveur compare la révision reçue avec la révision courante. Une révision périmée reçoit HTTP 409 et n'écrase pas le travail d'autrui. Il faut exporter la copie non enregistrée, recharger puis réconcilier manuellement les modifications. Pas de fusion automatique ni d'édition simultanée cellule par cellule.
- Les versions serveur conservent l'auteur authentifié et l'instantané. Elles sont accessibles aux membres du dossier. L'historique de l'interface historique reste indicatif. Les administrateurs de base peuvent toujours modifier la base : pas de journal cryptographiquement inviolable.
- `BACKUP_WINDOWS.bat` ou `python -m backend.backup` crée une copie SQLite indépendante et vérifie `PRAGMA integrity_check`. Destination personnalisée : `python -m backend.backup --destination chemin/backup.sqlite3`. Pas de chiffrement automatique ni de planification installée. Stocker sur un support protégé. Pour une restauration, arrêter le serveur, sauvegarder la base courante, tester la copie sur un environnement isolé avant remplacement. Ne pas réutiliser les sessions d'une ancienne sauvegarde en production.
- Le fichier JSON exporté ne contient pas les comptes ni les mots de passe, mais contient les données financières. Les sauvegardes serveur incluent les comptes et les sessions hachées et doivent être particulièrement protégées.

## Adaptateur PostgreSQL (non testé ici)

`pip install -r backend/requirements-postgres.txt`, puis définir `DIAVIFIN_DATABASE_URL=postgresql+psycopg://...` dans l'environnement du processus (ne jamais inscrire les secrets dans Git). Utiliser une base vide de test et un compte de base dédié. SQLAlchemy crée les sept tables pilote, séparées des schémas métier existants. Aucune migration automatique des instantanés vers les 126 tables, ni fusion avec Avialux, n'est réalisée. PostgreSQL, Docker et le pilote n'étaient pas disponibles dans l'environnement de recette. L'adaptateur doit être validé sur un vrai serveur; `create_all` est provisoire, à remplacer par des migrations versionnées.

## Tests effectués

- `python tests/test_collaboration.py` : réussi avec base SQLite temporaire. Authentification, hachage, garde d'écriture, refus d'accès non affecté, consultation sans écriture, conflit de révision, isolation de contexte, verrouillage des lignes approuvées, contrôle d'autrui, révocation, historique et reprise après réouverture du moteur. Changement de mot de passe, désactivation du compte et lecture de la sauvegarde indépendante réussis.
- `python tests/smoke_shared_browser_inprocess.py` : réussi. Chromium, vraie API FastAPI via transport de test en mémoire, sans accès réseau. Portail, affectation, création d'une société, deux sessions distinctes, conflit, rechargement, consultation et historique sans erreur JavaScript.
- `python tests/smoke_api.py` : réussi avant les derniers ajustements du portail : santé, HTML, import XLSX et exports Office. Les routes auxiliaires sont conservées.
- `python tests/smoke_browser.py` : a atteint `browser errors []` après navigation des modules, saisie, édition, corbeille, import Sage fictif et calculs. La relance globale a dépassé la limite de temps; la fin de cette recette et le test missions restent à relancer sur poste cible.
- `python tests/smoke_shared_browser.py` : accès HTTP réel bloqué par la politique Chromium de l'environnement (`ERR_BLOCKED_BY_ADMINISTRATOR`). Le test est livré pour exécution sur le poste cible, il ne constitue pas une recette HTTP réussie.
- `python build.py`, `node --check frontend/app.js`, `node --check frontend/shared.js`, compilation Python : réussis.

Les captures dans `docs/` contiennent uniquement les données fictives de recette. Les tests créent leurs comptes et bases temporaires, aucun de ces comptes n'existe dans le produit livré.

## Ce qui reste indispensable avant V1.0

1. PostgreSQL réel et migrations, API CRUD transactionnelles sur les tables métiers, contrôle d'appartenance par ligne, RLS et comptes de service.
2. Authentification d'entreprise / MFA, HTTPS, gestion des secrets, durcissement, tests d'intrusion, permissions par module et champ, règles de conservation et journaux d'audit séparés.
3. Stockage documentaire privé, quotas, sauvegardes chiffrées hors machine, politique RPO/RTO et test de restauration complète; mise en place de la planification selon l'hébergement.
4. Travail collaboratif fin (verrouillage/versions par objet), réconciliation des conflits, performances à grande échelle, affectation des missions à de véritables comptes et notifications.
5. Saisie matricielle spécialisée, mapping CGNC confirmé, moteurs financiers approfondis, OCR structuré et recette métier. Importer les données MPI uniquement dans un environnement autorisé; ne jamais les publier sur GitHub.
6. Fusion Avialux conditionnée par la disponibilité du code et les droits de réutilisation; frontend React/TypeScript, CI/CD et déploiement de production encore non réalisés.

## Décisions provisoires

Un dossier par société, sauvegarde explicite, rôle contrôleur distinct du dernier éditeur, session de huit heures, SQLite pour la recette, stockage de versions intégrales et accès aux versions historiques par les membres. Ces choix sont réversibles, mais doivent être validés avant mise en service réelle. Le pilote est limité à 24 Mio par instantané et 150 000 lignes de formulaires; il ne dimensionne pas une infrastructure d'entreprise. Le serveur demeure limité au poste local, cookie HttpOnly/SameSite strict mais sans attribut Secure en HTTP local. Le hachage PBKDF2, la limitation des tentatives par identifiant et les contrôles implémentés ne remplacent pas un audit de sécurité.
