# DIAVIFIN V5.0 RC03.3 — Stocks, encours et marge analytique

Livraison cumulative à partir de RC03.2. Ajout du moteur local de valorisation conditionnelle des biens immobiliers, rapprochement des factures et avoirs approuvés, calcul du coût des biens vendus et séparation des encours, stocks achevés, dépréciations simulées et produits non rapprochés.

- Code : `backend/normalized_inventory_margin.py`
- Tests : `tests/test_normalized_inventory_margin_rc033.py`
- Restitution : `tools/v5_inventory_margin_view.py`, `docs/v5_rc033/STOCKS_MARGE_FICTIFS.html`
- Kit : `integrations/neutral/v5_rc033_inventory_margin/`
- Rapport : `docs/v5_rc033/RECETTE_LOCALE.json`

La méthode reste un calcul analytique conditionnel (pas une valorisation comptable certifiée). Les données fictives et la recette sont isolées. Les 162 tables et 778 relations du modèle de référence restent inchangées. Aucun déploiement ni autorisation de production. Voir la notice du kit pour les limites.
