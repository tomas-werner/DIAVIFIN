# DIAVIFIN V3.0 — RC32.3A | Référentiel fiscal documentaire

**Recette locale ciblée, NO-GO production.** Le registre pilote reste la source maître. Aucun taux légal préchargé ; aucun calcul d'impôt ou enregistrement d'une déclaration.

## Périmètre livré

- `backend/fiscal_reference.py` : types `IS`, `RAS`, `IR`, `OTHER` pour les règles supplémentaires ; `TVA` réutilise les règles RC27.2. Une règle supplémentaire a un code, des dates d'effet, une base/conditions décrites, un périmètre, une référence juridique, un mode `rate` (fraction explicitement renseignée de 0 à 1, jusqu'à quatre décimales) ou `documentary` (taux null). L'unicité est vérifiée dans un profil par couple impôt/code. Les dates doivent être comprises dans celles du profil.
- Le reçu immuable `imports.batch` du référentiel comptable est enrichi de `fiscal_rules`. La création reste réservée au contrôleur autorisé, avec confirmation documentaire et contrôle de révision. Les reçus historiques sans ce champ restent lisibles et leurs empreintes inchangées.
- `POST /api/collab/workspaces/{wid}/accounting-reference/fiscal-lookup` : accès intégral au dossier, contrôle de révision, exercice, date, impôt, code exact et sens pour la TVA. Sélection de la dernière version couvrant la date. Une nouvelle version remplace les règles de l'ancienne sur sa période ; une règle absente, expirée ou hors sens ne bénéficie d'aucun repli. Un exercice chevauchant est refusé. La réponse contient le profil, les empreintes et la règle documentaire, `legal_applicability_verified=false` et `tax_return_eligible=false`. Aucun enregistrement créé par la recherche.
- `frontend/accounting_reference.html` : ajout/saisie des règles documentaires, recherche datée, réinitialisation du résultat à chaque modification des critères, affichage mobile. La reprise d'un exercice ne reconduit ni TVA ni autres règles ; une copie explicite dans le même profil reste un brouillon à revalider. Le contrôle de factures RC27.2 reste un contrôle historique de la version choisie ; les contrôles TVA RC31.7/RC31.9 conservent leur garde de version applicable.

## Exemple API (données fictives, aucun taux légal)

```json
{"revision":12,"year_id":"fy","date":"2026-02-01","tax_type":"IS","code":"FICTIF","direction":null}
```

La valeur 12 et l'identifiant fy doivent être remplacés par la révision et l'exercice du dossier. Utiliser le serveur FastAPI avec authentification et l'en-tête `X-DIAVIFIN-Request: workspace`. L'interface autonome HTML ne fournit pas ce nouveau service.

## SQL et recette

Les 44 fichiers du dossier `database` restent à l'identique ; aucune migration ajoutée. La table normalisée existante `reference.tax_rule` n'est pas alimentée par ce lot. La projection relationnelle des règles reste à concevoir et à réconcilier. Le profil de recette PostgreSQL `fiscal-reference` vise le pilote, pas la publication du référentiel normalisé.

Décompresser dans un dossier neuf, puis, sur un environnement synthétique uniquement :

```sh
python -m tools.verify_release
python tests/test_fiscal_reference_rc323a.py
python tests/smoke_fiscal_reference_rc323a.py
python -m tools.reception_v3
python -m tools.recipe_postgres_rc301 --execute --profile fiscal-reference
```

Pour MPI, ajouter `--private` à verify_release et `--private-mpi` à reception_v3 ; ne pas distribuer publiquement cette version. 13 scripts ciblés (dont 3 Chromium) et 1 audit statique réussis. Aucun SKIP dans les scripts locaux. 0/32 profils PostgreSQL réels : prérequis Docker, psql, psycopg et socket manquants. Les 16 écarts de réception restent ouverts.

## Limites et suite

Les sources juridiques sont saisies par un utilisateur habilité, non vérifiées par le moteur. Aucun barème progressif, seuil, régime spécial, exonération déterminée automatiquement, calcul de base imposable, liquidation, échéance légale, déclaration ni rapprochement avec une plateforme fiscale n'est ajouté. Les règles restent liées au profil comptable de l'exercice (pas un registre fiscal autonome). Avant production, vérifier les textes applicables et les conditions de chaque société, compléter les moteurs spécialisés et le mapping SQL, puis réaliser la recette PostgreSQL et la réception métier. Prochaine étape : RC32.3B, approfondissement TVA et contrôle des déclarations.
