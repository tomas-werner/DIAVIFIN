# DIAVIFIN V5.1 - Premier essai Web sur un hote prive

**Recette synthétique, NO-GO production.** Le premier essai ne nécessite
ni Neon ni Cloudinary, ni données MPI. Le backend FastAPI doit tourner :
un hébergement statique de DIAVIFIN.html seul ne permet pas de tester
l'ERP collaboratif. Le mode HTTPS privé existant ne doit pas être publié
sur Internet, même en recette. La version Windows utilise la même origine.

## 1. Choisir le candidat et l'hôte

Retenir un SHA complet de main dont tous les workflows requis sont terminés
avec succès, dont la réception consolidée et la recette HTTPS. La réussite
du workflow ne valide pas les données réelles. Préparer une VM Linux autorisée
avec Docker Engine et Compose v2, SSH et espace chiffré. Préférer un accès SSH
restreint par VPN/pare-feu, jamais 8080 ou 8443 publics. Le profil de recette
est fixé à localhost:8443 et n'est pas compatible avec un PaaS imposant un
port externe ou un nom d'hôte public. Un hébergeur de ce type exige une
adaptation distincte; ne pas désactiver les gardes.

## 2. Générer les comptes et données fictifs

Depuis le checkout exact et un venv Python sur l'hôte, suivre
[PREPARER_RECETTE_PRIVEE_V51.md](PREPARER_RECETTE_PRIVEE_V51.md) jusqu'à la
génération hors ligne. **Ne pas exécuter le transfert Neon.** Le générateur
crée cinq comptes à mots de passe et secrets MFA aléatoires, deux sociétés,
un budget brouillon de 1 200 MAD, les clés et une sauvegarde chiffrée.

Le répertoire synthétique doit être neuf, privé et hors du dépôt. Garder les
identifiants privés séparés des données montées. Sur un checkout neuf dédié
à la recette, en opérateur autorisé, copier les trois fichiers vérifiés
vers les montages attendus, sans écrasement (SRC désigne le répertoire
synthétique réellement généré; vérifier qu'il n'existe aucun montage précédent) :

    test ! -e cloud6-recipe-data && test ! -e cloud6-recipe-tls
    mkdir -m 700 cloud6-recipe-data
    mkdir -m 755 cloud6-recipe-tls
    install -m 600 "$SRC/data/recipe.sqlite3" cloud6-recipe-data/recipe.sqlite3
    install -m 600 "$SRC/keys/archive.key" cloud6-recipe-data/archive.key
    install -m 600 "$SRC/keys/backup.key" cloud6-recipe-data/backup.key

Exécuter les commandes avec arrêt à la première erreur. Les clés originales
ne doivent jamais être régénérées. Ces dossiers sont exclus du contexte
Docker et de Git. Ne pas copier les identifiants dans le projet ou dans une
image. Le guide LISEZ_MOI_CLOUD6.md décrit la création unique du certificat
localhost, les droits UID 10001, le démarrage et le contrôle de santé
Docker; appliquer ces instructions avec l'IT et ne pas recréer les dossiers.

    docker compose -f compose.cloud6.yaml config --quiet
    docker compose -f compose.cloud6.yaml up --build -d --wait --wait-timeout 150
    docker compose -f compose.cloud6.yaml ps
    curl --fail --cacert cloud6-recipe-tls/ca.pem https://localhost:8443/api/health

## 3. Ouvrir le navigateur depuis le poste de test

Sur le poste client, après vérification de l'empreinte de la clé SSH de
l'hôte, ouvrir un tunnel autorisé (remplacer USER et HOST) :

    ssh -N -o ExitOnForwardFailure=yes -L 127.0.0.1:8443:127.0.0.1:8443 USER@HOST

Utiliser la CA de recette approuvée par l'IT et installer uniquement son
certificat public dans le magasin de confiance du profil de test. Vérifier
l'empreinte par un canal indépendant. Ne pas copier server.key ni utiliser
--ignore-certificate-errors, curl -k ou un contournement du navigateur.

Adresse : https://localhost:8443/collaboration

Le compte recipe-analyst et son TOTP se trouvent dans le dossier privé
credentials généré. Les distribuer par un canal sécurisé (de préférence
facteurs séparés et réenrôlement sur authentificateurs individuels).
Ne pas envoyer de mot de passe ou secret TOTP dans un rapport de bug.

## 4. Grille d'essais à réaliser sur données fictives

- Authentification MFA, déconnexion, isolation des deux sociétés et rôles.
- Navigation, sélection de société/exercice, recherche et formulaires.
- Comptabilité et états, import Sage fictif, contrôle de gestion, budget,
  reporting, exports Excel, trésorerie et coffre selon les droits.
- Budget de 1 200 MAD : analyste, contrôle indépendant, approbation par
  direction; vérifier le verrouillage et la distinction budget/réalisé.
- Affichage PC/mobile, langues, téléchargements, erreurs et reprise.
- Même origine dans le client Windows lorsque son artefact de recette est
  disponible et autorisé; comparaison des parcours Web/Windows.

Pour un écart : noter le SHA, navigateur, écran, rôle de recette, scénario,
résultat attendu/observé et heure; exclure données privées et secrets.
Arrêter le conteneur après essai avec docker compose -f compose.cloud6.yaml down.
Conserver les montages et les sauvegardes. Retirer la CA de recette quand
elle n'est plus utilisée. Aucun GO réel avant validation des portes T1-T11.

## 5. Recettes automatiques

La suite final-reception exécute les parcours navigateur et PostgreSQL;
cloud6-recipe teste le véritable proxy HTTPS privé. Le nouveau smoke
smoke_hosted_https_v51.py utilise la base jetable CI, un profil Chromium
avec CA de recette temporaire, login MFA, navigation société, isolation,
session, rechargement, affichage mobile et déconnexion. Il ne valide pas
le serveur acheté par l'utilisateur ni les comptes de production.

La recette HTTPS Docker et la recette Windows sont des workflows obligatoires distincts de final-reception. Le rapport consolidé ne les atteste pas automatiquement : vérifier leurs résultats sur le même SHA, sans reprendre les succès d'un commit précédent. Le test HTTPS fait ses appels API dans le navigateur, avec la CA temporaire et sans désactiver les erreurs TLS.
