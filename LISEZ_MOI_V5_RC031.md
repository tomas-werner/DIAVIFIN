# DIAVIFIN V5.0 RC03.1 — Coût de revient et ventilation analytique

Livraison cumulative à partir de RC03. Aucun fichier métier historique supprimé ou remplacé ; manifeste actualisé. Le nouveau moteur calcule un coût analytique **sélectionné**, non certifié, à partir de lignes validées et de règles explicites, par projet, catégorie, compte et centre de coûts. Ventilation au centime par projet, par bien, au m² ou en unités équivalentes. Les acquisitions directes sont contrôlées et les mouvements de stocks/transferts non retenus sont visibles pour revue. Aucun montant de marché, facture ou règlement n'est ajouté au coût du grand livre.

- Code : `backend/normalized_cost_price.py`
- Recette : `tests/test_normalized_cost_price_rc031.py`
- Restitution HTML : `tools/v5_cost_price_view.py`, `docs/v5_rc031/COUT_REVIENT_FICTIF.html`
- Kit : `integrations/neutral/v5_rc031_cost_price/`
- Rapport : `docs/v5_rc031/RECETTE_LOCALE.json`

Aucune migration officielle, aucun déploiement GitHub/Neon, aucune autorisation de production. Les interfaces authentifiées restent à raccorder. Voir la notice du kit pour les règles et limites exactes.
