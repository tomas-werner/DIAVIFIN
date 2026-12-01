# DIAVIFIN V2.0 RC24 — Relations SQL et reprise comptable

**Candidat de recette, non autorisé pour la production.** RC24 conserve les 18 tables du pilote et le registre serveur de RC23. Le nouveau SQL est destiné exclusivement au modèle PostgreSQL normalisé, dans une base de recette distincte. Il n'est pas appliqué automatiquement au pilote SQLite ni au HTML autonome.

## Relations SQL

| Parent | Enfant | Cardinalité / clé | Contrôle |
|---|---|---|---|
| core.company | core.fiscal_year | 1:N, company_id | Existant |
| core.fiscal_year | core.period | 1:N, company_id + fiscal_year_id | Existant ; clé unique composée complémentaire RC24 |
| core.period | imports.batch | 1:N, company_id + period_id | Existant ; clé unique composée complémentaire RC24 |
| imports.batch | accounting.sage_batch | 1:0..1, company_id + period_id + batch_id | Nouveau |
| core.period | accounting.sage_batch | 1:N, company_id + fiscal_year_id + period_id | Nouveau ; couverture observée incluse |
| accounting.sage_batch | accounting.sage_line | 1:N, company_id + batch_id | Nouveau ; numéro de ligne source unique |
| accounting.account | accounting.sage_line | 1:N, company_id + account_code | Nouveau ; compte dans la même société |
| accounting.journal | accounting.sage_line | 1:N, company_id + journal_code | Nouveau ; journal dans la même société |
| accounting.sage_batch | accounting.sage_selection | 1:0..1, company_id + fiscal_year_id + batch_id | Nouveau ; une version scellée par exercice |
| accounting.journal / core.period | accounting.journal_entry | 1:N | Existant ; registre normalisé officiel distinct |
| accounting.journal_entry / accounting.account | accounting.journal_line | 1:N | Existant ; partie double et contrôles au posting |
| accounting.journal_line | treasury.reconciliation | 1:N | Existant ; à intégrer fonctionnellement avec la banque |
| documents.document / core.project / core.cost_center | accounting.journal_entry / journal_line | 1:N selon colonnes du socle | Existant ; à relier dans les parcours métier |

Trois nouvelles tables, six clés étrangères composées, deux contraintes d'unicité sur les tables parents, cinq index de consultation et sept vues SQL : `v_sage_batch_control`, `v_sage_ledger`, `v_sage_balance`, `v_sage_active_balance`, `v_sage_piece_control`, `v_sage_counterpart_candidates`, `v_entry_counterparts`. Les comptes du sens opposé d'une écriture composée ne constituent pas une ventilation monétaire certaine. Le groupe Sage par date/journal/pièce n'est pas une identification certaine d'écriture. Les contreparties possibles SQL excluent en plus les comptes identiques à celui de la ligne examinée. Les RAN sont exclus des candidats et des mouvements. Les montants conservent jusqu'à quatre décimales du fichier source. Un lot peut être scellé uniquement si ses effectifs, totaux et dates extrêmes correspondent au manifeste. Une ligne historique ne peut être modifiée ; une correction de source nécessite une nouvelle version. Aucune fusion automatique des sources, aucune création automatique de posting. La sélection est une référence de travail, pas une approbation réglementaire ; l'audit des changements de sélection et les droits métier restent à compléter.

## Exécution isolée (non effectuée sur PostgreSQL dans cette livraison)

Installer les dépendances PostgreSQL et créer une base **vide** nommée `diavifin_test_rc24`, configurer PGHOST/PGPORT/PGUSER/PGPASSWORD/PGDATABASE via l'opérateur. Ne pas utiliser une base de production, le pilote ou une base de projection déjà peuplée.

```sh
export PGDATABASE=diavifin_test_rc24
bash database/recipe_normalized.sh
```

La recette inclut le socle, les migrations antérieures, `017_accounting_relations_RC24.sql` et `RC24_accounting_relations_test.sql` (fixtures fictives rollback). PostgreSQL 14+ requis conformément à la recette existante. Après succès uniquement, pour un essai **privé** de reprise des données MPI :

```sh
python tools/prepare_mpi_sql_rc24.py
psql -X -v ON_ERROR_STOP=1 -f private/mpi_rc24_load.sql
```

