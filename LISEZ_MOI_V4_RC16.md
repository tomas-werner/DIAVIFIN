# DIAVIFIN V4.0 RC16 — Suivi des alimentations et couverture SQL

Candidat de recette, NO-GO production. Le registre pilote de 19 tables reste la source opérationnelle ; aucune écriture normalisée nouvelle, aucune migration destructrice, aucun changement des secrets.

## Utilisation

Depuis un dossier collaboratif, ouvrir le Centre des importations. La section « 05 · Suivi des alimentations et couverture SQL » se recharge après chaque import du centre. Le bouton Actualiser relit le registre et les reçus de la révision courante. L'inventaire couvre tous les exercices du dossier ; le lien d'un formulaire ouvre l'exercice actuellement sélectionné dans le centre (ou le choix par défaut du dossier). Filtrer par formulaire alimenté, lié ou hors projection. Le JSON exporté est la page affichée des lots, avec l'inventaire complet des 115 formulaires. Utiliser les pages suivantes pour les autres lots ; la révision doit rester identique. Un échec masque les anciennes données du contrôle.

## Preuves et limites

- Le centre CSV/XLSX/PDF conserve les identifiants créés dans ses reçus. Les événements SQL de création sont relus par lots, contrôlés par empreinte, acteur, type et révision. Une approbation sans modification de contenu est distincte d'une modification des valeurs. Un archivage est un statut de présence séparé. Si la preuve historique initiale manque (reprise ancienne par exemple), l'état reste « historique non disponible ». Les preuves divergentes bloquent la consultation du suivi.
- Les reçus Sage relient explicitement balance, comptes, journaux et écritures. La reprise détaillée ne compte pas une seconde fois la balance d'origine. Les références comptes/journaux peuvent être préexistantes ; le nombre de liens n'est donc pas le nombre de créations. Le journal détaillé est contrôlé par son manifeste existant. Ce suivi ne certifie pas la fraîcheur des montants de la balance ; utiliser le reçu Sage pour les contrôles détaillés.
- Les sorties de génération d'états sont vérifiées par empreintes. La fraîcheur des sources doit être vérifiée par le module États financiers / Analyse financière. Pas de calcul fiscal ni publication officielle induits.
- Les 115 formulaires du catalogue ont une cible SQL déclarée. 33 disposent d'un parcours candidat de projection conditionnel, 2 sont limités au sous-ensemble du journal approuvé, 80 restent en conservation seule. Cela ne prouve ni l'éligibilité des données, ni une migration exhaustive. Les formulaires personnalisés portant des données sont comptés séparément. Les importateurs historiques autres que le centre, Sage et le générateur d'états ne sont pas tous suivis par cette vue ; une ligne sans lien n'est pas nécessairement manuelle.
- La route est réservée aux membres du dossier possédant le droit de lecture complète. La lecture utilise le contrôle d'intégrité et la sérialisation existants ; aucune écriture métier ou validation automatique n'est effectuée. L'index historique peut être initialisé par le mécanisme de reprise existant.

## Architecture

`backend/import_center.py` (preuve événement de création) -> `backend/import_followup.py` (inventaire et synthèse des reçus) -> `GET /api/collab/workspaces/{wid}/import-center/followup` -> `frontend/import_center.html` (suivi et liens) -> `frontend/shared.js` (navigation vers les formulaires déclarés).

Paramètres optionnels `offset`, `limit` (1–100), `expected_revision`. Les modèles .env RC15 restent compatibles. Aucun identifiant réel inclus. Les schémas et contraintes SQL n'ont pas changé.

## Recette

`python tests/test_import_followup_v4rc16.py` : dossier synthétique avec 44 lignes, 19 formulaires alimentés, 33 liens distincts, 15 créations vérifiées, transitions des factures, modification puis archivage d'un tiers, altération/absence d'événement historique, droits filtrés, révision périmée ; reprise Sage + 43 rubriques générées sans double balance.

`python tests/smoke_import_followup_v4rc16.py` : Chromium avec transport API en processus, filtres, lien direct balance, écran mobile et masquage d'un rapport indisponible.

`python tools/audit_cloud7.py --output /chemin/prive/audit-rc16.json` : audit statique du SQL et des cibles de formulaire, aucune connexion PostgreSQL.

Restent : couverture des 80 formulaires sans parcours de projection, champs/états encore exclus dans les 35 candidats, recette PostgreSQL (51 profils), tests des services réels Neon/Cloudinary, connecteur natif Sage, validation Power BI et réception métier. Cette étape améliore l'observabilité des alimentations ; elle n'automatise pas tous les formulaires.
