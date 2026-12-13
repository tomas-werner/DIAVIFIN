# DIAVIFIN V5.1 — Commercial, immobilier, contrôle de gestion et reporting

Base : d2fd99d63f67136298af8a90c2b24d41df493ca4. Refactoring incrémental, pas de mise en production.

- commercial/domain/cycle.py : factures, encours, échéances, règlements et affectations ; adaptation des erreurs métier.
- commercial/domain/exact_values.py : valeurs normalisées et empreintes.
- real_estate/domain/register.py : biens, réservations, avances, aides Daam Sakane, notariat et rapprochements ; dépendance commerciale injectée.
- controlling/domain/cost_allocation.py : classification et ventilation exacte en centimes.
- reporting/domain/excel_precision.py : convention existante de précision numérique Excel.
- API, contrôles d'accès, schémas et transactions conservés.

Recette locale du lot précédent : huit scripts ciblés réussis, avec relance du pilote PYTHONPATH=. ; aucune preuve de recette physique PostgreSQL ni de certification métier. Vérification du SHA exact et recette globale restent requises. NO-GO exploitation. Aucun changement de données, services cloud ou main.