Le second script crée une organisation distincte `MPI_RC24_RECIPE` et une société MPI ; il n'écrase aucun dossier existant. Une réexécution échoue sur la clé unique de l'organisation. Il ne transfère aucun statut officiel ni aucune saisie manuelle. Les intitulés de comptes restent provisoires. Les fichiers sources privés ne sont pas déclarés comme déposés dans le coffre documentaire. Le chargement de données réelles nécessite un environnement autorisé et protégé ; ne pas lancer dans une CI publique. Le manifeste contrôle les totaux, pas la conformité CGNC. La migration n'accorde aucun droit PUBLIC et n'ajoute pas les nouvelles vues au lecteur RC13/21 : leur exposition exige un contrat API et des tests RLS dédiés. Les scripts ne sont pas un mécanisme de production.

## Interface

Dans les deux HTML : Comptabilité générale > Relations SQL. Affichage de l'architecture cible et contrôle local des codes référencés, pas de connexion SQL. Le HTML privé conserve le même espace IndexedDB RC23 afin de ne pas perdre les brouillons locaux ; une sauvegarde JSON est recommandée. La base du pilote et ses routes d'écritures contrôlées restent inchangées. Le ZIP privé contient la source Sage, le HTML MPI et le script SQL de reprise ; le ZIP de démonstration/HTML générique ne doit pas recevoir ces données.

## Recette réalisée localement

- `python tests/test_mpi_relations_rc24.py`: comparaison des quatre sources et génération reproductible du SQL ; modèle relationnel de vérification SQLite en mémoire, montants en unités exactes de 1/10000 MAD ; 10 380 lignes, 109 comptes, 238 pièces absentes ; rejet des doublons de ligne et de hash, compte d'une autre société et sélection hors exercice.
- `python tests/smoke_relations_rc24.py`: onglet Relations SQL en navigateur desktop/mobile sur les deux HTML ; 4 exercices et zéro code compte/journal manquant pour MPI.
- `python tests/smoke_mpi_rc23.py`: régression journal, filtres, exports, états, contrôle équilibre et brouillons locaux ; réussi.
- `python tests/test_mpi_server_rc23.py`: import privé sur SQLite isolée via API ; réussi, 0 posting Sage.
- La syntaxe et la sémantique du DDL PL/pgSQL, les transactions concurrentes, la RLS des nouveaux registres et la reprise SQL réelle doivent être validées sur PostgreSQL. Aucun serveur PostgreSQL/psql disponible ici. Le test SQLite n'exécute pas la migration PostgreSQL.

## Feuille de route

1. RC25 (bloquant) : recette PostgreSQL, contrôles de concurrence, exécution intégrale des migrations, nouveaux tests RLS et revue DBA. Tester les deux sociétés, droits, verrouillage des périodes, intégrité des relations, et sauvegarde/restauration.
2. RC26 (bloquant) : transfert transactionnel pilote → cible pour journal/journal_line, historique Sage et provenance, identifiants persistants, API de consultation et de saisie contrôlée ; choix de source de vérité, sans dual-write. La passerelle existante RC21 couvre 19 tables historiques ; RC24 ajoute 3 tables cibles mais ne les raccorde pas à cette passerelle. Le chargement MPI est une recette autonome.
3. RC27 (bloquant) : validation du plan de comptes CGNC/PCSI, TVA, mapping, RAN, balance officielle, Bilan/CPC/ESG/ETIC/tableau de financement, clôture, contrepassation, pièces et justification des écarts. Comparer aux états Sage signés ; l'arrêté 2026 est partiel.
4. RC28 : relier clients/fournisseurs, factures et règlements, chèques, banque et lettrage au journal ; opérations immobilières, biens/titres, avances et Daam Sakane, rapprochement notaire et banque ; décisions comptables explicites, éviter les doublons.
5. RC29 : immobilisations, fiscalité, trésorerie et dette, consolidation, business plan/FP&A, risque, tableaux de bord et Power BI ; vérifier les sources et états validés et les droits de diffusion.
6. RC30 : sécurisation et déploiement privé, tests multi-utilisateurs, RLS/MFA/TLS, sauvegarde chiffrée, restauration, charge, logs, formation, recette métier et validation finance/IT/direction. Versions RC25–RC30 sont une proposition de séquencement, non des dates promises.

La mise en service finale s'appellera DIAVIFIN V2.0. Les contrôles et les états de réception RC20 (G01–G12) restent applicables, et le Go/No-Go est toujours négatif.
