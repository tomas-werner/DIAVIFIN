# DIAVIFIN V5.0 RC03.4 — FP&A normalisé

Livraison cumulative depuis RC03.3. Raccordement de la projection historique aux hypothèses du modèle normalisé `planning.scenario`, `planning.assumption` et au comparatif budgétaire RC02.9. Trois scénarios, trésorerie, BFR, bilan simplifié, financement, seuil de couverture des charges décaissables, VAN et TRI à horizon fini. Pas de modification de la structure SQL officielle.

- `backend/normalized_fpa.py` : moteur de recette en lecture seule (SQLite mémoire uniquement).
- `tests/test_normalized_fpa_rc034.py` : recette synthétique.
- `tools/v5_fpa_view.py` : restitution statique du rapport fictif.
- `docs/v5_rc034/` : restitution et rapport de tests.
- `integrations/neutral/v5_rc034_fpa/` : diagnostic PostgreSQL de lecture seule, documentation et exemple fictif.

Les prévisions ne remplacent pas le grand livre, ne constituent pas des comptes certifiés et n'impliquent pas de financement garanti. Les hypothèses sont déclaratives; la TVA et les échéanciers de trésorerie détaillés ne sont pas modélisés. Le scénario est autonome, les réalisations comptables sont comparées séparément. Pas de branche Neon testée, ni de publication, ni de nouvelle fenêtre authentifiée. Voir la notice SQL pour les conventions et limites.
