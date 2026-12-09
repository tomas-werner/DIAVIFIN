# V5.0 RC02 — pré-audit SQL, 8 décembre 2026

Cette livraison additive reprend exactement les fichiers RC01 et étend le diagnostic de 150 à 162 tables (2507 colonnes, 778 relations, 365 formes de clés uniques). Elle ne remplace ni les migrations historiques ni le registre Excel. Le manifeste SHA-256 est régénéré pour inclure les nouveaux fichiers. Le build applicatif reste 4.0-rc22.

| Étape RC02 | Statut |
|---|---|
| Diagnostiquer la branche Neon de recette | Diagnostic préparé, exécution Neon non effectuée |
| Contrôler tables et colonnes | Inventaire statique et générateur vérifiés ; comparaison physique non effectuée |
| Vérifier contraintes et relations | Contrôles statiques effectués ; recette PostgreSQL non effectuée |
| Installer et contrôler le correctif des métadonnées | Simulation locale RC01 vérifiée ; installation PostgreSQL non effectuée |

Aucune des quatre étapes RC02 n'est déclarée terminée : 4/41 étapes validées selon le suivi RC01. Les 47 critères de réception historiques restent en vigueur.

## Fichiers et commandes

- `integrations/neutral/v5_rc02_audit/` : scripts de lecture seule, référence JSON et guide d'utilisation.
- `tools/v5_rc02_audit.py` : régénération déterministe vers un répertoire externe.
- `tests/test_v5_rc02_audit.py` : tests statiques et invariants de conservation du référentiel.
- `docs/rc02/POSTGRES_STATUS.json` : résultat du lanceur de recette physique : bloqué avant connexion (Docker, psql, psycopg indisponibles).

Depuis la racine du projet, après installation des dépendances de recette :

```sh
python tools/verify_release.py
python tests/test_v5_rc02_audit.py
python tests/test_patrimoine_v5rc01.py
python -m tools.v5_rc02_audit --output /tmp/diavifin-rc02-audit
```

Sur un poste de test autorisé équipé de Docker, psql et psycopg, la recette PostgreSQL synthétique se lance avec :

```sh
python -m tools.recipe_postgres_rc301 --execute --profile cloud-journal --report /tmp/diavifin-rc02-physical.json
```

Cette commande ne vise pas Neon, elle utilise un cluster local jetable. Vérifier la configuration et les prérequis, conserver le rapport, traiter les écarts. Aucun GO automatique. Sur Neon, utiliser les diagnostics en lecture seule, selon le guide du kit et uniquement avec le DBA.
