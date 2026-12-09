# DIAVIFIN V5.0 RC05.4 — Adaptateur PostgreSQL normalisé (lot initial)

**NO-GO production.** Nouveau raccordement de lecture fonctionnelle hors HTTP, réservé à la base locale jetable `diavifin_test_normalized_cloud4`. Aucun changement des tables métier, ni des fonctions historiques, ni du `.env`, ni de Neon. Les moteurs budgétaires et FP&A normalisés restent protégés par leurs garde-fous historiques.

## Développement

- `backend/normalized_pg_adapter.py` : trois fonctions SQL fixes de journal/balance, balance âgée et rapprochement bancaire dans une seule transaction REPEATABLE READ. Aucun SQL libre. Contrôle du serveur, rôle dédié, droits effectifs, accès directs, appartenance et absence de tables pilotes. Contrôle métier par les fonctions historiques à partir de `session_user` et de la société demandée.
- `integrations/neutral/v5_rc054_adapter/01_ROLE_RECETTE.sql` : rôle NOLOGIN avec USAGE du schéma Cloud4 et EXECUTE des trois fonctions seulement. Aucune migration des tables ni politique RLS nouvelle. Installation locale uniquement. Le client refuse les accès privilégiés ou supplémentaires.
- Les fonctions historiques utilisent FOR SHARE; une transaction SQL READ ONLY ne convient pas. La transaction conserve donc les verrous, reste en READ WRITE au sens PostgreSQL, et est systématiquement annulée (ROLLBACK). Le rôle n'a pas de droits directs applicatifs sur les tables; aucune fonction de mutation n'est appelée. Ne pas confondre ce modèle de recette avec un audit exhaustif de sécurité.
- Le rapprochement compare identités, dates, montants exacts en centimes, soldes, lignes du grand livre et sous-rapports. Un écart bancaire nul ne clôt pas les mouvements non rapprochés. Les comptes auxiliaires et bancaires absents des rapports ne sont pas déclarés exhaustivement vérifiés. Les reports bancaires inter-exercices sont refusés par cette première intégration.
- `tests/test_normalized_pg_adapter_rc054.py` : référence indépendante calculée avec SQLite en mémoire (centimes entiers), scénarios d'erreurs, transport et droits PostgreSQL simulés. La recette `--postgres` crée ses propres données fictives et compare les rapports physiquement lus à la référence indépendante, lorsque le cluster local est disponible. Elle est intégrée au profil `cloud-journal` du lanceur historique, qui inclut aussi les recettes physiques de lettrage, banque et contrepassation.

## Recette et limites

Consulter `docs/v5_rc05_4/RECETTE_LOCALE.json` et `REFERENCE_SQLITE.json`. L'environnement ne possède pas le serveur/CLI PostgreSQL, psycopg ni Docker local. La recette physique n'a pas été exécutée. La concordance entre les formats a été testée sur données synthétiques et réponses simulées; elle ne certifie pas PostgreSQL, RLS, Neon ni la production. Le rôle n'a pas été installé. Les nouveaux SQL sont fournis séparément pour recette locale seulement; le kit de diagnostics Neon RC03.4 est inchangé.

## Suite

Terminer la recette PostgreSQL physique, vérifier l'isolation et les contraintes SQL, traiter les reports bancaires inter-exercices et adapter les autres moteurs normalisés (coût de revient, stocks, budget, FP&A et états) sans lever les protections. RC05.5 : interconnexion des fenêtres applicatives. RC06 : migration contrôlée. Aucun GO implicite.
