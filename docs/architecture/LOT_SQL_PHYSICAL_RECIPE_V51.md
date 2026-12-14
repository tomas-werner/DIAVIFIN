# V5.1 — Contrôle Neon et recette cumulative isolée

Source auditée : fb54dede9a6afd3f625c57e40513944cc7692374. Date : 14 décembre 2026. Aucune modification de Neon, Cloudinary ou des données MPI. Aucune autorisation de mise en production.

## Contrôle direct de la base de recette existante

Neon, projet diavifin, branche diavifin-rc072-reprise-20261212, base diavifin_test_normalized_cloud4, PostgreSQL 18.7. Requête SELECT du fichier docs/v5_rc06_1/00_DIAGNOSTIC_STRUCTURE.sql (blob a00958dc338ecfe4a7a3a090c3582444bd920e10), sans enveloppe transactionnelle. Dix lignes INFO, zéro écart BLOCK, zéro écart REVIEW, résultat non tronqué :

| Objet | Attendu | Observé |
|---|---:|---:|
| Tables | 162 | 162 |
| Colonnes | 2507 | 2507 |
| Clés étrangères | 778 | 778 |
| Structures de clés uniques | 365 | 365 |
| Vues | 28 | 28 |

La base existante ne doit pas être réinstallée. Cette preuve concerne le catalogue existant, non l'exécution du nouvel installateur ou la recette métier.

Rapprochement de docs/v5_rc06_1/CARTOGRAPHIE.json avec configuration.form_definition et configuration.form_field sur cette même base : 115 destinations uniques sur 115, 1645 clés de champs sur 1645, aucune destination incorrecte, aucune clé manquante ni supplémentaire. 107 définitions actives, huit désactivées : local.group, local.sector, local.collaborator, workflow.mission, workflow.work_log, reporting.dashboard_template, local.group_package, local.group_elimination. Les alias ont été rapprochés via declared_target et target_column. Les huit verrous sont conservés ; la présence physique de métadonnées n'autorise pas les parcours d'écriture. Aucun contenu métier lu.

## Vérification de l'installation neuve

database/recipe_v51_cumulative_ci.sh utilise uniquement le conteneur PostgreSQL 16 déclaré par le job GitHub Actions postgres-cumulative-v51, sans port hôte ni DSN externe. Il génère le SQL depuis le SHA exact, contrôle le refus sans opt-in et l'absence de DDL résiduel, installe sur une base vierge, compare le catalogue, inspecte les droits (inventaire uniquement), vérifie le correctif RC262 et le refus de réinstallation. Il produit le SQL, son manifeste et, uniquement si toutes les vérifications passent, la preuve physique. Les tests locaux du générateur et de l'inventaire ont été réexécutés (16/16) et la syntaxe shell ainsi que la configuration YAML du job ont été contrôlées. La recette physique du nouveau SHA reste à confirmer par CI.

Ne pas confondre la preuve Neon en lecture seule et la preuve d'installation neuve, ni les recettes synthétiques et la validation MPI. NO-GO production.


## Complément catalogue V5.1

La recette physique du SHA 19f5dfa3dde2d0ec356c490cc189c976a6b9ec52 est réussie (job 151463016660, SHA-256 SQL f7aa895edbbb4571ea37d8a9c589851bcd92f85474b38056db0fbc39db78e545). Elle valide la structure, les refus et le correctif RC262, pas la réception métier.

Le diagnostic détaillé du catalogue existant sur Neon, intégrations/neutral/v5_rc022_forms/00_DIAGNOSTIC_FORMULAIRES.sql (blob a8c1f9f04a6f3d68ed4ae04d59dd1464fe56b68b), a rendu 1645 lignes non tronquées pour 115 formulaires : toutes les définitions, métadonnées (type, requis, lecture seule, ordre, mode), colonnes et liens primaires aux familles sont conformes. Aucun surplus. Les huit formulaires désactivés (49 champs) restent verrouillés. Les trois autres ajouts de champs historiques concernent workflow.task.

