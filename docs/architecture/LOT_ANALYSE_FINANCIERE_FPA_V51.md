# DIAVIFIN V5.1 — Analyse financière et FP&A

Base: e3ade834d68ab23d65d8764cf1d3de692554cb0e. Refactoring incrémental, pas de mise en production.

## Architecture réelle
- financial_analysis/domain/metrics.py : calcul exact des ratios, analyse verticale, couverture des comptes, comparabilité annuelle. La taxonomie RC15 existante est injectée par l'adaptateur ; pas de deuxième source.
- financial_analysis/domain/scoring.py : validation des pondérations/seuils et classification indicative du risque (pas de score calibré).
- financial_analysis/domain/valuation.py : calcul DCF et pont valeur entreprise/capitaux propres ; convention d'arrondi et contexte de précision préservés.
- fpa/domain/projection.py : projection des états, scénarios, trésorerie et FCFF.
- fpa/domain/investment.py : VAN, TRI et délai de récupération (horizon fini).
- Les anciens points d'entrée et routes restent compatibles. Les contrôles d'accès, preuves documentaires, données sources, transactions et exports demeurent dans les adaptateurs existants. Pas de modification SQL ni d'activation réelle.

## Vérification locale
Six suites de non-régression terminées avec code retour 0 : test_financial_analysis_rc291, test_financial_quality_rc324a, test_financial_scoring_rc324c, test_valuation_review_rc324d, test_fpa_review_rc292, test_normalized_fpa_rc034 (70 contrôles). Le diagnostic test_financial_diagnostic_rc324b a imprimé PASS mais son code de sortie n'a pas été collecté avant la limite de temps ; résultat à confirmer par CI. Le nouveau test test_finance_boundaries_v51 a terminé avec succès ; compilation réussie. Reconstruction locale à partir du candidat et vérification des blobs de départ pour les six fichiers métier modifiés. Les preuves ne constituent pas une recette globale du SHA final.

## Reste à réaliser
Autres modules métier, présentation par fonctionnalité, inventaire et archivage contrôlé, source SQL unique, réconciliation Neon, interfaces Sage/BI, recette MPI, tests complets et sécurité, hébergement, décision GO. Aucun transfert de données privées.
