# DIAVIFIN — Pack Antigravity RC06.5 vers RC07.1

## Windows : ouvrir le projet

1. Conserver une copie de ton projet actuel, des données et des clés. Ne pas décompresser dans le dossier déjà utilisé pour la production.
2. Télécharger `DIAVIFIN_ANTIGRAVITY_RC06.5.zip`. Clic droit > Extraire tout... ; choisir un emplacement court, par exemple `C:\Dev`. Tu obtiendras `C:\Dev\DIAVIFIN_ANTIGRAVITY`.
3. Ouvrir Google Antigravity. Dans l'interface Projects, cliquer sur New Project (dossier +), Add Folder, sélectionner `C:\Dev\DIAVIFIN_ANTIGRAVITY`, puis Create. Dans une interface plus ancienne : Open Workspace > Open New Workspace. Dans l'éditeur : File > Open Folder si disponible.
4. Le dossier ouvert doit contenir `DIAVIFIN_V4_RC22`, `KIT_NEON_CLOUDINARY`, `REFERENCES` et `PROMPT_ANTIGRAVITY_DIAVIFIN_RC07.1.md`. Le nom historique `DIAVIFIN_V4_RC22` est normal : le contenu est RC06.5. Ne pas ouvrir le ZIP directement. Ne pas mélanger les copies du kit avec les fichiers du code, déjà intégrés.
5. Choisir Request Review (ou un mode avec approbation des commandes) dans les paramètres du projet. En mode Local, l'agent modifie les fichiers de ce dossier de travail : conserver le ZIP intact. Si tu travailles dans un dépôt Git existant, préférer une branche ou un worktree isolé et demander d'abord une comparaison de l'existant avec ce pack; ne pas écraser le dépôt.
6. Dans le chat d'Antigravity, coller :

   `Lis intégralement PROMPT_ANTIGRAVITY_DIAVIFIN_RC07.1.md, puis 00_LIRE_AVANT_DE_COMMENCER.md et les guides du dossier REFERENCES. Le code source est dans DIAVIFIN_V4_RC22 et le kit dans KIT_NEON_CLOUDINARY. Exécute la mission RC07.1 en respectant les garde-fous, sans modifier ma base de production ni exposer mes secrets. Commence par l'audit en lecture seule.`

7. Vérifier le plan proposé et approuver uniquement les commandes nécessaires. Les modifications doivent être faites sur la copie de travail, pas sur l'ancien projet actif.

Documentation officielle : https://antigravity.google/docs/ide-getting-started?hl=fr

## Neon

Dans `KIT_NEON_CLOUDINARY/01_SQL_NEON` :
- 00_DIAGNOSTIC_NEON.sql : base actuelle, lecture seule.
- 01_INSTALLATION_CUMULATIVE_RECETTE.sql : uniquement dans un projet Neon de recette séparé, base vide exactement nommée `diavifin_test_normalized_cloud4`.
- 02_CONTROLE_STRUCTURE_162_TABLES.sql et 03_CONTROLE_DROITS_RLS.sql : contrôles de recette et, si pertinents, diagnostic en lecture seule.
- sources_originales : 33 sources de référence, ne pas les exécuter en plus du cumulatif.

Laisser l'agent analyser le diagnostic et préparer une migration différentielle si la base actuelle a déjà des tables. Ne pas appliquer le cumulatif sur cette base. Aucun secret à coller dans le chat ou dans SQL Editor. Se connecter à https://console.neon.tech.

## Cloudinary et secrets

Le fichier `KIT_NEON_CLOUDINARY/02_CONFIGURATION/CONFIG_BACKUP.example` liste les variables et les contraintes. Récupérer les accès de recette dans https://console.cloudinary.com/. Configurer les secrets côté backend dans un .env local privé, non suivi par Git, ou dans le gestionnaire de secrets de l'hébergement. L'agent doit vérifier les emplacements et les variables réellement consommées par le code. Ne pas recopier les clés privées dans le pack. Ne pas remplacer le .env historique ou ses clés.

L'agent doit tester Cloudinary avec un espace de recette distinct et des fichiers fictifs uniquement. Cloudinary est un miroir de documents et d'archives chiffrées; la base SQL reste dans Neon. Les scripts Python de sauvegarde/restauration sont déjà présents dans le projet; ils exigent un environnement Linux/POSIX. Sur Windows, prévoir WSL2 ou un serveur Linux de recette après vérification de compatibilité. Consulter le guide technique avant toute commande d'écriture, de restauration ou de transfert.

## Ce que contient le pack

- DIAVIFIN_V4_RC22 : les 1 559 fichiers du ZIP projet RC06.5, inchangés.
- KIT_NEON_CLOUDINARY : les 49 fichiers du kit RC06.5, inchangés.
- REFERENCES : guide technique, diagnostic HTML et rapports de recette/intégrité.
- PROMPT_ANTIGRAVITY_DIAVIFIN_RC07.1.md : mission autonome structurée, reprenant les objectifs de la prompt précédente.

Les archives et le manifeste ont été contrôlés lors de l'assemblage. Cette livraison ne contient pas les données réelles, les clés privées ou les identifiants de connexion à tes comptes. Aucune connexion distante, installation sur ton PC, migration réelle ou mise en production n'a été effectuée. La recette physique PostgreSQL et Cloudinary reste à réaliser. Conserver les rapports locaux comme preuves locales, non comme une certification de production.