L'installation cumulative de 33 sources initialise seulement les 107 définitions et 1593 champs historiques. Le script de recette utilise désormais les scripts RC22 existants pour simuler avec ROLLBACK, installer les métadonnées complémentaires puis vérifier la réapplication idempotente et les 1645 lignes du diagnostic. La seconde étape SQL figure séparément dans l'artefact, avec son empreinte dans la preuve. Aucun SQL n'a été exécuté en écriture sur Neon. Contrôles locaux du fragment shell (bash -n) et du validateur CSV sur neuf scénarios synthétiques réussis ; exécution physique du complément à confirmer sur le nouveau SHA. Aucun nouveau droit ni activation des huit formulaires.


## Droits des formulaires verrouillés — contrôle du SHA 0cb2253c71fa1d4397a6cd2ffa23f3c4d6e4a87c

La recette cumulative avec complément catalogue est passée (job 151466098219). Le rapport confirme 115 définitions, 1645 champs, 107 définitions actives, simulation annulée, réapplication idempotente et diagnostic conforme. Sur Neon recette reprise, contrôle en lecture seule des 28 rôles techniques/de recette (20 rôles diavifin, 8 rôles rc072) : 224 combinaisons rôle/table, zéro privilège direct de table ou de colonne sur les huit cibles verrouillées, zéro privilège PUBLIC de table ou de colonne, 49 champs en lecture seule. La requête de contrôle a été exécutée sur cette base existante. Les droits des autres rôles, les fonctions SECURITY DEFINER et les parcours métier ne sont pas certifiés par ce seul contrôle.

Le script de recette physique reprend exactement ce diagnostic et doit refuser toute divergence sur les huit cibles et 49 champs. Le centre des formulaires pilote présente désormais les anciens écarts SQL comme historiques, et non comme un diagnostic Neon actuel. Les contrats et droits d'écriture existants sont inchangés. Tests de non-régression API et navigateur complétés ; syntaxe JavaScript vérifiée ; exécution du nouveau SHA à confirmer par CI. Aucune modification des données ou des droits Neon. NO-GO production.

## Correction du périmètre ACL

Le job 151470414636 a échoué sur la ligne 48 du validateur : l'artefact locked-form-permissions.csv indique 21 rôles, 168 combinaisons, 8 privilèges directs et aucun PUBLIC. Le propriétaire synthétique diavifin_test correspond au préfixe technique et possède les huit tables. Le contrôle exclut uniquement current_user et exige que celui-ci possède effectivement les huit tables, sans relâcher les exigences de zéro privilège direct et PUBLIC pour les autres rôles. Le diagnostic corrigé exécuté sur Neon recette reprise confirme 28 rôles, 224 combinaisons, 8 tables appartenant au propriétaire courant, zéro accès direct et PUBLIC. Le validateur affiche désormais les résultats agrégés avant assertion. Nouvelle exécution CI nécessaire.

## Comparatif budget/réalisations et codes comptables

Diagnostic RC072_budget_actual_readiness.sql exécuté en lecture seule sur la branche de recette reprise : 2 grains comparables, 1 budget seul, 1 réalisé seul, 2 sans observation, aucun grain review et aucune certification implicite. Sept comptes de recette actifs à quatre chiffres, aucun tiers actif dans ce diagnostic. Préserver les données historiques ; la politique par défaut de dix chiffres ne doit pas devenir une contrainte rétroactive. Ces résultats ne certifient pas MPI ni les échanges natifs Sage/Power BI.

## Recettes physiques avant fusion V5.1

La recette PostgreSQL 16 et la matrice de compatibilite PostgreSQL 18 (dont le profil budget-unified, les tests de verrouillage, approbation, comparaison des realisations et export) sont declenchees sur les pushes pertinents de `v5.1/engineering-standard`, en plus de main. Le filtre PostgreSQL 18 couvre egalement le module d'export budget. Les sept shards, la consolidation et le controle du SHA exact sont inchanges. Le runner utilise exclusivement des clusters synthetiques jetables en loopback ; aucun deploiement ni acces aux donnees MPI. La recette finale sur main reste distincte. Ne pas attribuer de resultat au nouveau candidat avant la consolidation des rapports des deux versions de PostgreSQL.
