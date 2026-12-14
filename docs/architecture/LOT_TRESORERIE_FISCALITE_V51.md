# DIAVIFIN V5.1 — Trésorerie et fiscalité

Base : a2af4a3e4d1b2cd81047653027915dd1ba5f287b. Refactoring incrémental, pas de mise en production.

- Treasury : règles de validation des relevés, montants, dates et rapprochements indépendantes de FastAPI ; adapter historique HTTP 422.
- Taxation : validation documentaire, taux explicite et sélection unique selon date, code et direction ; adapter historique 422/409. Aucun taux légal ajouté.
- Trois scripts réexécutés localement avec succès : test_bank_transactions.py, test_fiscal_reference_rc323a.py, test_treasury_tax_boundaries_v51.py. Recette complète du SHA final à effectuer.
- Aucun changement des API de production, schémas SQL, données MPI ni main.
