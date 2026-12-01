# DIAVIFIN V3.0 RC31.2 — Cohérence SQL, backend et frontend

**Candidat de recette — NO-GO production.** Cette livraison traite la deuxième étape de l'unification SQL, sans remplacer le registre pilote canonique. Les données privées MPI ne doivent pas être diffusées.

## Essayer la version

- `DIAVIFIN.html` : démonstration autonome sans données MPI.
- `DIAVIFIN_MPI.html` : version privée avec l'historique, uniquement dans l'archive privée. Les écrans serveur ne fonctionnent pas comme de simples fichiers HTML.
- En environnement collaboratif de recette, ouvrir la page `/workspace/<id>/normalized`, puis **Vérifier les deux passerelles**. Le contrôleur voit la révision, l'empreinte, les comptes de lignes, les totaux débit/crédit, la couverture et les exclusions. Aucune publication SQL depuis l'interface.

## Vérifier l'architecture

Depuis la racine du projet, après installation des dépendances de recette :

```bash
python tools/audit_rc312.py --output /chemin/prive/audit.json
python tests/test_unified_projection_rc312.py
python tests/smoke_unified_projection_rc312.py
python run_recipe.py --browser --report /chemin/prive/recette.json
```

L'option `--private-mpi` sur l'audit ou la recette n'est autorisée que sur un poste privé contenant les fichiers MPI. Les rapports exportés ne contiennent pas le contenu financier MPI.

## Recette réelle PostgreSQL

```bash
python tools/recipe_postgres_rc301.py --execute --profile unified --report /chemin/prive/postgres.json
```

Nécessite PostgreSQL 16 via Docker local, `psql`, Python avec `psycopg`, Node, et les prérequis documentés dans RC30.1. Le profil crée sa propre base jetable, installe les migrations jusqu'à 022, génère un jeu fictif via l'API du pilote SQLite, vérifie une annulation complète puis une publication commune. Il exécute ensuite `database/RC312_unified_audit.sql` en lecture seule. Ne jamais donner un DSN réel à cette recette. Ici, 0/13 profils PostgreSQL réels ont été exécutés, faute de prérequis.

## Fichiers essentiels

- `backend/unified_projection.py` : préparation commune, publication opérateur synthétique, réconciliation des identifiants et API de diagnostic.
- `frontend/normalized.html` : intégration du diagnostic dans Projection SQL.
- `tools/audit_rc312.py` : audit statique inter-couches.
- `database/RC312_unified_audit.sql` : contrôle de la cohérence SQL de la copie combinée (pas de nouvelle migration).
- `docs/V30_RC312_RELEASE.md` : architecture détaillée, limites, résultats et plan correctif.
- `docs/AUDIT_RC312.json`, `docs/TEST_RESULTS_RC312.json`, `docs/POSTGRES_STATUS_RC312.json`, `docs/RC312_ECARTS.json` : éléments de preuve.

Les 26 tables métier/référentiels candidates et les deux tables de données du journal projeté ne constituent pas une migration complète des 147 tables. Les deux lecteurs SQL historiques restent distincts et ne sont pas étendus aux nouveaux référentiels. Le registre pilote est toujours la source applicative. Aucun envoi vers Sage ou Avialux, aucun posting officiel, aucune bascule de production.
