# DIAVIFIN V3.0 RC31.1 — Normalisation SQL et projection des référentiels locaux

**Candidat de recette, NO-GO production.** Première correction du registre RC30.4. Les archives privées contiennent les historiques MPI inchangés ; ne pas les publier.

## Utilisation

- HTML autonome : `DIAVIFIN.html` (démonstration) ou `DIAVIFIN_MPI.html` (privé). Le registre SQL et son diagnostic nécessitent le serveur collaboratif.
- Démarrer le serveur de recette selon README. En tant que contrôleur avec accès complet au dossier, ouvrir la page existante `/workspace/<id>/normalized`, puis **Analyser le dossier**. Les compteurs décrivent la révision source analysée, non les lignes installées dans PostgreSQL. Refaire le calcul après une modification.
- Le diagnostic peut signaler une source bloquée ; ne pas compléter un champ manquant par une valeur inventée. Il ne modifie pas les données métiers et ne se connecte pas à PostgreSQL.
- Opérateur : depuis le répertoire du projet, simuler une projection à partir d'une copie SQLite vérifiée :

```bash
python -m backend.legacy_normalization --source /chemin/prive/pilote.sqlite3 --workspace ID_DOSSIER --output /chemin/prive/diagnostic.json
python tools/audit_rc311.py --output /chemin/prive/audit.json
python tests/test_legacy_normalization_rc311.py
python tools/recipe_postgres_rc301.py --execute --profile legacy --report /chemin/prive/postgres.json
```

La dernière commande requiert Docker local, psql et psycopg. Elle crée une base de recette isolée et utilise uniquement le jeu synthétique du test ; jamais les données MPI. La migration 022 refuse une base qui ne correspond pas au contexte de recette prévu. Elle ne s'installe pas depuis le HTML.

## Livrables

- `database/migrations/022_legacy_normalization_RC311.sql` : deux tables, deux colonnes de relation et quatre FK supplémentaires.
- `backend/legacy_normalization.py` : contrat explicite et projection de recette, simulation par dossier, diagnostic API réservé aux contrôleurs.
- `docs/AUDIT_RC311.json` : 115 formulaires à cible déclarée, 147 tables et 717 clés étrangères (inventaire statique), 25 tables candidates dont 19 historiques.
- `docs/RC311_ECARTS.json` : écarts ouverts, progression documentée de SQL-01, SQL-02 et SQL-03.
- `docs/TEST_RESULTS_RC311.json`, `docs/POSTGRES_STATUS_RC311.json` : 25/26 scripts locaux réussis, un parcours historique non terminé ; 0/12 profils PostgreSQL réels exécutés.
- `docs/V30_RC311_RELEASE.md` : décisions techniques, couverture et limites.

La version conserve le registre pilote de 19 tables comme source applicative de recette. Pas de migration de production, pas de fusion des comptes de connexion, pas de bascule de source maître, pas d'échange externe.
