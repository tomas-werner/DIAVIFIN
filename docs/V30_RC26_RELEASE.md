# DIAVIFIN V3.0 — RC26 : passerelle comptable pilote / PostgreSQL

## Périmètre livré

RC26 reprend RC25 et les données MPI 2023–2026. Le pilote collaboratif demeure la seule source canonique des écritures contrôlées. La cible relationnelle est une **projection de recette**, pas une seconde comptabilité. Aucun déplacement de données Sage vers `accounting.journal_entry` ou `accounting.journal_line`. Aucune automatisation de posting, aucun basculement de production. Les brouillons, anciennes écritures non contrôlées et historiques Sage ne sont pas inclus dans la projection.

La migration 019 crée un schéma `ledger_projection` et cinq tables : `binding` (correspondance administrative dossier/société), `reader_scope` (login dédié), `snapshot` (révision et empreinte), `entry`, `line`. Les écritures et lignes utilisent des clés étrangères composées vers le journal, la période et le compte de la société cible ; les contrepassations conservent leur lien vers l'original. Les montants en décimales sont revalidés côté serveur. Un contrôle différé compare les totaux et les nombres de lignes et d'écritures, et contrôle chaque écriture. Les révisions publiées sont conservées ; les insertions tardives, mises à jour et suppressions sont bloquées par triggers. Ces contrôles ne sont pas une protection contre un superutilisateur malveillant.

`backend/ledger_bridge.py` : construction du plan depuis les seules écritures contrôlées et approuvées, vérification des références exactes et de l'identité de la société, validation des contrepassations, publication atomique dans une transaction cible et refus des révisions anciennes. Une répétition avec la même révision et empreinte est sans effet. Une révision identique avec un contenu divergent est refusée. Aucun référentiel cible n'est créé automatiquement. Chaque publication copie les écritures approuvées présentes à cette révision ; les analyses doivent sélectionner une seule révision. Ne jamais agréger plusieurs snapshots. La source et la cible sont deux transactions distinctes ; un changement source autour du commit peut rendre la projection obsolète, jamais servir de preuve de fraîcheur. L'API refuse une projection dont la révision ou l'empreinte diffère de la source actuelle.

API `GET /api/collab/workspaces/{wid}/ledger-projection?offset=0&limit=50` : session, droits de lecture complète, connexion PostgreSQL dédiée par dossier, rôle non privilégié et exclusif, RLS de la cible et contrôle de la révision avant/après lecture. La configuration et les DSN sont opérateur, jamais transmis par navigateur. La lecture s'effectue sans écrire dans la projection ; aucune API de publication. Le registre de projection serveur est accessible depuis le bouton Projection SQL du registre contrôlé. Dans le HTML autonome, la rubrique Recette V3.0 explique la passerelle mais n'établit aucune connexion SQL.

## Recette sur PostgreSQL 16 isolé

PostgreSQL 15+ ; instance neuve jetable `diavifin_test_*`. Installer les dépendances `python -m pip install -r backend/requirements-postgres.txt httpx` et `psql`. Définir les cinq paramètres `PGHOST`, `PGPORT`, `PGUSER`, `PGPASSWORD`, `PGDATABASE` pour le compte administrateur de recette, puis :

```bash
export DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST=1
bash database/recipe_ledger_rc26.sh
```

La recette inclut la chaîne précédente et `tests/test_ledger_bridge_rc26.py --postgres`. Sur une cible déjà initialisée jusqu'à RC25, exécuter uniquement la migration 019 et le test RC26 après sauvegarde. N'exécuter aucun test synthétique dans le dossier MPI réel. Les tests de migration et de rôles PostgreSQL restent à vérifier sur l'instance réelle.

## Publication opérateur (après recette)

Utiliser une cible de recette privée distincte du stockage pilote, initialisée jusqu'à la migration 019. Provisionner les référentiels (société, comptes, journaux, années/périodes) avec des identités approuvées et codes exacts. La société doit avoir le même code, la même raison sociale et la même devise que dans le pilote. Pour un dossier MPI, reprendre les données historiques via le script privé RC24 sur une instance privée ; la projection des écritures nouvelles reste indépendante.

Insérer administrativement le lien suivant, en remplaçant les paramètres par les identifiants réels vérifiés, jamais fournis par un client HTTP :

