# DIAVIFIN V3.0 — RC32.1C | Integration relationnelle analytique

**Candidat de recette, NO-GO production.** Socle CGNC generaliste, multisociete et multisectoriel. MPI est exclusivement une societe privee de test. Le registre pilote demeure source maitre.

## Perimetre du lot

- `backend/analytic_projection.py` : projection des etablissements, centres de couts (parents avant enfants) et projets. Affectations explicites projet/centre de couts des factures et de leurs lignes. Aucun rattachement deduit d'un libelle ou du parent de la facture. Controle de societe, d'exercice, de type et d'archivage, de cycle, de code duplique, des dates et des montants. Les champs inconnus non vides et justificatifs non transferes bloquent le plan. Les valeurs absentes `active`/`status` recoivent les valeurs par defaut du DDL (true/planned), comptees dans le rapport. Les metadonnees historiques restent dans le pilote et les validations cibles restent a draft.
- `backend/unified_projection.py` : les 3 tables s'ajoutent au plan combine, couverture par formulaire et des champs explicites, relecture des valeurs et des affectations dans la transaction. La passerelle historique RC21 et son diagnostic RC31.1 restent inchanges (19 et 25 tables candidates).
- `backend/projection_reconciliation.py` : correspondances source/cible et empreintes des dimensions incluses dans le controle commun.
- `frontend/normalized.html` : indicateurs axes analytiques, affectations de factures et champs analytiques du journal encore non projetes. Route serveur existante; pas de transfert depuis l'interface.
- `database/RC321C_analytic_audit.sql` : audit physique PostgreSQL independant en lecture seule; ajoute au profil `unified`. Il controle les nombres et rattachements, mais ne remplace pas la relecture des valeurs sources effectuee par l'application.
- 147 tables normalisees et 717 cles etrangeres conservees. 29 tables metier candidates au plan combine (26 auparavant), 7 contrats de relation supplementaires verifies dans le DDL. Aucun changement de DDL, ni extension du lecteur SQL/RLS de production.

## Recette locale

Decompresser dans un nouveau dossier. Suivre le guide RC32.1B pour installation, initialisation et demarrage. Ne pas ecraser une installation existante. Le HTML autonome sert a essayer l'interface; la projection necessite le serveur FastAPI.

```sh
python -m tools.verify_release
python -m tools.reception_v3 --report ../plan_rc321c.json
python tests/test_unified_projection_rc312.py
python tests/test_audit_rc312.py
python tests/smoke_unified_projection_rc312.py
```
Pour le ZIP MPI, ajouter `--private` a verify_release et `--private-mpi` au plan. Test PostgreSQL sur infrastructure de recette uniquement, avec Docker, psql et psycopg :

```sh
python tools/recipe_postgres_rc301.py --execute --profile unified --report ../pg_rc321c.json
```

15/15 scripts cibles reexecutes (14 serveur/statique et 1 navigateur), 8 nouveaux cas invalides rejetes, 12 corruptions simulees avec rollback dont 5 nouvelles. Les trois branches PostgreSQL ignorees sont explicites. Les 23 profils PG restent a executer; Docker, psql, psycopg et socket Docker absents. Audit statique des contrats valide, non exhaustif des URL dynamiques et sans execution du DDL. Voir docs/TEST_RESULTS_RC321C.json, docs/AUDIT_RC321C.json, docs/POSTGRES_STATUS_RC321C.json et docs/RC321C_ECARTS.json.

## Reste a traiter

Les axes analytiques des lignes du journal ne sont pas projetes. Le rapport en compte les occurrences. Contrats, articles, immobilisations, budget, stock et autres domaines restent a integrer selon le perimetre valide. Le lecteur SQL normalise historique ne lit pas ces trois nouvelles tables. Pas de bascule, ni synchronisation Sage/Avialux, ni autorisation de production. Les 16 ecarts de reception restent ouverts. Prochaine priorite : plan transactionnel normalise et couverture analytique du journal, puis recette PostgreSQL sur infrastructure jetable.
