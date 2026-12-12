# DIAVIFIN RC07.2 — recette intégrée budget/réalisé

Patch cumulatif local sur la référence Git 44f838c1cccae18c774dcb7dfe37bd2a3099d43a. Il reprend le moteur d'import mensuel exact et ajoute le test `tests/test_budget_actual_after_approval_v5.py` au lanceur de recette. Aucun contenu MPI, secret, accès réseau ou changement SQL distant n'est inclus.

## Exécution
Sur une copie du candidat exact, vérifier les empreintes des fichiers du patch, appliquer les fichiers aux chemins correspondants, puis lancer `python tests/test_budget_monthly_import_v5.py`, `python -m unittest -v tests.test_budget_monthly_workbook_v5` et `python tests/test_budget_actual_after_approval_v5.py` dans l'environnement de recette, sans .env de production. Les trois suites ont été rejouées avec bases SQLite temporaires, variables cloud désactivées et environnement filtré. Les 30 contrôles HTTP mensuels, 8 tests du classeur et 25 contrôles du parcours après approbation ont réussi. Ce n'est pas une nouvelle réception complète GitHub ni une recette PostgreSQL du patch.

## Résultat
Le scénario budgétaire et ses lignes approuvées, ainsi que le reçu historique d'approbation par trois acteurs, restent identiques après la reprise Sage, la comptabilisation d'une charge manuelle et la clôture d'une période. Le comparatif conserve séparément les montants sans axes. La clôture, le contrôle d'équilibre, la provenance et les permissions restent applicables.

## Deux évolutions à concevoir avant exploitation continue
1. Import incrémental : conserver le lot brut et une identité stable de chaque écriture et ligne source. Rapprocher les mouvements existants (manuels inclus), distinguer nouveaux/identiques/modifiés/ambigus, traiter les corrections par le circuit comptable. Le format historique 9 colonnes n'apporte pas de clé unique suffisante. Le garde d'intersection du journal reste actif; ne pas le supprimer pour autoriser un cumul Sage réimporté.
2. Ventilation analytique : conserver la provenance Sage immuable. Prévoir un registre d'affectations versionnées, par ligne comptable contrôlée, avec projet, centre, montants débit/crédit, référence de justificatif, autorisation et preuve de conservation. Une affectation ne crée ni nouvelle charge ni nouvelle écriture. Le comparatif devra consommer une seule version approuvée et conserver tout reliquat non affecté. Les allocations par défaut ne doivent pas être déduites du budget. Le présent patch ne met pas encore en oeuvre ce registre ni le parcours d'import incrémental.

Interface graphique d'import mensuel et réception complète du patch encore nécessaires. Le dépôt GitHub main est conservé sur la référence précédente; aucune autorisation de production.
