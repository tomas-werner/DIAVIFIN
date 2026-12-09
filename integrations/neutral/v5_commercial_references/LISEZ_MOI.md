# DIAVIFIN V5.0 Alpha — Référentiels commerciaux normalisés

**NO-GO production.** Ce lot est une extension de recette synthétique du moteur Cloud4, non une migration de production. Il ajoute cinq fonctions et un rôle NOLOGIN dans le schéma `cloud4`, sans nouvelle table métier, ni route HTTP, ni accès au registre pilote. Les 49 fichiers SQL historiques du répertoire `database/` restent intacts.

## Périmètre du contrat

| Formulaire | Création | Modification |
|---|---|---|
| `operations.warehouse` | code, nom, établissement facultatif | nom |
| `operations.party` | code, raison sociale, rôles client/fournisseur (au moins un) | raison sociale |
| `operations.item` | code, nom, type de la liste SQL, unité | nom |

Chaque liste porte sur les propres brouillons manuels de l'analyste habilité dans une société MAD de recette; maximum 100 lignes par page, curseur par ID, filtre exact par code. Le dépôt ne peut être rattaché qu'à un établissement propre, actif, manuel et en brouillon dans la même société. Les rôles, types, unités, liens, prix, coûts, comptes, données fiscales, statuts et suppressions sont exclus de la modification. Les références validées, importées, supprimées, inactives (article) et les lignes d'autres utilisateurs ne sont pas modifiables. Les codes sont ASCII majuscules (64 caractères maximum), les libellés de 1 à 160 caractères, l'unité de 1 à 40. Une version périmée est un conflit. Une répétition avec le même libellé et la version courante est sans effet. Une création avec code existant échoue; lire avant de réessayer après une erreur réseau.

## Exécution uniquement en recette isolée

La procédure recommandée est la recette PostgreSQL automatisée du projet : profil `cloud-journal` dans `tools.recipe_postgres_rc301`. Voir les instructions de la version précédente et l'aide `python -m tools.recipe_postgres_rc301 --help`. Le profil installe le modèle normalisé et les migrations 025/026, les lots V5 préférences et référentiels, puis ce lot **avant** les fixtures. Il exécute ensuite les tests synthétiques du journal, des préférences, des référentiels et du présent lot. Ne pas exécuter manuellement le SQL sur une base contenant des sociétés. Le script requiert PostgreSQL 15+, une base neuve `diavifin_test_normalized_cloud4` (ou suffixe de recette autorisé), le socle Cloud4 et les lots précédents, et refuse le registre pilote. La création du rôle suppose les droits DBA sur la recette, pas sur la production. Les rôles PostgreSQL sont globaux au cluster; utiliser un cluster de test dédié. Sur Neon les rôles/privilèges administrés peuvent différer: ce lot n'est pas une installation directe sur la base de travail et n'a pas été validé sur Neon. Faire valider la compatibilité par l'administrateur avant tout test distant.

Le client `python -m backend.normalized_commercial_references --recipe-only create --input integrations/neutral/v5_commercial_references/02_CREATION_DEPOT.example.json` exige les gardes de recette existantes, une URL Cloud4 distincte et un login individuel restreint. Adapter les IDs aux fixtures de la recette; ne jamais y mettre de données réelles ni de secrets. Les droits PostgreSQL sont revérifiés dans les fonctions, ainsi que l'identité de session et le catalogue. Le rôle ne reçoit que l'exécution des trois fonctions publiques, sans droit direct ajouté aux tables. Les deux fonctions auxiliaires ne sont pas exposées. Le service utilise le verrou société Cloud4 et les triggers de version et d'audit existants. La recette physique doit vérifier ces garanties, l'isolation intersociétés, le rejet des valeurs interdites directement en SQL, les doublons, les courses concurrentes et l'absence d'écriture après refus. Un test local du contrat et un transport SQL simulé ne remplacent pas cette preuve.

## État de livraison

Les opérations ci-dessus sont codées, mais la recette PostgreSQL physique reste obligatoire. Aucune activation dans le frontend, aucun raccordement à la base opérationnelle, aucun droit métier réel ni approbation de production. Les comptes/journaux, transactions financières, lecture des données validées, autorisations fines et reprise des identités restent à finaliser. Après la recette physique, construire les API de production et le plan de migration sans double source maître.
