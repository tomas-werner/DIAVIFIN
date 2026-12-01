# RC32.5A — Livraison locale

Nouveau service `backend/access_matrix.py`, nouvelle interface `frontend/access_matrix.html`. Extension rétrocompatible des politiques de lecture `backend/read_access.py` et de la vérification de restauration `backend/restore_copy.py`. Routes administratives protégées, aucune migration DDL. Les scripts `tests/test_access_matrix_rc325a.py` et `tests/smoke_access_matrix_rc325a.py` utilisent des données fictives et des bases jetables. Voir `LISEZ_MOI_RC325A.md` pour le contrat de portée, les avertissements et le mode d'emploi.

Recette ciblée : 19/19 scripts, dont cinq parcours Chromium, plus audit statique complet. PostgreSQL 0/47 profils exécutés. 16 écarts ouverts. Aucun déploiement autorisé.
