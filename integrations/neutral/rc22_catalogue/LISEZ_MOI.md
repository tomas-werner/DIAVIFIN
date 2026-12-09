# DIAVIFIN RC22 - alignement du catalogue SQL (recette uniquement)

**NO-GO production.** Correctif cumulatif du lot Structure et Preferences. Aucune nouvelle table metier, aucune suppression et aucune modification de lignes metier. Les scripts ne sont pas integres aux migrations automatiques. Ne pas installer sur le registre pilote (19 tables) ni sur une base mixte.

## Constat sur les fichiers du projet

- 115 formulaires et 1 645 champs frontend; le SQL de base initialise 107 definitions et 1 593 champs.
- Les huit tables cibles manquantes existent deja dans le modele normalise apres les migrations officielles. Il manque 8 definitions, 52 champs et 8 liens primaires aux familles. Les 5 alias historiques sont resolus vers les codes SQL; `local.collaborator.function` correspond a `core.collaborator_directory.job_function`.
- `workflow.task` conserve ses positions historiques 1-14; les 3 nouveaux champs sont ajoutes aux positions 15-17.
- Les 8 nouvelles definitions sont desactivees (`enabled=false`); les 52 champs ajoutes sont en lecture seule. Ce sont des metadonnees documentaires, pas des droits, des routes CRUD ou un transfert d'identite. Notamment `workflow.work_log.collaborator_id` est une identite normalisee, et non le repertoire historique.

## Execution par IT/Neon

1. Verifier le nom et l'identifiant de la branche dans la console Neon. Utiliser uniquement une branche normalisee **synthetique** de recette, PostgreSQL >=15 UTF8, base nommee `diavifin_test_*`. L'installation officielle du modele RC22 doit deja etre terminee. Conserver un point de restauration de recette.
2. Executer entierement `00_DIAGNOSTIC_CATALOGUE.sql`. Le resultat avant correction doit montrer 8 definitions et 52 champs manquants si les seeds d'origine sont intacts, et zero colonne physique manquante, cible incorrecte ou code inattendu. Si different, examiner les resultats: ne pas tenter de forcer le script.
3. Executer entierement `01_SIMULATION_CATALOGUE_ROLLBACK.sql` dans une session unique. Il bloque si des metadonnees preexistantes sont incompatibles, verrouille les trois tables de catalogue, ajoute uniquement les lignes explicites et verifie les comptages 115/1645. Le ROLLBACK est obligatoire; en cas d'erreur, ROLLBACK et arret. Les tables temporaires disparaissent.
4. Apres validation de la simulation, executer entierement `02_INSTALLATION_CATALOGUE_RECETTE.sql` sur la meme branche. Seul le COMMIT final differe. Le script est rejouable sur le meme etat exact, mais refuse les conflits ou personnalisations hors contrat. Les liens secondaires preexistants sont preserves. Aucun GRANT ni changement de RLS.
5. Reexecuter `00_DIAGNOSTIC_CATALOGUE.sql` pour confirmer 115/1645 et 0 manquant. Verifier que les 8 nouvelles definitions restent desactivees et les 52 nouvelles colonnes en lecture seule (le script d'installation le verifie sous transaction). Conserver le rapport et le point de restauration. En cas de retour arriere apres COMMIT, utiliser la restauration de branche verifiee; pas de suppression automatique des metadonnees qui pourraient devenir referencees.

`03_CONTRAT_CATALOGUE.json` contient la correspondance complete des 1 645 champs et les ajouts exacts. Aucune donnee personnelle. `SHA256SUMS.sha256` verifie les fichiers. Le nom de la base seul ne prouve pas l'isolement de la branche. Les scripts n'ont pas ete executes sur PostgreSQL physique. Verification statique et simulation de contraintes sur SQLite uniquement. Les nouveaux champs n'accordent aucun acces. Ne pas activer les formulaires tant que la recette applicative et les droits ne sont pas valides.
