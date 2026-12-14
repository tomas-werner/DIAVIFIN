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
