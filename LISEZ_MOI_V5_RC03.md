# DIAVIFIN V5.0 RC03 — Contrôle de gestion des projets

Livraison cumulative basée sur RC02.9. Le registre historique, la chaîne SQL et les fichiers métier antérieurs sont conservés. Version de recette locale uniquement, pas de déploiement. L'identification historique du serveur/front-end n'est pas renommée.

## Nouveaux éléments
- `backend/normalized_project_cost.py` : charges comptabilisées classe 6 par projet et centre, budgets, contrats d'achat, situations de travaux, factures et affectations ; rapport en lecture seule.
- `tools/v5_project_cost_view.py` : restitution HTML, recalculée depuis la connexion de recette.
- `tests/test_normalized_project_cost_rc03.py` : 54 contrôles locaux, dont protection contre les sorties HTML non échappées, périmètres et références, avances et crédits commerciaux, montants réservés et doublons.
- `integrations/neutral/v5_rc03_project_cost` : diagnostic SQL agrégé en lecture seule et exemple de rapport. Aucune nouvelle table ni migration officielle.
- `docs/v5_rc03` : exemple HTML autonome fictif et rapport de recette. 16 scripts réussis et contrôles de rendu Chromium en mémoire sur deux dimensions (1440 et 390 px), aucun débordement horizontal de la page après correction.

## Utilisation locale
Dans l'environnement de recette existant : `python tests/test_normalized_project_cost_rc03.py`. Pour générer une démonstration HTML : `DIAVIFIN_RC03_FIXTURE_HTML=/tmp/projets.html python tests/test_normalized_project_cost_rc03.py`.

## Limites et prochaine étape
La recette de ce module ne couvre pas PostgreSQL, les utilisateurs réels ou la persistance, le raccordement des 115 formulaires et les interfaces historiques. Elle est limitée aux charges de classe 6 ; terrain, stocks, capitalisation, coûts indirects, avenants et unités de sortie doivent encore être modélisés et rapprochés. Le montant contractuel n'a pas de base HT/TTC confirmée ; les décomptes n'ont pas de sémantique périodique/cumulative explicite. Aucun cumul des décomptes ni reste à engager n'est calculé. Aucun coût de revient complet, coût à terminaison ou solde bancaire certifié n'est déclaré. La restitution est un état courant filtré par date, non un historique d'approbations. Le diagnostic Neon est à exécuter sur une branche de recette autorisée uniquement.
