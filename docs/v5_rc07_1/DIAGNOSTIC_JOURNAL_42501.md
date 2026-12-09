# RC07.2 — Diagnostic ciblé du journal PostgreSQL

Date : 2026-12-09. NO-GO production.

## Preuves

Commit b2038219c1b0b6a28178459ffef2674dff9c6160.
Artifact GitHub Actions 16329566700, Cloud8 lot 0 :
- cloud4_client : ProgrammingError / InsufficientPrivilege, SQLSTATE 42501.
- cloud4_direct : ok, SELECT 1 sous le même rôle individuel de recette.
- Échec à l'ouverture du contexte de transaction, backend/cloud_journal.py:137.
- L'authentification directe fonctionne. La requête exacte en cause reste à confirmer.

## Correctif candidat

Le journal utilise JSONB et n'a pas besoin de HSTORE. SQLAlchemy 2.0.50 effectue par défaut une recherche de ce type lors de son initialisation. Désactivation explicite via use_native_hstore=False, sans modifier les GRANT, RLS, conditions de rôle, restrictions de cible, précision Decimal, commandes SQL ou transactions. Si la soumission échoue encore, les sondes directes de métadonnées et HSTORE restent en lecture seule ; seules des catégories et codes autorisés sont enregistrés. L'échec original reste bloquant.

Tests locaux réussis :
- tests/test_cloud_journal_rc325a.py : validation hors ligne, contrat de moteur simulé, refus du rôle superutilisateur et précision MAD.
- tests/test_postgres_orchestrator_rc301.py : orchestrateur simulé, diagnostics filtrés.

Aucun PostgreSQL physique exécuté localement. L'hypothèse HSTORE doit être vérifiée par CI et ne constitue pas un diagnostic certain. Aucune modification Neon ou Cloudinary.

## Patrimoine historique

Le manifeste Alpha original, SHA-256 d2fc87e1152514083bbd4e2602528575322ae2055fb28015c171313253df8083, contient 1306 chemins. Le registre historique reste privé. L'archive RC06.5 contient ces 1306 fichiers : 1293 empreintes Alpha identiques, 13 évolutions. La comparaison des arbres Git 866ca63 (RC06.5) et b203821 (main) relève 15 changements supplémentaires de blobs parmi les chemins de référence, et deux CSV absents du suivi Git mais régénérés par la recette publique. Ne pas remplacer le manifeste ni autoriser globalement les changements : produire une réconciliation exacte et revue avant la recette privée finale.