```sql
INSERT INTO ledger_projection.binding(workspace_id,source_company_id,company_id)
VALUES ('ID_DOSSIER_PILOTE','ID_SOCIETE_PILOTE',123);
```

Configurer `DIAVIFIN_DATABASE_URL` vers le pilote existant et `DIAVIFIN_LEDGER_WRITER_URL` vers la cible isolée PostgreSQL via `postgresql+psycopg`. La publication se fait depuis un environnement administrateur dédié, pas via le compte HTTP. Utiliser des secrets hors dépôt et TLS vérifié hors loopback. `DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST=1` est requis. D'abord le contrôle sans publication :

```bash
python -m backend.ledger_bridge --workspace ID_DOSSIER_PILOTE
python -m backend.ledger_bridge --workspace ID_DOSSIER_PILOTE --publish
```

Le premier appel vérifie le mapping et ne crée aucun snapshot. Le second publie. Le serveur continuera de refuser une projection ancienne dès qu'une révision source change. Rejouer la publication explicitement. Les archives restent séparées : pas de synchronisation automatique, pas de traitement de production, pas de publication de données réelles sur un hébergement public.

Pour le lecteur : créer un login dédié non propriétaire, sans superutilisateur, BYPASSRLS ni autres rôles, lui attribuer exclusivement le rôle `diavifin_ledger_projection_reader` ; insérer sa correspondance dans `ledger_projection.reader_scope` par administrateur. Retirer tout privilège direct incompatible. Utiliser un fichier JSON privé 0600 mappant chaque identifiant de dossier à son DSN lecteur ; définir `DIAVIFIN_LEDGER_READER_CONFIG` vers ce fichier et `DIAVIFIN_ENABLE_LEDGER_PROJECTION=1`. Aucun DSN dans le ZIP, aucun secret en HTML. La recette complète de ce lecteur, des rôles et des politiques sur PostgreSQL, la restauration et la charge restent à réaliser.

## Vérifications réellement effectuées

- `test_ledger_bridge_rc26.py` : API pilote réelle sous SQLite, cible relationnelle simulée sous SQLite, brouillons exclus, publication et réexécution idempotente, 3 lignes puis 6 après contrepassation, montant exact, compte non trouvé, rejet de révision obsolète et d'accès non autorisé. Ce test n'exécute pas le DDL PostgreSQL.
- Régressions `test_accounting_ledger_rc22.py`, `test_mpi_server_rc23.py`, `test_mpi_relations_rc24.py`, `test_server_entrypoint_rc17.py` réussies localement. Les quatre sources MPI totalisent toujours 10 380 lignes et 109 comptes distincts ; aucune écriture Sage postée.
- Tests Chromium : onglet Recette V3.0 des deux HTML, filtres/exports et saisie MPI, écran de projection avec réponse API synthétique puis obsolète, mobile. Pas une lecture PostgreSQL réelle.
- PostgreSQL/psql et psycopg non disponibles ici. Migration 019, triggers, RLS et test PostgreSQL préparés ; pas de réussite PostgreSQL revendiquée. Le code de CI est configuré mais n'a pas été exécuté sur GitHub.

## Suite jusqu'à DIAVIFIN V3.0

| Étape | Critère de sortie |
|---|---|
| RC25/26 | Exécution réelle PostgreSQL 16, RLS multi-société, concurrence, recette de publication et lecture, reprises/sauvegardes, validation du choix de registre officiel et stratégie de basculement. |
| RC27 | Référentiel complet CGNC/PCSI validé métier, règles TVA, à-nouveaux, clôture, mapping Bilan/CPC/ESG/ETIC/tableau de financement, rapprochement aux états Sage signés. |
| RC28 | Relier clients/fournisseurs, factures/achats/ventes, banque/lettrage, titres fonciers, avances, chèques, Daam Sakane, notaires ; scénarios intégrés sans double comptabilisation. |
| RC29 | Indicateurs et reporting à partir des états validés, FP&A, consolidation, risques, Power BI. |
| RC30 | Recette utilisateurs, charge, droits, MFA/TLS, sauvegarde chiffrée, restauration et hébergement privé ; Go/No-Go écrit finance/IT/direction. |
| V3.0 | Version définitive uniquement après validation des gates. |

Aucune mise en production autorisée à ce stade. Le plan CGNC/PCSI reste indicatif et nécessite validation par les responsables comptables.
