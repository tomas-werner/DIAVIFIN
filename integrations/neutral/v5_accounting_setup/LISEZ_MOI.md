# Lot SQL socle comptable V5.0 Alpha — recette uniquement

**Ne pas exécuter sur la base de production, une branche contenant des données réelles ou le registre pilote.** L'installation exige une base Cloud4 normalisée synthétique neuve, PostgreSQL >=15, les migrations historiques et les trois lots V5 précédents (préférences, référentiels, commercial), avant création des organisations de recette. Le service CLI est volontairement limité à la cible locale de recette; une branche Neon réelle nécessite un contrat d'identité et d'autorisation adapté et validé, et ne doit pas être forcée à accepter ce service.

Ordre recommandé : depuis le projet complet, lancer `python -m tools.recipe_postgres_rc301 --execute --profile cloud-journal` (cluster Docker jetable). Le profil installe ce lot avant les fixtures et exécute les tests physiques. Aucun rôle applicatif de production n'est accordé. Ne jamais donner au frontend un identifiant SQL administrateur.

Exemples (identifiants fictifs à remplacer uniquement avec les identifiants de recette autorisés):

- create : 02_COMPTE.example.json / 03_JOURNAL.example.json
- list : 04_PERIODES.example.json
- calendar : 05_CALENDRIER.example.json
- rename : 06_RENOMMER.example.json

Commande type : `python -m backend.normalized_accounting_setup --recipe-only list --input integrations/neutral/v5_accounting_setup/04_PERIODES.example.json`.

Les fonctions créent uniquement des brouillons, sans activation ni clôture. Un compte créé est inactif. Les journaux sont non validés. En cas d'incertitude après une erreur réseau, consulter le code exact et la version avant de retenter; l'unicité interdit les doublons, mais une erreur ne signifie pas toujours que le serveur n'a rien enregistré. Le diagnostic du calendrier ne certifie pas sa complétude. Aucun plan CGNC officiel n'est fourni par ce lot. La recette physique est obligatoire avant élargissement.
