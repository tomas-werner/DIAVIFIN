# DIAVIFIN V4.0 RC22 - Saisie distante typee et relations controlees

**Candidat de recette, NO-GO production.** Cette livraison est cumulative avec Saisie distante, Rapprochement, Ergonomie, Analyse et Structure. Aucun changement de DDL, aucun secret, aucun nouveau module metier. Le registre pilote de 19 tables reste la source operationnelle; les 150 tables normalisees restent la cible. Les garde-fous de recette sont conserves.

## Perimetre des six referentiels

| Formulaire existant | Creation du brouillon | Modification autorisee |
| --- | --- | --- |
| core.establishment | Code, nom, adresse, ville | Nom, adresse, ville |
| core.cost_center | Code, nom, centre parent | Nom et, sous controle, centre parent |
| core.project | Code, nom, dates, budget, etablissement, centre de couts | Nom et, sous controle, dates, budget et liens |
| operations.warehouse | Code, nom, emplacement, etablissement | Nom, emplacement et, sous controle, etablissement |
| operations.party | Code, raison sociale, ville, categorie, contact, roles client/fournisseur explicites | Raison sociale, ville, categorie, contact |
| operations.item | Code, nom, type, categorie, unite (defaut `unit`) | Nom, categorie |

Le code reste immuable apres creation; les nouveaux codes sont verifies sans distinction de casse, y compris au sein du lot. Les deux roles du tiers doivent etre choisis et au moins un doit etre vrai. Le type et l'unite d'article restent immuables apres creation dans cette grille. Les comptes, statuts, prix, limites de credit, validations, imports et autres champs restent du ressort des services specialises.

Le montant du budget projet est saisi et stocke en texte decimal exact (virgule ou point, quatre decimales maximum, pas d'exposant, 0 a 900719925474.0991, limite conservatrice du pilote); aucune conversion JavaScript en flottant. Une valeur historique non modifiee est conservee. Les dates sont ISO AAAA-MM-JJ, avec debut <= fin. Les relations sont choisies par recherche paginee (30 resultats dans l'interface, maximum 100 via l'API), code/libelle/ID. La reference doit etre permanente, du meme dossier/societe, active si le champ existe, non archivee, et au statut draft ou approved. Les chaines de centres de couts sont controlees contre les cycles et references manquantes. Un lien vers un brouillon n'est pas une approbation.

Les champs structurels (dates, budget, parent et axes) d'une ligne existante ne peuvent changer que si la provenance `manual` est explicite et si aucune autre ligne du registre courant, y compris archivee, ne contient son identifiant dans ses valeurs (y compris les champs imbriques). Ce controle conservateur peut refuser un texte egal a un identifiant. Il ne prouve pas l'absence de liens dans les anciennes versions, archives physiques ou systemes externes. Les anciens brouillons sans provenance peuvent seulement recevoir les changements descriptifs autorises. La grille ne modifie aucun statut. Les controles de ce lot sont propres au nouvel endpoint de saisie distante et ne remplacent pas les validations historiques.

## Architecture

`backend/remote_grid.py`: contrat strict par formulaire, `POST /api/collab/workspaces/{wid}/remote-grid/references`, verifications de contexte et de revision, transaction de deltas existante. `frontend/remote_grid.html`: liste de choix paginee, saisie des dates, budget et roles/types, affichage des liens. Les 115 formulaires standards restent consultables, six seulement sont modifiables dans cette grille. Maximum 100 lignes par transaction et 30 000 candidats par recherche de references. Le serveur lit encore l'instantane complet sous verrou, mais le navigateur ne le telecharge pas. En cas de conflit, actualiser et rapprocher les modifications avant resoumission. Pas de rebasage automatique.

## Recette ciblee

```sh
python -m tools.verify_release
python run_recipe.py --only test_remote_grid_typed_v4rc22.py --only test_remote_grid_v4rc22.py --only test_records.py --only test_entry_controls.py --only test_write_access_rc5.py --only test_read_access_rc6.py --only test_grid_reconciliation_v4rc22.py --only test_cloud7_architecture.py --only test_final_reception_v4rc20.py --jobs 4 --report ../saisie-typee-api.json
python run_recipe.py --browser-only --only smoke_remote_grid_typed_v4rc22.py --only smoke_remote_grid_v4rc22.py --report ../saisie-typee-ui.json
```

Les tests utilisent des donnees synthetiques et SQLite. Chromium utilise le vrai backend via FastAPI TestClient, avec transport simule; ni la connexion reseau, ni Neon, ni PostgreSQL physique ne sont verifies par ces tests. La recette exhaustive et les preuves sur le manifeste exact restent obligatoires.

## Neon et suite

Les 49 fichiers du repertoire `database` restent identiques. Les lots SQL Structure et Controle Preferences deja livres restent inchanges. Ne pas creer une vingtieme table pilote ou ecrire dans `configuration.form_preference` avec des IDs inventes. Le diagnostic Neon et la correspondance explicite des utilisateurs/societes/formulaires sont des preconditions du raccordement des preferences normalisees. Les autres formulaires transactionnels restent a raccorder via leurs services specialises, puis migration complete des identites, historiques, documents et validations, recette PostgreSQL, securite, performances et integrations. Voir `docs/V4_RC22_PRODUCTION_GATES.md`.
