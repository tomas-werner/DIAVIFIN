# DIAVIFIN V5.0 RC04.3 — Poste de travail contrôle de gestion

## Accès
Démarrer le serveur pilote selon les instructions existantes. Depuis le dossier collaboratif ou le centre des formulaires, ouvrir **V5 — Poste de travail contrôle de gestion**. L'accès exige une consultation intégrale du dossier. Les lecteurs filtrés utilisent leur registre de lecture autorisé.

## Périmètre
- `GET /api/collab/workspaces/{wid}/management-center` : options et compteurs documentaires (projets, centres de coûts, marchés, décomptes, biens et lignes budgétaires). Tous exercices et statuts actifs ; aucune somme des marchés ni décomptes. Les liens vers le registre distant reprennent l'exercice choisi.
- Comparatif facultatif sur `scenario_id`, `period_id`, `plan_type`, `budget_scope`, `revision`. Les filtres sont explicites, et la révision doit correspondre au dossier courant. Par défaut : budget approuvé. Le mode travail doit être choisi volontairement.
- Réutilisation de `analytic_budget.report` : classes 6/7, MAD, journal contrôlé approuvé, grain exact compte/projet/centre de coûts. Agrégation des seuls postes disposant simultanément d'un budget et d'un réalisé. Convention débit moins crédit, écart positif défavorable. Les postes non comparables sont comptés et restent séparés ; un agrégat sans poste comparable vaut `null`. Le comparatif n'est pas un CPC certifié.
- Six fenêtres métier historiques et six liens vers les registres. Le lien du comparatif détaillé préremplit le scénario, la période, le type de plan et le périmètre ; il ne déclenche pas automatiquement le calcul. L'écran détaillé utilise la révision courante et nécessite un nouveau calcul.
- Pas de nouveau CRUD ni de migration SQL. Le kit RC03.4 est inchangé. Pas de nouvelle connexion aux moteurs normalisés V5 de coût de revient, prévision ou stocks/marges. Les montants documentaires ne sont pas des engagements certifiés ; les bases HT/TTC et la nature périodique/cumulative des décomptes restent à définir. Aucun montant fictif intégré au poste authentifié.

## Recette
Exécuter `python tests/test_management_center_rc043.py` et `python tests/smoke_management_center_rc043.py` (Playwright, Chromium). Le rapport `docs/v5_rc04_3/RECETTE_LOCALE.json` recense les tests exécutés. Données synthétiques, SQLite local, transport TestClient dans Chromium, et non une recette réseau réelle. Aucun déploiement GitHub/Neon ni validation de production.
