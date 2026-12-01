# DIAVIFIN V3.0 RC32.5A-cloud7 — Architecture et assainissement

**Recette uniquement. NO-GO production.** Base : archive generaliste cloud6. Aucune donnee privee, aucun secret, aucune modification du depot distant. MPI demeure un exemple de recette distinct. Les autres modules et l'ancien contrat de version API sont conserves. Aucun nouveau parametre `.env` requis.

## Audit

- 150 tables normalisees, 20 schemas, 2 402 colonnes, 727 FK, 347 cles uniques ou primaires declarees, 304 index explicites (268 auparavant), 28 vues, 52 fonctions et 254 triggers recenses par l'inventaire DDL. Ce sont des declarations, non un catalogue PostgreSQL execute. Les 19 tables du registre pilote sont distinctes.
- 323 relations entre tables contenant toutes deux `company_id`, avec correspondance de la cle societe controlee. Aucun type de FK simple incoherent ni relation dupliquee detectes. Le controle ne remplace ni RLS ni verification des donnees reelles.
- 115 formulaires ont une cible declaree, 218 routes API/UI, 197 operations documentees OpenAPI, 46 routes d'interface, 165 routes collaboration/operations avec dependance d'authentification et 4 routes auxiliaires controlees. Aucun doublon de route ou identifiant OpenAPI detecte. 99 fichiers Python backend, 12 outils Python et 71 controles JS (fichiers et blocs) ; pas de doublon exact de declaration Python, d'import top-level ou de cle dictionnaire litterale detecte dans le perimetre. URL dynamiques et semantique metier non exhaustivement analysees.
- `docs/CLOUD7_AUDIT.json` : audit inter-couches complet. `docs/CLOUD7_RELATIONS.json` : inventaire des 727 relations. Reexecuter `python tools/audit_cloud7.py --output cloud7-audit-local.json` (nouveau fichier, aucun ecrasement).

## Migration 026 : index prioritaires

36 index btree complets proposes pour 12 tables prioritaires (habilitation, journal, facture, relevé, mouvement, paiement, budget, projection et circuit cloud4). La couverture theorique des FK passe de 192/727 a 228/727; les FK composites non couvertes de ce perimetre prioritaire passent a 0. Restent 499 FK sans prefixe complet d'index declare : ce ne sont pas des erreurs d'integrite. Aucune contrainte ni donnee supprimee, aucune table metier ajoutee. Le choix de ne pas indexer automatiquement toutes les FK limite le cout d'ecriture et de stockage. Certains index peuvent etre redondants au regard d'une charge concrete (par exemple une cle unique plus selective). Mesurer avec EXPLAIN (ANALYZE, BUFFERS) et des volumes synthetiques representatifs avant tout deploiement.

La migration `database/migrations/026_cloud7_relation_indexes.sql` est reservee a une base de recette normalisee cloud4, vide de donnees d'organisation, apres migration 025. Elle est transactionnelle et refuse les autres bases. Elle n'est pas a lancer sur `diavifin_test_cloud`, qui contient le registre pilote. Le controle `database/RC_CLOUD7_relation_test.sql` verifie en lecture seule le catalogue physique (validite des index, colonnes, types et paire de cle societe). Il n'a pas ete execute ici faute de PostgreSQL/psycopg/psql. Le profil `cloud-journal` l'inclut automatiquement avant les fixtures.

## Nettoyage et corrections

- `backend/schema_guard.py`: refactorisation des controles, lecture SQLite native `pragma_foreign_key_list`, verification des deux actions referentielles ON UPDATE/ON DELETE, de la nullabilite dans les deux sens et du schema cible `public` PostgreSQL. Le reflecteur SQLite pouvait omettre ON UPDATE sur une declaration inline. Une base existante incompatible est refusee, jamais reparee automatiquement; restaurer une copie ou preparer une migration explicite.
- `backend/pilot_transfer.py`: import de la garde URL regroupe, introspection explicite `public` pour les tables et colonnes PostgreSQL.
- `tools/recipe_postgres_rc301.py`: chaine 019-024 factorisee pour quatre profils normalises, ordre des commandes conserve; ajout de 026 et du controle physique uniquement au profil cloud-journal. Aucun changement des anciens scripts SQL historiques.
- `tools/verify_release.py`: corrige l'import lorsque le script est lance directement; invocation module toujours valide. Identite build centralisee, test TLS compare le build attendu sans valeur historique dupliquee.
- Aucun module fonctionnel supprime arbitrairement. Les historiques de migrations, tests et notes de release restent presents. Aucun grand reformatage du front ou de la logique comptable; les nettoyages sont cibles pour limiter les regressions.

## Recette

17/17 scripts cibles termines avec succes (schema, architecture, projection, journal, habilitations, Sage neutre, sauvegarde, coffre et HTTPS local). Les portions PostgreSQL d'un script qui les saute explicitement ne sont pas comptees comme executees. Voir `docs/CLOUD7_TEST_RESULTS.json`.

Local :

```
python tests/test_cloud7_architecture.py
python tools/audit_cloud7.py --output cloud7-audit-local.json
python tools/verify_release.py
```

Avec Docker, `psql`, Node et les dependances PostgreSQL installes :

```
python tools/recipe_postgres_rc301.py --profile cloud-journal --execute --report cloud7-postgres-local.json
```

Ne pas renseigner de DSN Neon dans ce lanceur de recette: il cree sa propre base jetable locale. La recette CI est integree a `.github/workflows/recipe.yml` pour les controles statiques, et `.github/workflows/postgres-rc301.yml` pour les profils PostgreSQL. Les workflows n'ont pas ete lances a distance depuis cette session.

## Suite prioritaire

1. Executer les 49 profils PostgreSQL reels et verifier les resultats, notamment les verrous, contraintes, roles et restaurations.
2. Tester Neon et Cloudinary reels avec donnees fictives, sans exposer les secrets; mesurer les couts d'index et les requetes.
3. Raccorder le journal SQL normalise au frontend sous circuit de validation parametrique par societe et operation. Le registre pilote reste l'autorite; pas de double ecriture automatique.
4. Verifier les contrats dynamiques inter-modules, acces par societe, performances, exports Power BI et connecteur Sage natif selon l'edition installee.
5. Conserver le NO-GO tant que la recette et la reception humaine ne sont pas completes.
