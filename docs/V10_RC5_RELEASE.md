# DIAVIFIN 1.0 RC5 — Identités et habilitations

## Périmètre

La RC5 part de l'archive publiée RC4. Elle conserve les 18 modules, 115 formulaires, 1 645 champs, 54 formules financières et le coffre documentaire. Deux tables additives portent le registre collaboratif à 15 tables. Les 126 tables du socle financier SQL restent un socle distinct; la passerelle RC4 ne couvre que cinq tables, et son écriture PostgreSQL n'a pas été exécutée ici.

La RC5 est une version de recette sur données fictives, **sans autorisation de production**. L'application autonome HTML reste individuelle, sans MFA ni contrôle de serveur. L'environnement partagé requiert le serveur FastAPI. Les nouvelles restrictions concernent les écritures; **elles ne fournissent pas d'isolation des lectures par famille ou champ**, car le registre pilote transmet encore les dossiers complets aux membres. Les droits documentaires du coffre restent distincts.

## Installation et migration

1. Décompresser dans un nouveau dossier. Conserver intacte l'installation RC4, la base, et les clés; ne jamais écraser une base active.
2. Suivre `docs/V10_RC4_RELEASE.md` pour Python, Node.js 22, Tesseract et les dépendances. Les scripts Windows restent non exécutés sous Windows dans cette livraison.
3. Restaurer une sauvegarde vérifiée dans une base de recette isolée. Conserver la clé documentaire originale (et la clé de sauvegarde originale si une sauvegarde chiffrée est utilisée). Ne jamais régénérer les clés pour lire des documents ou comptes existants.
4. Le serveur crée les deux nouvelles tables via SQLAlchemy `create_all`; la migration DDL PostgreSQL de référence est `database/migrations/013_pilot_mfa_write_policies.sql`. Tester d'abord sur une copie. Aucun enrôlement ni changement de droit implicite n'est appliqué aux comptes existants avec les options par défaut.
5. Contrôler le centre d'exploitation, les versions et les données, puis enrôler les utilisateurs et paramétrer leurs droits en environnement de recette. Ne pas mettre les données réelles de MPI dans le dépôt Git, les archives de distribution ou un environnement non validé.

## Authentification multifacteur TOTP

Mécanisme : mot de passe existant plus code TOTP à six chiffres, HMAC-SHA1 (compatibilité RFC 6238), pas de 30 secondes, tolérance d'un pas précédent/suivant. Code accepté au plus une fois par compte et compteur, contrôle transactionnel sous le même verrou utilisateur que la connexion. Le serveur ne crée pas de session sans code valide si le compte possède un facteur. La limitation de huit tentatives par identifiant sur quinze minutes s'applique aussi aux codes MFA. Les erreurs de validation HTTP ne renvoient plus les valeurs rejetées.

Le secret aléatoire de 20 octets est chiffré AES-256-GCM et lié à l'identifiant du compte. La clé MFA de 32 octets est dérivée du master documentaire par HKDF-SHA256 avec contexte `diavifin/mfa/totp/v1`. Elle est cryptographiquement distincte de la clé utilisée pour chiffrer les documents, mais dépend du même master; la clé de sauvegarde RC4 demeure indépendante. Le serveur ne transmet jamais le secret TOTP dans son API. Aucune clé ni secret n'est inclus dans la distribution.

**Provisionnement local uniquement** : se connecter à une console OS de confiance, avec ACL de l'IT, environnement et base corrects. Ne pas capturer ni journaliser la console pendant l'enrôlement. Pour un nouveau coffre, provisionner `backend.archive_key` une seule fois; pour un coffre existant conserver impérativement sa clé. Puis :

```bash
python -m backend.mfa enroll --login compte-recette
```

Ou `ENROLL_MFA_WINDOWS.bat` dans un environnement déjà installé. Le collaborateur saisit son mot de passe, ajoute le secret affiché une seule fois dans une application TOTP (saisie manuelle, SHA-1, 6 chiffres, 30 s) puis fournit un code courant. Le mot de passe et la possession du facteur sont vérifiés avant activation. Toutes les sessions du compte sont révoquées. Attendre le prochain code, puis se connecter sur `/collaboration` avec identifiant, mot de passe et code. Ne pas envoyer de secret par email, chat ou ticket. Synchroniser l'horloge du serveur et des appareils (NTP).

Après enrôlement de tous les utilisateurs actifs **y compris les administrateurs** et vérification de leur connexion, activer `DIAVIFIN_REQUIRE_MFA=1` dans l'environnement du serveur de recette, puis redémarrer. Les comptes non enrôlés ne peuvent ni ouvrir une session ni utiliser une ancienne session. En mode compatible (`0`, défaut local), les comptes sans facteur restent en mot de passe seul; ceux enrôlés exigent toujours TOTP.

Récupération en cas de perte du téléphone : vérifier l'identité selon une procédure IT approuvée, puis depuis une console privilégiée (pas de réinitialisation via HTTP) :

