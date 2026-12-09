# DIAVIFIN V5.0 Alpha — import de plan et couverture du calendrier

NO-GO. Le service `backend/normalized_chart_batch.py` reprend le format CSV du registre pilote et utilise les fonctions `cloud4.acctsetup_list`, `cloud4.acctsetup_create` et `cloud4.acctsetup_calendar` du lot Socle comptable. Il n'ajoute ni table, ni fonction SQL, ni droit. Il fonctionne uniquement avec une connexion individuelle habilitée Cloud4 et une base synthétique isolée; aucune route HTTP, aucun raccordement de production.

## Import additif
- Fichier UTF-8 (BOM accepté), séparateur point-virgule, en-tête `code;name;nature;expected_side;parent_code`. Maximum 300 comptes par lot, 3 000 comptes visibles cumulés, 512 000 octets.
- Les codes numériques sont des chaînes; parent explicite, préfixe strict, ordre parent-enfant. Un nouveau compte court doit avoir au moins un enfant explicite dans le lot. Pas de nettoyage automatique des champs, de déduction de parent ou de classification réglementaire.
- Prévisualisation: création, correspondance exacte ou conflit; empreinte du fichier, source documentaire déclarée, empreinte du périmètre et de l'inventaire visible. Le lot entier est bloqué si une divergence existe. Une prévisualisation ne voit pas les brouillons d'autres utilisateurs ni les comptes supprimés; une collision masquée est rejetée par PostgreSQL et annule le lot.
- Enregistrement: recompute l'aperçu dans une transaction SERIALIZABLE, compare l'empreinte approuvée, crée uniquement des comptes inactifs en brouillon via le service restreint existant, relit les comptes et leurs relations avant commit. Le contrôle de version et l'audit restent ceux du socle existant. En cas d'échec ou de coupure, inspecter l'inventaire puis refaire la prévisualisation. Aucun retry automatique. Une nouvelle exécution sans création est refusée.
- Le résultat JSON est un justificatif local de recette et doit être conservé hors dépôt public. La référence documentaire n'est pas une pièce justificative enregistrée dans la base; le source_type reste manual et source_document_id reste NULL. Aucun compte de production n'est activé; l'import officiel CGNC reste soumis à validation par la comptabilité.

## Calendrier
Le diagnostic en lecture seule compte les jours non couverts, jours couverts par plusieurs périodes du même type et intervalles précis. Les périodes mensuelles et annuelles sont examinées séparément. La couverture inclut les périodes closes; elle ne prouve pas qu'un jour est ouvert à la saisie. Les dates bissextiles et les périodes hors bornes sont prises en compte. Aucun calendrier n'est modifié.

## Commandes de recette
Le fichier `integrations/neutral/v5_chart_batch/01_PLAN_FICTIF.csv` est volontairement fictif, pas le CGNC officiel.

```sh
python -m backend.normalized_chart_batch --recipe-only check-csv --csv integrations/neutral/v5_chart_batch/01_PLAN_FICTIF.csv
python -m backend.normalized_chart_batch --recipe-only preview --company ID_RECETTE --csv integrations/neutral/v5_chart_batch/01_PLAN_FICTIF.csv --source-reference 'Document fictif de recette'
python -m backend.normalized_chart_batch --recipe-only commit --company ID_RECETTE --csv integrations/neutral/v5_chart_batch/01_PLAN_FICTIF.csv --source-reference 'Document fictif de recette' --preview-sha256 EMPREINTE_APPROUVEE
python -m backend.normalized_chart_batch --recipe-only calendar --company ID_RECETTE --fiscal-year ID_EXERCICE_RECETTE --period-type month
```

Remplacer les identifiants fictifs. L'action check-csv ne se connecte à aucune base; preview, commit et calendar utilisent la configuration Cloud4 de recette existante. Ne pas utiliser une base Neon de production.

Tests locaux: `python tests/test_normalized_chart_batch_v5alpha.py`. Le test physique est intégré à `tests/test_normalized_accounting_setup_v5alpha.py --postgres` via le profil `cloud-journal` (`python -m tools.recipe_postgres_rc301 --execute --profile cloud-journal`). Il vérifie notamment aperçu périmé, collision masquée, rollback, journal d'audit et trous de couverture. Il reste à exécuter sur PostgreSQL réel. Le plan CGNC officiel, son approbation, l'activation des comptes, la génération contrôlée des périodes et la migration définitive restent à réaliser.
