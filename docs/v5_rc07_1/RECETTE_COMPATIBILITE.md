# RC07.2 — Compatibilité de la recette et diagnostics

Date : 2026-12-09. NO-GO production.

## Constats CI du commit d3c32f4

- Package public : 1562 fichiers et manifeste vérifié (artifact 16328440310).
- PostgreSQL synthétique : sept tâches réussies.
- Audit architecture Cloud7 : 46 erreurs ; 64 routes directes reconnues et 238 opérations OpenAPI. Versions installées automatiquement : FastAPI 0.166.0, Starlette 1.10.0, SQLAlchemy 2.1.10.
- Cloud8 lot 0 : première soumission du journal, ouverture de transaction dans backend/cloud_journal.py:137. Cause précise non établie. Six autres lots réussis.

## Correctifs et preuve locale

Versions de compatibilité disponibles et testées localement : FastAPI 0.128.2, Starlette 0.50.0, Pydantic 2.13.5, SQLAlchemy 2.0.50. Audit statique Cloud7 : 270 routes, 204 routes protégées, 238 opérations OpenAPI, 44 contrôles de chemins workspace, 84 contrôles JS ; zéro erreur. Les versions sont verrouillées temporairement ; revue de sécurité et mise à niveau compatible obligatoires avant production.

Tests locaux réussis :
- tests/test_commissioning_rc20.py (y compris refus anonyme)
- tests/test_postgres_orchestrator_rc301.py (simulations seulement, diagnostics sans secrets)
- tests/test_cloud_journal_rc325a.py (hors ligne seulement)

La sonde directe PostgreSQL n'est exécutée qu'après échec de la première soumission synthétique. Le rapport contient uniquement catégories et SQLSTATE autorisés ; aucun message de driver, DSN ni mot de passe. Le test original reste en échec si sa soumission échoue.

Les 33 dépendances résolues du lockfile npm portent une intégrité et proviennent du registre npm. Suppression du répertoire généré node_modules, sans toucher à package.json ni package-lock.json. npm ci à contrôler sur un environnement disposant du réseau.

Le manifeste Alpha reste inchangé. Dans le ZIP cumulatif RC06.5, 1293 des 1306 fichiers de référence ont l'empreinte Alpha exacte et 13 ont évolué ; aucun fichier de référence manquant dans ce ZIP. Une réconciliation documentée et une recette privée restent nécessaires. Aucune validation PostgreSQL physique locale supplémentaire ni autorisation de production.