```bash
python -m backend.mfa reset --login compte-recette
python -m backend.mfa enroll --login compte-recette
```

Le reset révoque les sessions, retire le facteur et journalise l'événement `mfa_reset_os_console`. Le journal identifie le compte concerné, pas l'identité OS de l'opérateur; conserver la preuve de l'intervention dans le registre IT. Laisser le mode obligatoire actif pour éviter une réouverture en mot de passe seul. En mode compatible, le compte réinitialisé revient au mot de passe seul jusqu'au réenrôlement. Pas de codes de secours, QR code, SSO, WebAuthn ni récupération autonome dans cette version. TOTP n'est pas résistant au phishing en temps réel; HTTPS réel et audit restent nécessaires. Protéger le master par ACL et copie sécurisée, sans le faire circuler avec la base.

## Habilitations d'écriture

Portail collaboratif > Administration > Habilitations d'écriture (`/permissions`). Choisir une affectation existante (dossier, compte, rôle), puis activer une politique explicite. Les 20 familles du catalogue et le groupe des formulaires personnalisés sont disponibles. Huit actions : créer, modifier, soumettre, contrôler, approuver, retourner, retirer (corbeille), restaurer. Quatre droits supplémentaires : imports Sage, configuration partagée, dépôt documentaire, retrait documentaire. Les cases cochées constituent une liste d'autorisation, pas une extension des rôles : le contrôle hiérarchique, les états approuvés verrouillés et les validations métier restent applicables. Un administrateur peut gérer les affectations et les politiques; il doit être affecté au dossier pour écrire dans ses données. Le rôle lecteur n'écrit jamais.

Exemple de configuration fictive : donner à un analyste les actions Créer, Modifier et Soumettre sur Comptabilité générale et États financiers; au contrôleur indépendant les actions Contrôler, Approuver et Retourner sur ces mêmes familles. Accorder l'accès aux familles nécessaires de référence (société, exercice, période) en fonction des tâches. Le cas du droit de lecture des données RH et juridiques doit être résolu avant toute utilisation réelle : les droits d'écriture ne masquent aucun champ. Un changement de rôle conserve la politique explicite; un retrait d'affectation la supprime par cascade. Une nouvelle affectation peut retrouver les droits historiques si le mode obligatoire est désactivé. Les formulaires personnalisés relèvent toujours du groupe `custom`, indépendamment de leur classement affiché.

Le serveur vérifie les deux modes d'écriture (instantané complet et lots différentiels), y compris la création du rapport financier côté serveur. Un changement de valeurs au moment de la soumission nécessite aussi Modifier. Une opération contenant une action interdite est intégralement refusée. Les dépôts/retraits du coffre exigent leur droit spécial et leur rôle. Les imports et la configuration partagée sont contrôlés séparément. Le journal administrateur contient une empreinte de la politique modifiée et l'auteur; il ne constitue pas un historique intégral de toutes les anciennes politiques.

Après configuration des comptes, activer `DIAVIFIN_REQUIRE_WRITE_POLICY=1` puis redémarrer le serveur de recette. En mode obligatoire, l'absence de politique équivaut à aucune écriture (même pour l'administrateur); il reste possible de configurer les droits depuis l'administration. Sans mode obligatoire, les affectations sans politique explicite conservent les droits historiques du rôle. Les deux variables acceptent seulement `0` ou `1`. Les exemples de configuration TLS RC5 activent les deux options; adapter et enrôler avant le premier démarrage avec ces options. Les règles s'appliquent aux écritures suivantes sans redémarrage lors d'une modification de politique. Le bouton « Mes droits » dans le dossier interroge le serveur; le client n'empêche pas encore toutes les saisies locales non autorisées avant sauvegarde.

## Reprise et contrôles

Les procédures RC4 de sauvegarde et restauration restent disponibles. La vérification RC5 contrôle la présence conjointe des nouvelles tables lorsqu'elles existent, l'authentification du secret MFA chiffré et la structure de chaque politique. Une restauration d'un dossier RC4 sans ces tables est admise, puis la migration additive est exécutée au démarrage. La restauration révoque les anciennes sessions mais conserve les identités, facteurs et politiques de la sauvegarde. Tester immédiatement la connexion et les droits dans la base candidate. Le compteur TOTP restauré provient de la date de sauvegarde; ne jamais réutiliser une sauvegarde ancienne en service actif sans une procédure contrôlée.

## Conditions de sortie

Voir `docs/PRODUCTION_GATE.md` et `docs/TEST_RESULTS_RC5.md`. Le workflow GitHub Actions de recette est préparé; aucune exécution GitHub ou PostgreSQL réelle n'est attestée ici. Pas de mise en production avant recette métier avec les responsables, validation CGNC/fiscale, infrastructure et réseau, isolation des lectures, performances cibles, intégration complète du SQL normalisé, SSO/audit et procédures de reprise. Le projet reste autonome; la fusion Avialux n'est pas réalisée. Les autres moteurs (FP&A notamment) ne sont pas tous portés côté serveur.
