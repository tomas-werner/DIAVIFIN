# DIAVIFIN V3.0 — RC32.2A | Continuité des exercices

**Candidat de recette locale. NO-GO production.** Le registre pilote reste la seule source maître. Aucun changement DDL ni bascule normalisée. Le dossier MPI reste facultatif et confidentiel.

## Nouveau lot comptable

- `backend/opening_continuity.py` compare les soldes signés (débit moins crédit) des comptes de bilan 1 à 5 d'une balance annuelle N−1 approuvée, scellée par le verrou RC31.3, avec les écritures d'ouverture contrôlées approuvées de N. Vérification du reçu, de la société, des dates consécutives, de la devise MAD et du référentiel compatible s'il est déclaré pour N. Un profil documenté existe déjà pour le verrou N−1.
- `GET /api/collab/workspaces/{wid}/annual-close/continuity?revision=...&prior_year_id=...&next_year_id=...` utilise les mêmes protections d'accès au dossier complet et la même lecture indexée transactionnelle que le contrôle annuel. Révision périmée refusée. Aucun enregistrement métier créé ni modifié. La lecture indexée utilise le verrou existant et peut initialiser l'index pilote si nécessaire.
- Le volet « Continuité N−1 / N » de `frontend/annual_close.html` est accessible depuis le journal comptable serveur. Sélectionner un exercice verrouillé et son successeur, puis comparer. Le rapport affiche le débit et le crédit bruts d'ouverture, les soldes signés, les écarts et l'empreinte de comparaison. Le résultat est daté par la révision ; actualiser après modification. Une demande périmée masque les anciens résultats.
- Un solde source explicitement nul sans ligne d'ouverture est non requis. Une référence source absente n'est jamais assimilée à zéro ; une ouverture absente pour un solde non nul, un compte supplémentaire ou un solde divergent restent à traiter. Les écritures ordinaires ne sont pas des à-nouveaux. Les écritures d'ouverture en attente, les historiques non contrôlés, les orphelins et les contrepassations ambiguës bloquent la concordance. Les références invalides et calendriers ambigus sont refusés. Aucun écart n'est automatiquement comptabilisé.

## Recette et installation

Décompresser dans un nouveau dossier. Conserver les sauvegardes et bases existantes. Utiliser le serveur FastAPI pour le nouveau contrôle (HTML autonome : démonstration seulement).

```sh
python -m tools.verify_release
python tests/test_opening_continuity_rc322a.py
python tests/smoke_opening_continuity_rc322a.py
python -m tools.reception_v3 --report ../plan_rc322a.json
```

Archive MPI : utiliser `--private` pour verify_release, `--private-mpi` pour reception_v3. Ne pas publier les données privées. La recette PostgreSQL est prévue dans le profil isolé `annual-continuity` du lanceur `tools/recipe_postgres_rc301.py`, avec `--execute --profile annual-continuity` dans un environnement disposant de Docker, psql et psycopg. Ne jamais utiliser une base réelle.

## Résultats de la recette

19/19 scripts ciblés réussis (16 serveur/statique et 3 Chromium via API in-process), aucune branche de ces scripts explicitement ignorée. Le test du nouveau contrôle vérifie : reprise absente, brouillon, reprise approuvée, mouvement ordinaire exclu, duplication refusée par la règle préexistante, écart équilibré injecté dans une copie de test, compte absent de N−1, contrepassation hors journal d'ouverture, révision obsolète, accès hors société ou filtré, altération du sceau, chevauchement des exercices, source non scellée. Le parcours navigateur vérifie aussi la révision obsolète et l'affichage mobile. Aucun test ne porte sur les données réelles MPI.

Audit statique : 19 schémas, 147 tables, 2385 colonnes, 720 clés étrangères, 268 index, 28 vues, 45 fonctions, 254 triggers ; 70 fichiers Python, 61 contrôles JS, 173 routes dont 35 UI. Aucune erreur dans le périmètre contrôlé. Le lanceur PG est bloqué par l'absence de Docker, psql, psycopg et du socket Docker : 0/25 profils exécutés.

## Limites

Le contrôle compare les soldes de bilan par identifiant de compte, pas les subdivisions par tiers, devises, axes analytiques ni les changements de plan inter-exercices. Un compte désactivé dans la balance source peut nécessiter un traitement documenté (le contexte de balance existant le refuse). La preuve de concordance n'est ni une attestation réglementaire ni une autorisation de clôture. La normalisation comptable complète de tous les secteurs, l'ETIC, le tableau de financement, la clôture globale et les cessions complexes restent à traiter. Les 16 écarts de réception demeurent ouverts. Les performances sur de grands dossiers et PostgreSQL réel ne sont pas validées. Le rapport comptable n'est pas une migration vers le SQL normalisé.

Rapports : `docs/AUDIT_RC322A.json`, `docs/TEST_RESULTS_RC322A.json`, `docs/POSTGRES_STATUS_RC322A.json`, `docs/RC322A_ECARTS.json`.
