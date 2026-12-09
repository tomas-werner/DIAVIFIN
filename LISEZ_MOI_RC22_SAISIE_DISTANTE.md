# DIAVIFIN V4.0 RC22 - Saisie distante des tableaux

**Candidat de recette, NO-GO production.** Lot cumulatif avec les ameliorations Structure, Analyse, Ergonomie et Rapprochement. Aucun nouveau module metier, aucune migration DDL, aucun changement de `.env`. Le registre pilote de 19 tables reste maitre; le modele relationnel de 150 tables reste la cible.

## Utilisation

Depuis un dossier collaboratif de recette, cliquer sur **Saisie distante** dans la barre du dossier ou celle d'un formulaire. La page `/workspace/<id>/remote-grid` s'ouvre dans un onglet separe; elle est aussi accessible directement avec une session autorisee. Le navigateur recoit le catalogue autorise, les exercices et la revision, puis uniquement les pages demandees (15/30/60/100 lignes) via le registre existant, sans demander l'instantane complet. Un filtre type et un tri sont disponibles; appliquer explicitement les criteres. L'actualisation reinitialise les filtres. Les valeurs numeriques exactes du registre sont affichees en texte. Les autres onglets doivent etre actualises apres enregistrement; ne pas abandonner silencieusement leur travail local.

Consultation des 115 formulaires standards et des formulaires personnalises presents. La lecture filtree ou hors dossier est refusee, comme dans le registre principal. La premiere version de saisie est volontairement bornee:

| Formulaire | Creation (texte) | Modification des brouillons |
| --- | --- | --- |
| core.establishment | code, name, address, city | name, address, city |
| core.cost_center | code, name | name |
| core.project | code, name | name |
| operations.warehouse | code, name, location | name, location |

Le serveur genere l'identifiant, la societe, l'origine `manual`, le statut `draft` et les dates techniques. Les codes actifs en double sont refuses dans le referentiel. La creation est desactivee si un champ obligatoire non pris en charge existe. Aucun changement de code existant, statut, montants, axes, liens, dates metier ou pieces. Les brouillons permanents avec origine importee, justificatif, metadonnees historiques supplementaires, exercice, archivage ou statut non brouillon sont exclus de la modification. Les anciens brouillons sans origine renseignee peuvent etre modifies dans ce perimetre descriptif; l'absence de provenance ne certifie pas une saisie manuelle. Les autres formulaires et modifications utilisent les services historiques.

Les changements de page et de contexte sont bloques tant qu'un lot local est en attente. Enregistrer explicitement un lot d'au plus 100 lignes (un seul formulaire); seul le delta des champs part au backend. Le serveur verrouille le dossier, reverifie le compte, la session, les droits et les revisions de dossier et de ligne. Tous les changements sont soumis a `commit_workspace` et aux validateurs existants dans une transaction unique; un conflit ou une erreur annule le lot. Pas de rebasage automatique. En cas de conflit, les valeurs locales restent affichees; recopier les modifications utiles avant d'actualiser. En cas de reponse reseau incertaine, actualiser et controler les lignes avant de resoumettre, sans rejouer aveuglement. Une ancienne revision ne permet pas de recreer un lot deja valide.

## Architecture et limites

`backend/remote_grid.py` expose le catalogue et l'enregistrement de deltas; `frontend/remote_grid.html` est un ecran autonome, sans dependance au snapshot frontend. `frontend/app.js` et `frontend/shared.js` proposent l'acces. Le service utilise `collaboration.py`, `grid_query.py`, `write_access.py` et la transaction historique. Il ne fait aucune ecriture dans la cible normalisee et ne contourne pas les circuits d'approbation. La pagination n'elimine pas le chargement/verrouillage et la verification de l'instantane **cote backend**. Le filtre et le tri types sont traites par le moteur existant, en memoire backend pour les requetes concernees (30 000 lignes candidates maximum). L'ancien ecran de saisie n'est pas remplace; il reste compatible. Pas de nouvelle table de preferences ni de synchronisation entre appareils.

## Recette ciblee

```sh
python -m tools.verify_release
python run_recipe.py --only test_remote_grid_v4rc22.py --only test_records.py --only test_grid_structure_v4rc22.py --only test_grid_analysis_v4rc22.py --only test_grid_reconciliation_v4rc22.py --only test_write_access_rc5.py --only test_read_access_rc6.py --only test_cloud7_architecture.py --only test_final_reception_v4rc20.py --jobs 4 --report ../saisie-api.json
python run_recipe.py --browser-only --only smoke_remote_grid_v4rc22.py --only smoke_grid_structure_v4rc22.py --only smoke_grid_analysis_v4rc22.py --only smoke_grid_reconciliation_v4rc22.py --report ../saisie-ui.json
```

Tests synthetiques SQLite. Le test Chromium utilise FastAPI TestClient avec transport simule; il ne valide pas la navigation reseau, l'hebergement ou Neon. Les preuves sont rattachees au manifeste de livraison. Les 160 scripts locaux Linux, 92 parcours navigateur (reseau inclus) et 53 profils PostgreSQL sont le plan exhaustif, non des tests tous executes.

## Suite et Neon

Les fichiers du lot SQL Structure et le controle des preferences deja livres sont inchanges. Ne pas creer une vingtieme table pilote ni inventer d'identifiants normalises. Le stockage des vues personnelles `configuration.form_preference` necessite la verification du modele physique cible, une correspondance des identites, des societes et des formulaires, et les autorisations appropriees. Le raccordement des vues SQL, l'extension de la saisie aux autres formulaires, l'edition des relations et nombres sous controles specialises, la migration transactionnelle, l'integration externe, les tests physiques PostgreSQL, la securite et la bascule restent a realiser. Voir `docs/V4_RC22_PRODUCTION_GATES.md`.
