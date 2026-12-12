# DIAVIFIN V5 - Import budgétaire mensuel (patch de recette local)

Base : commit 44f838c1cccae18c774dcb7dfe37bd2a3099d43a. Ne pas appliquer aveuglément à un autre commit. Les cinq fichiers du dossier sont des modifications complètes à intégrer sur cette base. Aucune donnée MPI dans ce patch. Aucune migration SQL et aucun déploiement.

## Précontrôle hors ligne
`python -m tools.budget_monthly_workbook CLASSEUR.xlsx --report controle.json`

Une feuille Budget au format consolidé est attendue. Les cellules calculées ne sont pas utilisées. Codes comptes de classes 6/7 à dix chiffres, projet, centre, preuve, débit et crédit explicites. Zéro explicite distinct du vide. Les formules dans les champs d'entrée sont refusées. Ce parcours ne certifie pas l'exhaustivité du budget.

Pour un scénario renseigné, avec son identifiant et sa révision réellement lus dans le constructeur budgétaire, ajouter `--scenario NOM --scenario-id ID --revision REV --plan-type budget --confirm-mad --payload lot.json`. Choisir forecast le cas échéant. Un exercice par lot. Les fichiers de sortie doivent être nouveaux. Ne pas diffuser le lot ni le rapport privé.

## API de recette
POST /api/collab/workspaces/{wid}/budget-builder/monthly-preview : corps du lot JSON, session autorisée et en-tête X-DIAVIFIN-Request: workspace. Vérifier les lignes, conflits et totaux retournés. POST /api/collab/workspaces/{wid}/budget-builder/monthly-create-drafts : même lot et digest retourné par la prévisualisation. Une révision obsolète, une modification du lot, une référence invalide ou un doublon bloque l'enregistrement. Les permissions natives restent applicables. Aucun budget approuvé, aucune écriture comptable générée. Le montant natif est débit moins crédit. L'interface graphique dédiée n'est pas ajoutée dans ce patch.

## Recette réalisée localement
- 30 contrôles HTTP sur SQLite temporaire (données synthétiques).
- 8 tests unitaires de précontrôle du classeur.
- Suites complètes GitHub et PostgreSQL à relancer après intégration du patch. Le commit de référence main n'a pas été modifié.

Commandes de recette :
`python tests/test_budget_monthly_import_v5.py`
`python -m unittest discover -s tests -p test_budget_monthly_workbook_v5.py`
Exécuter sur une installation isolée de recette, jamais sur une base métier.
