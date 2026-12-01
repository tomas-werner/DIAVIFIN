# DIAVIFIN V3.0 — RC32.1D | Journal comptable analytique

**Candidat de recette. NO-GO production.** Le registre pilote reste la source de référence. CGNC généraliste, multisociété et multisectoriel ; MPI uniquement comme société privée de test.

## Développements

- Saisie contrôlée : chaque ligne peut référencer explicitement un projet, un centre de coûts et un établissement du même dossier, indépendamment des autres axes. Aucune affectation déduite d'une facture ni du projet parent. Les références absentes, archivées, de mauvais type ou hors société sont refusées ; établissement et centre inactifs refusés pour une nouvelle saisie. Les contrepassations reprennent les axes historiques de l'original. Les codes des référentiels utilisés par les écritures contrôlées sont protégés. Les montants et le circuit de validation restent inchangés.
- Nouveau volet « Charges & produits analytiques » dans le journal serveur : agrégation par exercice, combinaison des trois axes et compte, uniquement sur les lignes contrôlées approuvées des classes 6 et 7. Débit, crédit, charge nette, produit net, nombre de lignes. Les lignes non affectées sont conservées ; pas de double comptage. Ce n'est ni un CPC complet ni une mesure réglementaire de rentabilité. Les filtres du journal ne s'appliquent pas à ce volet. Export CSV par identifiants d'axes pour Power Query.
- `database/migrations/023_journal_analytic_RC321D.sql` : trois colonnes nullable sur `ledger_projection.line`, trois FK composites `(company_id, axe_id)`, contrôle de la symétrie analytique au scellement des contrepassations. Les historiques scellés ne sont pas réécrits. Aucun ajout de table, aucune écriture dans `accounting.journal_entry` ou `accounting.journal_line` par la projection.
- Projection commune : axes des seules lignes contrôlées approuvées ; les lignes exclues restent comptabilisées dans le diagnostic des omissions. Relecture indépendante des trois identifiants par ligne, avec rollback en cas de divergence. Publication et lecteur SQL historiques bloqués si des axes approuvés sont présents ; utiliser le journal analytique du pilote et le diagnostic commun. Le lecteur SQL analytique normalisé reste à développer.
- Compatibilité des propositions facture/paiement, dotations, clôture et fin d'exercice : les nouveaux champs absents sont traités comme des axes vides, sans générer de nouvelles affectations. Les propositions existantes restent non analytiques.

## Installation et recette

Décompresser dans un nouveau dossier ; ne pas écraser une installation existante. Suivre les procédures du guide RC32.1B (installation des dépendances, initialisation de l'administrateur et démarrage local du serveur). Le HTML autonome ne contient pas de persistance partagée ; le volet analytique utilise le serveur FastAPI. Les sélecteurs du mode autonome sont désactivés.

```sh
python -m tools.verify_release
python -m tools.reception_v3 --report ../plan_rc321d.json
python tests/test_journal_analytic_rc321d.py
python tests/test_unified_projection_rc312.py
python tests/test_audit_rc312.py
python tests/smoke_journal_analytic_rc321d.py
```
Pour l'archive privée, ajouter `--private` à verify_release et `--private-mpi` au plan de réception.

Sur infrastructure isolée jetable PostgreSQL 16, avec Docker, psql et psycopg uniquement :

```sh
python tools/recipe_postgres_rc301.py --execute --profile unified --report ../pg_rc321d_unified.json
```
La migration 023 est intégrée aux profils `normalized` et `unified`. Le script `database/RC321D_journal_analytic_audit.sql` est un contrôle indépendant en lecture seule après la recette commune. Ne pas l'appliquer à une base réelle de production.

## Résultats et limites

17/17 scripts ciblés réussis, dont 3 navigateur. 15 corruptions simulées détectées et annulées dans le test analytique, dont 3 affectations du journal. 147 tables, 720 FK dans l'inventaire statique (+3), 29 tables métier candidates à la projection commune inchangées. Une branche PG ignorée dans les scripts locaux ; 0/23 profils PG réels (Docker, psql, psycopg et socket Docker absents). Aucun certificat de conformité comptable, fiscale ou de sécurité. Les 16 écarts de réception restent ouverts. Les projets, établissements et centres sont projetés en recette, pas une bascule vers un grand livre SQL officiel. Le budget/réalisé, l'allocation multi-centres, les autres domaines métier, le lecteur SQL analytique, les tests PostgreSQL, Sage, Avialux et Power BI restent à finaliser.

Documents : `docs/AUDIT_RC321D.json`, `docs/TEST_RESULTS_RC321D.json`, `docs/POSTGRES_STATUS_RC321D.json`, `docs/RC321D_ECARTS.json`.
