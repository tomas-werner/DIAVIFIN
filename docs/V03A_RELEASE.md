# V0.3a — Première étape de la transition collaborative

## Livré

- Conservation des sources V0.2, des 18 modules et de la base SQL initiale, sans fichier MPI ni données de démonstration.
- Nouveau centre Missions & tâches, avec vues Kanban et tableau, filtres de validation, mission et responsable, retard calculé selon la date locale.
- Répertoire local de collaborateurs, fiches de mission, rattachement des tâches au contexte société/exercice, journal des travaux datés et déclaration facultative de durée.
- Le statut opérationnel et le statut de validation sont distincts. Les tâches annulées sont exclues de l'avancement, lequel est un simple décompte non pondéré. Aucune durée n'est inférée de l'activité informatique. Le rapport affiche les brouillons et les éléments contrôlés avec leur statut.
- Rapport journalier ou périodique, filtré par date et collaborateur, export CSV et impression PDF navigateur. Pas de transmission automatique.
- Proposition `database/migrations/0002_collaboration_DRAFT.sql` et recette SQL réversible. Aucune migration de données locales vers PostgreSQL n'est effectuée.

## Recette locale

- Tests Chromium V0.2 : navigation, création, saisie, grille, corbeille, Sage fictif, balance, calculs : réussis.
- Tests API V0.2 : santé, HTML, import XLSX et création des 3 exports Office : réussis.
- Nouveau test Chromium : création d'un collaborateur fictif, mission, tâche et changement d'état, avancement, journal prérempli, reporting et filtre de date, export CSV et séparation des exercices : réussi, aucun événement pageerror.
- Syntaxe des sources JavaScript : vérifiée. Le HTML est généré par `python build.py`.

## Limites et précautions

- Les données sont toujours dans IndexedDB. Le serveur auxiliaire reste strictement local. Pas de synchronisation, d'authentification ou d'autorisation collective. Ne pas exposer ce prototype au réseau ni y travailler avec des données réelles partagées.
- Les utilisateurs du répertoire ne sont pas des comptes connectés. Les transitions de validation sont celles de la V0.2 et ne sont pas opposables comme règles de contrôle interne.
- La migration n'a pas été exécutée, PostgreSQL et son pilote n'étant pas disponibles ici. Les relations SQL avec les sociétés/exercices sont proposées, mais les contrôles d'appartenance des utilisateurs, les politiques RLS, la migration des identifiants et les API transactionnelles restent à implémenter et tester. Les codes de missions et de collaborateurs devront être dédupliqués avant migration. Le catalogue SQL ne se synchronise pas encore avec le catalogue local.
- Pas de fusion Avialux ni de déploiement GitHub. Vérifier les droits de réutilisation et utiliser un dépôt privé pour les travaux internes.
- Exporter une sauvegarde JSON avant changement de version. Utiliser la même origine navigateur si l'on souhaite retrouver les données locales. Tester la restauration avec une copie, jamais sur le seul exemplaire de travail.

- Une relance globale après ajustements CSS/documentation/version a dépassé le délai disponible. Les tests navigateur et API cités ont réussi avant ces ajustements ; la syntaxe et la construction finale sont vérifiées. La recette finale complète reste à relancer.
