# DIAVIFIN V5.0 RC02 - pré-audit cumulatif SQL

Statut : **préparation de recette, NO-GO production**. Ces scripts sont strictement en lecture seule. Aucun DDL/DML, aucun changement des données, droits ou migrations historiques. Ils ne constituent pas une installation.

## Ordre et cible

1. Conserver la livraison RC01 et vérifier avec le DBA la cible isolée de recette, le projet/identifiant de branche et la base. N'utiliser ni production, ni base MPI pilote, ni une branche comportant des données réelles pour les scripts d'installation.
2. Pour une base normalisée RC22, commencer par `integrations/neutral/v5_preflight/00_DIAGNOSTIC_PHYSIQUE_NEON.sql` puis l'inventaire des droits existant. Ce socle couvre 150 tables. Ne pas traiter les extensions Alpha comme des objets à supprimer.
3. Les 17 scripts d'installation Alpha sont des lots de recette synthétique, avec préconditions et dépendances. Leur ordre est défini par `tools/recipe_postgres_rc301.py`, profil `cloud-journal`. Ne pas les concaténer ni les exécuter sur une base existante avec données réelles. La recette physique complète reste à effectuer via le runner local isolé.
4. Sur une cible cumulative de recette autorisée, exécuter entièrement `00_DIAGNOSTIC_CUMULATIF.sql` (dans une session SQL). Le résultat du SELECT précède le ROLLBACK. Conserver les lignes INFO, BLOCK et REVIEW. Attendu : 162 tables, 2507 colonnes, 778 FK, 365 formes de clés uniques, 28 vues, 20 schémas. Zéro BLOCK requis mais insuffisant pour la validation ; analyser les REVIEW.
5. Exécuter `01_DROITS_RLS_CUMULATIFS.sql` sous les rôles autorisés : il inventorie l'état des droits, ne démontre pas l'isolation inter-société. Ne transmettre ni identifiants, ni secrets, ni résultats métier.
6. Le catalogue RC01 est un lot distinct. Utiliser uniquement le diagnostic, puis la simulation ROLLBACK de `integrations/neutral/rc22_catalogue`, puis l'installation sur recette après approbation DBA. Vérifier 115 définitions et 1645 champs et conserver les preuves. Les 8 nouvelles définitions restent désactivées et les 52 champs en lecture seule. Pas de changement de droits.

## Couverture et limites

`02_REFERENCE_CUMULATIVE.json` est l'inventaire statique complet : modèle RC22 et extensions Alpha dans l'ordre du runner, types déclarés, relations ordonnées, formes de clés, vues, schémas, formulaires, liste des lots et contrôles statiques des relations. Le diagnostic utilise le même générateur historique et ajoute la couverture cumulative. Il ne valide pas toutes les contraintes CHECK, les valeurs par défaut, les définitions de vues, les triggers, les fonctions, les politiques RLS, les index non uniques ni la logique métier. Les 526 FK sans préfixe complet d'index détectable par le parseur sont une liste de revue, pas une prescription de création d'index.

La structure SQL cumulée n'est pas confirmée sur PostgreSQL. Ni Neon ni GitHub ne sont modifiés. Les 115 formulaires demeurent non recettés en exécution réelle. Aucun changement de version HTTP/frontend n'est déclaré.
