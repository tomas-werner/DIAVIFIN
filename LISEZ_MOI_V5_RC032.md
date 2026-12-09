# DIAVIFIN V5.0 RC03.2 — Coût à terminaison et rentabilité

Livraison cumulative à partir de RC03.1. Nouveau moteur de simulation conditionnelle du coût à terminaison, du reste à engager hors marchés recensés, des recettes et des marges prévisionnelles par projet et unité. Les coûts futurs sont des hypothèses incrémentales explicites; les factures, règlements et décomptes restent distincts des coûts comptables. Les hypothèses inconnues ne deviennent pas des zéros.

- Code: `backend/normalized_project_forecast.py`
- Recette: `tests/test_normalized_project_forecast_rc032.py`
- Restitution: `tools/v5_project_forecast_view.py`, `docs/v5_rc032/PREVISION_FICTIVE.html`
- Kit: `integrations/neutral/v5_rc032_project_forecast/`
- Rapport: `docs/v5_rc032/RECETTE_LOCALE.json`

Aucune migration officielle, aucun déploiement GitHub/Neon, aucune autorisation de production. Les hypothèses ne sont pas persistées, la marge réelle et la valorisation des stocks restent à traiter. Le modèle SQL officiel reste inchangé. Voir la notice du kit pour les limites exactes.
