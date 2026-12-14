# DIAVIFIN V5.1 — Frontend lot 2 : shell, comptabilité et intégrations

Base : 9a4ecdee6908d71e96725a2875d1da9fe1d8aee2. Le 14 décembre 2026, les trois workflows de ce SHA sont terminés avec succès : [synthétique](https://github.com/tomas-werner/DIAVIFIN/actions/runs/49172469081), [cloud](https://github.com/tomas-werner/DIAVIFIN/actions/runs/49172469118), [HTTPS/PostgreSQL](https://github.com/tomas-werner/DIAVIFIN/actions/runs/49172469127).

## Migration

16 scripts supplémentaires, sans changement de contenu des scripts : shell, configuration publique, bridge collaboratif, préférences, missions, saisie, comptabilité (workspace, propositions, référentiels, actifs et clôture), intégrations Sage et externes, revue du cycle métier, analyse financière avancée. Les 27 scripts sont désormais chargés depuis les emplacements du registre canonique par build.py. Les anciens chemins restent des miroirs transitoires contrôlés. Les pages HTML, styles, catalogue, tests consommateurs et routes HTTP ne sont pas déplacés. Aucun changement de logique métier, autorisation, calcul, SQL ou données.

## Contrôles effectués

- Reconstruction du build original : blob 0b536a8a10075791cb9cf5e4e45afa768b4089e4, correspondant au HEAD de départ.
- Registre étendu : 27 entrées, 27 chemins uniques ; 81 cas de rejet synthétiques (divergence, absence, lien symbolique pour chaque source), réussis localement.
- Exécution Python des générateurs original et modifié sur entrées fictives : HTML identique octet pour octet en mode neutre et en mode --mpi avec un seed exclusivement fictif.
- Les blobs des scripts canoniques sont réutilisés à l'identique ; les chemins historiques ne sont pas retirés. Le test de recette existant est étendu à 27 sources et les nouvelles sources deviennent obligatoires au packaging.

Limite : checkout complet indisponible localement (résolution DNS GitHub impossible dans le conteneur). La reconstruction du HTML réel, la recette navigateur et la recette globale du nouveau SHA restent à confirmer par CI. Le test --mpi fictif ne valide pas les données MPI réelles. Aucun déploiement, changement de main ou écriture de production. NO-GO exploitation.

## Suite

Cartographier les consommateurs des scripts historiques (serveur, Node, tests, patrimoine) et des pages HTML avant retrait contrôlé des miroirs. Organiser les ressources et pages sans modifier les URL publiques, puis vérifier la convergence des sources SQL.
