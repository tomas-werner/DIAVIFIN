# RC23 — Résultats de vérification

- `python tools/prepare_mpi_rc23.py` : PASS, 4 fichiers CP850, 10 380 lignes, 109 comptes, 238 pièces absentes, 0 erreur de parsing, 0 écart total débit/crédit, 0 solde cumulé discordant, 0 doublon exact.
- `node --check frontend/rc23_accounting.js` : PASS.
- `python tests/smoke_mpi_rc23.py` : PASS, Chromium via chargement en mémoire, calculs Bilan/CPC sans écart arithmétique, filtres, exports CSV, rejet d'une écriture déséquilibrée, équilibrage, brouillon modifiable/supprimable, mobile. Le navigateur de recette bloque la navigation fichier et URL ; la persistance IndexedDB après rechargement sur un vrai domaine ou fichier n'a pas été vérifiée. Le fallback mémoire est explicite.
- `python tests/test_mpi_server_rc23.py` : PASS, import par API authentifiée dans un nouveau dossier isolé SQLite, 4 imports/10 380 lignes/109 comptes, 0 écriture historique postée.
- `python tests/test_accounting_ledger_rc22.py` : PASS, transactions, partie double, approbation par rôle distinct, contrepassation, clôture, droits et export.
- Le socle SQL RC22 est inchangé ; PostgreSQL réel et recette de production non exécutés. Aucun lien public déployé.
