# Patrimoine DIAVIFIN — référence du 8 décembre 2026

Ce répertoire est intégré à la livraison complète et reste indépendant des données métier. Il n'est pas exposé par une nouvelle route HTTP.

| Fichier | Utilité |
|---|---|
| `Registre_Existant_2026-12-08.xlsx` | Inventaire détaillé original (21 onglets), non modifié. |
| `BASELINE_ALPHA.sha256` | Manifeste original des 1 306 fichiers de l'archive Alpha hors manifeste. |
| `AUDIT_RC01.json` | Résultats de l'inventaire statique et de la préservation. |
| `MATRICE_RACCORDEMENT_115.csv` | Les 115 formulaires, 1 645 champs agrégés, cibles SQL et candidats de services explicites; preuves à compléter. |
| `TESTS_RC01.json` | Résultats des tests exécutés pour cette livraison; pas de recette physique. |

Le registre est un instantané historique, pas un état en direct. La matrice ne prétend pas lister tous les moteurs spécialisés; seules les listes explicites de quatre services ont été utilisées. Les routes de projection sont des candidats de lecture de recette, pas des routes d'écriture. Les cellules de preuve sont vides, les 115 formulaires restent à valider.

Le contrôle `python -m tools.patrimoine_v5` vérifie les empreintes des fichiers Alpha et régénère les rapports RC01. Il échoue en présence d'un fichier historique manquant ou d'une modification non prévue par la liste de changements RC01. Pour les versions suivantes, conserver ce manifeste, documenter explicitement chaque évolution autorisée et produire un nouveau manifeste de référence; ne pas écraser le registre daté. Le classeur reste ignoré par Git selon la politique de confidentialité existante; il est inclus explicitement dans le ZIP source. Ne pas publier des documents ou données réelles sans revue de confidentialité.
