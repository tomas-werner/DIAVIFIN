# DIAVIFIN V3.0 — RC30.1

Candidat de recette, NO-GO production. Lanceur PostgreSQL 16 pour 10 profils isolés, inventaire réel du catalogue SQL et workflow CI. Sur cette machine, PostgreSQL, psql, Docker et psycopg ne sont pas disponibles ; aucun profil PostgreSQL n'a été exécuté. Voir `docs/V30_RC301_RELEASE.md` et `docs/POSTGRES_STATUS_RC301.json`.

HTML autonome : `DIAVIFIN.html` (démo) ; `DIAVIFIN_MPI.html` (privé, ne pas distribuer). En Linux/WSL avec Docker local, psql et les dépendances installées : `python tools/recipe_postgres_rc301.py` affiche le plan ; `python tools/recipe_postgres_rc301.py --execute --report ~/rc301-postgres.json` crée et supprime sa propre instance fictive. Aucune base Sage, MPI ou Avialux n'est utilisée.
