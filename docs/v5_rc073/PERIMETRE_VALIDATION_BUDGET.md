# DIAVIFIN V5.0 — Décision de périmètre de validation

Décision utilisateur du 11 décembre 2026. Cette note réoriente la suite de la conception ; elle ne vaut ni validation fonctionnelle ni autorisation de mise en production.

## Périmètre immédiat

- Concentrer la conception et la future validation métier sur la budgétisation.
- Prévoir la validation métier de la budgétisation à la fin de sa conception, et non multiplier les recettes d'approbation pendant le développement de chaque composant.
- Poursuivre la conception, les relations SQL, les fonctions et les interfaces des autres modules sans ajouter de nouveaux circuits de validation métier dédiés à ce stade. Leur recette fonctionnelle complète sera planifiée ultérieurement.
- Conserver les développements, migrations proposées et tests existants. Ne pas supprimer ni désactiver les garanties existantes d'intégrité référentielle, d'équilibre comptable, de sécurité, de contrôle d'accès, d'audit ou d'isolation des sociétés.
- Laisser les prototypes non activés hors production. Ne pas modifier les bases Neon ni des données réelles au titre de cette décision.

## Réutilisation de la budgétisation existante

Les fichiers de référence actuels sont :
- frontend/catalog.json : formulaires planning.scenario et planning.budget_line ;
- backend/analytic_budget.py : comparatif analytique budget/réalisé, modes travail et approuvé ;
- backend/budget_projection.py : projection de recette du budget ;
- backend/normalized_budget_actual.py : comparatif relationnel mensuel CGNC/MAD ;
- backend/normalized_fpa.py et backend/fpa_review.py : scénarios et prévisions ;
- database/migrations/024_budget_grain_RC321E.sql : grain budgétaire unique, axes nuls inclus.

Ne pas dupliquer ces registres. Le grain existant est société, scénario/version, période, compte, projet, centre de coûts et type de plan (budget ou forecast).

## Conception à finaliser avant la validation budgétaire

1. Référentiels : société, exercice, périodes, projets, centres de coûts, comptes et hypothèses.
2. Préparation et saisie : budget initial, ventilation mensuelle, produits et charges, investissement et financement, trésorerie et données prévisionnelles.
3. Consolidation : synthèses par société/projet/centre/compte, cohérence des horizons et des montants, distinction entre valeurs absentes et zéros.
4. Comparaison : budget de travail, budget de référence approuvé, révisions/forecasts, réalisé comptable, écarts absolus et relatifs.
5. Présentation : tableaux, formulaires, graphiques et exports en réutilisant les moteurs existants.
6. Validation métier finale du module : proposition à confirmer de valider une version budgétaire complète, plutôt que chaque ligne séparément. Prévoir auteur, responsable habilité, décision, motif, date et historique ; conserver le budget de référence et distinguer ses révisions. Aucune approbation automatique.

## Limites et prochaine décision

Cette note ne modifie aucun comportement du serveur ni aucun droit d'accès. Elle n'approuve aucun budget et ne désactive aucun contrôle existant. Les choix détaillés (granularité de validation, acteurs, politique de révision et règle de retour en brouillon) restent à confirmer avant l'implémentation du circuit final. Les tests techniques indispensables ne sont pas assimilés à une recette fonctionnelle exhaustive de tous les modules.

Priorité de travail : finaliser la conception de la budgétisation, puis effectuer sa validation métier de bout en bout ; reprendre ensuite la conception des autres modules selon ce périmètre.
