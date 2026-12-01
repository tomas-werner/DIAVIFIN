# Recette RC22

- Base : ZIP RC21, vérifié et extrait sans données réelles.
- Nouveau test ciblé test_accounting_ledger_rc22.py : réussi sur SQLite/FastAPI ; partie double, transactions atomiques, contreparties, rôles, contrôle indépendant, périodes clôturées, à-nouveaux, doublons, contrepassation, protection des références et restauration.
- test_business_integration_rc7.py : réussi après distinction des à-nouveaux dans le rapprochement comptable.
- Premier parcours Chromium : réussi sur le transport API TestClient et le HTML autonome. Recette finale en cours de consolidation dans le présent document.
- PostgreSQL réel : non exécuté (serveur et pilote indisponibles). Aucune autorisation de production.
