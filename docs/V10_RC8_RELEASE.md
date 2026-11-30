# DIAVIFIN V1.0 RC8 — Collaborative ERP

**Version de recette, uniquement sur données fictives.** Cette livraison part de la RC7 et ne remplace pas ses fonctions financières. Le centre de travail est un service collaboratif distinct des anciens formulaires locaux de missions : aucune migration automatique de leurs collaborateurs déclaratifs vers des comptes nominatifs.

## Démarrage

1. Décompresser le projet dans un dossier privé. Suivre les prérequis RC4/RC5 dans le README (Python, Node.js 22, dépendances, configuration locale et clés conservées). Sauvegarder la base et ses clés avant tout changement. Ne jamais restaurer par-dessus une base active.
2. Sur une copie de recette SQLite, les deux tables RC8 sont créées au démarrage par SQLAlchemy. La migration `database/migrations/015_pilot_team_work.sql` propose le DDL additif équivalent ; la recette PostgreSQL est préparée mais pas exécutée. La base financière reste le registre pilote, pas l'ensemble des tables normalisées.
3. Démarrer le serveur (scripts START_LINUX.sh ou START_WINDOWS.bat). Se connecter au portail `/collaboration` sur l'adresse locale configurée, généralement http://127.0.0.1:8080. Un dossier avec accès complet propose **Espace travail équipe**. Le HTML autonome ne contient pas ce service serveur.
4. Créer les comptes et affectations dans l'administration existante. Un responsable doit être actif, membre du dossier, en accès complet, de rôle collaborateur ou contrôleur, et disposer des droits edit et submit de la famille de `workflow.task` lorsque la politique d'écriture est restreinte. Le contrôleur crée les tâches (create), peut les réaffecter (edit), les retourner (return), les approuver (approve) ou les annuler (delete). Les politiques obligatoires RC5/RC6 restent applicables. Aucune exception administrateur hors dossier.

## Parcours de travail

- Une tâche a un titre, un regroupement de mission libre, une description, une échéance, une priorité et un responsable nominatif. Une mission n'est pas encore une entité hiérarchique séparée dans ce nouveau registre.
- Le collaborateur retrouve ses tâches dans la vue Mes tâches. Il démarre, déclare son temps en minutes avec date et commentaire, commente puis soumet. La vue En retard affiche les tâches ouvertes dépassant leur échéance (date UTC). Le tableau de bord calcule ces alertes à la demande ; aucun rappel en arrière-plan.
- Le contrôleur retrouve les tâches soumises dans À contrôler. Il peut approuver ou retourner pour correction avec motif. Le responsable ou le dernier soumissionnaire ne peut approuver sa propre tâche. Une tâche retournée doit être redémarrée et resoumise. Réaffectation possible sur une tâche non soumise et non terminale avec motif. L'annulation est possible hors soumission et hors état terminal. Une tâche approuvée ou annulée ne peut plus être modifiée via cette API.
- Les commentaires et temps déclarés sont des événements append-only côté API. Les minutes de chaque tâche sont cumulées ; les statistiques de charge attribuent le temps à l'auteur réel, y compris après réaffectation. La limite journalière de 1 440 minutes s'applique par dossier et auteur, pas globalement. Les temps ne constituent ni une mesure automatique du travail ni une paie.
- Pagination de 50 tâches dans l'écran, API jusqu'à 100 par page. Les indicateurs de l'équipe couvrent tout le dossier, pas uniquement la page courante. Journal paginé. Le compteur de retard inclut les tâches soumises non encore approuvées.
- Une approbation de tâche ne vaut pas validation comptable, ni validation d'un document ou d'un rapport. Aucune dépendance automatique avec ces enregistrements n'est créée.

## Architecture et sécurité

`pilot_team_tasks` contient l'état courant, `pilot_team_events` conserve une révision et le snapshot associé pour chaque action. Tous les changements, y compris commentaires et temps, augmentent la révision. Une révision obsolète provoque HTTP 409 ; la transaction enregistre la tâche et l'événement ensemble sous le verrou de dossier existant. Le moteur utilise les vrais comptes et non un nom transmis par le navigateur. Le registre et son historique sont accessibles à tous les membres en lecture complète du dossier ; les modifications sont limitées au responsable et aux contrôleurs habilités. Ne pas écrire de données sensibles dans les champs libres si ces membres ne doivent pas les voir. Les membres filtrés RC6/RC7 n'ont aucun accès à ce nouveau service, y compris via les API directes. Un lecteur complet peut consulter, sans agir. Il n'existe pas de confidentialité par tâche ni de canal de conversation privé.

API : `GET/POST /api/collab/workspaces/{wid}/team`, `GET /{tid}/history`, `POST /{tid}/actions` sous le même préfixe. Les actions de mutation exigent le header de garde existant. Les lectures prennent aussi le verrou de dossier pour sérialiser avec les changements de politiques ; cela peut peser sur les performances à grande échelle. La restauration SQLite vérifie la présence des deux tables (si RC8), la suite des révisions, le dernier snapshot et le total des minutes. Les contrôles d'intégrité ne constituent pas un journal inviolable contre un administrateur de base malveillant.

## Tests

26/26 scripts rapides exécutés dans deux lots, avec 3 processus de test indépendants ; le test PostgreSQL de transfert normalisé a ignoré sa branche serveur. Parcours Chromium RC8 via pont de test FastAPI réussi (affectation, filtre personnel, déclaration de temps, soumission et approbation). Migration DDL et création automatique vérifiées sur un schéma RC7 synthétique en retirant d'abord les deux tables RC8 ; le registre existant a conservé son nombre de lignes. Voir `TEST_RESULTS_RC8.md`. Les essais complets de tous les écrans historiques et la nouvelle recette CI PostgreSQL ne sont pas exécutés.

## Reste à développer

RC9 : personnalisation centralisée, ergonomie et intégration de la navigation. Avant production : migration explicite des anciennes missions, liens tâches/enregistrements et missions hiérarchiques, supervision multisociétés, notifications réellement distribuées, révision des politiques de confidentialité du travail, contrôle de capacité et audit indépendant ; validation PostgreSQL, CGNC, fiscalité et états officiels, connexion Sage et intégration normalisée complète. La décision de mise en production dépend des responsables IT/métier. Ne pas importer les données réelles dans ce pilote.
