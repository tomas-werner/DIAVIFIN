# DIAVIFIN V5.0 RC04 — Centre des formulaires

Livraison cumulative de RC03.4. Le centre est accessible après connexion depuis `/collaboration`, puis sélection du dossier et du lien « V5 — Centre des formulaires et fenêtres ». La route dédiée est `/workspace/{workspace_id}/form-center`. Le catalogue est alimenté par `/api/collab/workspaces/{wid}/form-center`.

## Périmètre
- 115 formulaires standard, 1 645 champs de référence RC02.2 ; les formulaires et champs personnalisés du dossier peuvent également apparaître. Les correspondances SQL sont documentaires, non une lecture de Neon.
- Recherche par nom, code, champ, famille, filtrage des droits de saisie et des métadonnées manquantes, choix d'exercice.
- Liens profonds vers le registre distant existant et navigation vers des fenêtres spécialisées historiques (42 formulaires). Ces liens ne constituent pas une recette métier des 42 fenêtres.
- L'éditeur disposant des droits peut créer/modifier les brouillons des six formulaires de référence du registre distant. Les permissions sont calculées par `remote_grid.schema`, jamais déduites des métadonnées SQL. Les routes de destination revérifient elles-mêmes les autorisations et les données.
- Les utilisateurs en lecture filtrée restent dans leur registre filtré existant. Accès non authentifié ou hors dossier rejeté. Pas de nouvelle écriture SQL normalisée, de stockage ni de migration.

## Recette
`python tests/test_form_center_rc04.py` et `python tests/smoke_form_center_rc04.py` depuis la racine. La recette Chromium utilise un transport FastAPI de test en mémoire, des données synthétiques et une base SQLite temporaire. Elle suit les liens en chargeant les pages renvoyées par FastAPI ; ce n'est pas une recette de déploiement HTTP/TLS réel. Les tests de régression sélectionnés figurent dans `docs/v5_rc04/RECETTE_LOCALE.json`.

## Limites et suite
Le registre pilote reste maître. Les moteurs de calcul normalisés RC02/RC03 gardent leurs restrictions de recette ; pas de raccordement direct aux fenêtres de production ou à PostgreSQL/Neon. Les 115 formulaires ne sont pas certifiés de bout en bout. Les 8 définitions et 52 champs de métadonnées SQL restent à contrôler/régulariser sur la cible. Le kit SQL RC03.4 est inchangé. Les actions métier de la comptabilité, des finances et du contrôle de gestion doivent être raccordées au moyen d'adaptateurs explicites et testées sur une cible de recette avec autorisations. Aucune mise en production autorisée.
