# DIAVIFIN V3.0 — RC32.4A | Fiabilité et traçabilité des indicateurs financiers

**Recette locale ciblée ; NO-GO production.** Le registre pilote reste maître. Les résultats sont des brouillons analytiques issus de RC15, non des états certifiés, une notation de crédit ou un diagnostic réglementaire.

## Accès

Depuis FastAPI, ouvrir **Analyse financière avancée** (`/workspace/{workspace_id}/financial-analysis`). Choisir le reçu RC15 courant, éventuellement un reçu précédent. Le rapport comporte toujours 30 indicateurs et 43 lignes verticales. L'interface affiche la couverture des 31 rubriques primitives, leurs montants, le nombre de comptes et leur origine. Cliquer sur « Comptes » pour retrouver les comptes, les règles, les numérateurs et dénominateurs. Les exports CSV « indicateurs » et « comptes » sont recalculés à chaque téléchargement sur la même révision ; leur empreinte doit correspondre. Le HTML autonome conserve son moteur local historique ; les nouveautés RC32.4A nécessitent FastAPI.

## Contrat technique

- `backend/financial_analysis.py` enrichit les routes existantes `GET /api/collab/workspaces/{wid}/financial-analysis/report` et `.../export`. Aucune nouvelle route, table ou écriture. `read_source` recontrôle les reçus RC15, les lignes figées, les sources, les mappings et les preuves de préclôture. `indexed_read` conserve l'isolation et la lecture contrôlée du dossier. Le rapport porte le marqueur `diavifin.financial-analysis.rc324a.v2` ; les anciennes empreintes d'export ne sont pas réutilisables.
- `coverage` vérifie les 43 codes de lignes et l'unicité des comptes, codes et identifiants de lignes. Pour chaque rubrique primitive, la somme exacte des comptes mappés doit égaler le montant RC15, avec l'origine `mapped` ou `zero_confirmed` concordante. Une rubrique sans compte est nulle uniquement en vertu de la confirmation de complétude RC15 du déclarant ; cette confirmation n'est pas une vérification indépendante. L'indicateur de qualité n'est pas un score de risque.
- `metrics` et `vertical` exposent numérateur, dénominateur (nul au sens JSON pour un montant sans division), multiplicateur et valeur. `Fraction` sert à la division et aux variations, sans arrondi intermédiaire, avec arrondi final à quatre décimales, moitié éloignée de zéro. Les dénominateurs nuls ou négatifs rendent les ratios non calculables selon les conventions existantes. Les valeurs monétaires continuent de provenir des montants RC15 à quatre décimales. Exemple synthétique : RN/CA de 2/3 et 5/6, variation exacte -16,6667 points.
- Le rapport restitue les valeurs des lignes sources, le nombre de comptes mappés, les rubriques à zéro confirmé et le statut du calcul, ainsi que le numérateur, dénominateur et statut du comparatif lorsqu'il est éligible. Les comptes ajoutés/retirés sont signalés par indicateur selon les rubriques dépendantes. Les variations ne sont pas supprimées pour ce seul changement : revue comparative par l'analyste nécessaire. Les comparatifs dont les dates, société, devise ou classement des comptes communs sont incompatibles restent bloqués selon les règles RC29.1. Pas d'annualisation ni de validation des méthodes comptables.
- Les anciennes colonnes et lignes CSV sont conservées, avec de nouvelles colonnes de calcul et de couverture ajoutées à la fin. Les rapports JSON comprennent aussi `quality` et `previous_quality`. Les comptes exportés restent les valeurs mappées, avant les signes/opérations de la formule : ne pas additionner indistinctement les comptes d'un ratio. Les compléments CAF/DSCR/ROIC conservent leur moteur documentaire RC32.0 et leur méthode ; ils ne bénéficient pas du nouveau rapprochement de leurs assertions. La consolidation et le reporting utilisant `metrics` conservent leurs fonctionnalités, sans prétendre à une validation réglementaire.

## Recette

Dans une installation isolée, après décompression et installation des dépendances existantes :

```sh
python -m tools.verify_release
python tests/test_financial_quality_rc324a.py
python tests/smoke_financial_quality_rc324a.py
python tools/audit_rc312.py
python tools/recipe_postgres_rc301.py --execute
```

La recette navigateur utilise Chromium et un transport TestClient vers FastAPI sur des données synthétiques. La recette PostgreSQL nécessite Docker local, psql, psycopg et les autres dépendances indiquées dans le rapport. Elle est bloquée dans l'environnement de livraison (aucune connexion réelle). Le nouvel essai `financial-quality` est enregistré dans le lanceur. Les rapports dans `docs/` documentent les contrôles ciblés et l'audit statique ; ils ne constituent pas une recette intégrale de tous les modules.

## Réserves

Les 16 écarts de réception demeurent ouverts. Les 44 fichiers `database` sont conservés sans modification. Aucun passage vers le modèle SQL normalisé, aucune certification comptable/fiscale, aucun contrôle indépendant de pièces ni validation de l'exhaustivité de la balance. Le reçu analytique doit rester recalculable : les anciens exercices dont les sources ne peuvent plus être relues restent hors périmètre. Aucun moteur sectoriel supplémentaire ni calcul des délais de rotation (données de flux/encours homogènes nécessaires). Les variantes de comparaison et le diagnostic plus approfondi seront abordés dans le lot RC32.4B. Les six sources privées MPI sont conservées à l'identique ; les nouvelles recettes n'utilisent que des données fictives, hors vérification du bundle privé existant.
