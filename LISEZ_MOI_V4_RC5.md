# DIAVIFIN V4.0 RC5 — Immobilisations et amortissements

**Recette uniquement — production non autorisée.** Ce lot prolonge la RC4 et réutilise son registre pilote SQL. Aucun fichier `.env` ni service cloud supplémentaire. Sauvegarder le projet, les clés de chiffrement et les données avant installation. Ne pas utiliser de véritables données de production avant validation.

## Nouveau parcours

1. Ouvrir le dossier de la société, puis le Centre des importations V4.0.
2. Sélectionner « Immobilisations », choisir un exercice ouvert et télécharger le modèle CSV UTF-8 séparé par `;`.
3. Renseigner les données réelles de chaque actif amortissable. Le compte comptable doit exister ; le fournisseur est facultatif, mais s'il est renseigné, sa fiche doit exister et être qualifiée fournisseur.
4. Prévisualiser, vérifier et confirmer les créations. Les fiches permanentes sont enregistrées en brouillon, sans créer d'écriture d'acquisition.
5. Ouvrir le registre des immobilisations depuis les liens de résultat. Après soumission, revue et approbation indépendantes, une fiche éligible peut alimenter le moteur existant de proposition de dotation. Vérifier la convention mensuelle, les comptes, les périodes et l'absence de doublon Sage.
6. Pour les mouvements d'acquisition complémentaire, dotation historique, dépréciation, reprise ou cession, choisir « Mouvements des immobilisations ». Une immobilisation approuvée et une période ouverte sont requises. Les mouvements importés sont documentaires, et ne produisent pas d'écriture ou de mise à jour automatique de VNC.

## Modèle des fiches

```csv
asset_code;name;category;account_code;supplier_code;acquisition_date;commissioning_date;acquisition_cost;residual_value;useful_life_months;depreciation_method;opening_accumulated_depreciation;opening_impairment
NEW-001;Machine de test;Materiel;2355;;2026-01-03;2026-01-15;1300;100;12;linear_monthly;0;0
```

Exemple synthétique à adapter au plan de comptes et à l'exercice du dossier. Les montants sont explicites en devise de base, au centime près. L'import accepte la méthode `linear_monthly` et une durée de 1 à 600 mois ; le registre applique sa convention de simulation de mois entier dès la mise en service. Il ne s'agit pas d'une règle fiscale présumée. Les comptes amortissables compatibles avec le moteur historique sont vérifiés ; les terrains, immobilisations en cours et autres référentiels non pris en charge sont à traiter séparément. Les historiques d'ouverture sont conservés, mais bloquent les propositions automatiques si les reprises ne sont pas rapprochées. Ne pas inventer des valeurs nulles pour remplacer des données manquantes.

## Modèle des mouvements

```csv
asset_code;movement_date;movement_type;amount;sale_proceeds;reason
NEW-002;2026-02-10;disposal;500;450;Piece cession fictive
```

Types : `addition`, `depreciation`, `impairment`, `reversal`, `disposal`. Pour une cession, fournir explicitement le prix de vente (zéro est une valeur explicite, pas une absence). Pour les autres types, laisser le prix de cession vide. Le montant est celui du mouvement documenté, pas une VNC recalculée. Les opérations au même actif, date, type et montant sont considérées ambiguës même si le libellé change : traiter manuellement les mouvements distincts. Tout mouvement existant bloque la proposition automatique de dotation tant qu'il n'a pas été rapproché ; consulter les mécanismes de clôture et de cession existants pour préparer les écritures correspondantes.

## Architecture SQL

Le moteur `backend/asset_import.py` réutilise le parseur CSV, les reçus immuables et la transaction du centre `backend/import_center.py`. `backend/asset_register.py` reste responsable du calcul et des propositions de dotations. `operations.fixed_asset` est permanent ; `operations.asset_movement` appartient à un exercice et une période. Les liens vers `accounting.account`, `operations.party`, `operations.fixed_asset` et `core.period` sont déclarés avec `company_id` dans le modèle relationnel normalisé. Le registre pilote (19 tables) est encore la source active : la projection PostgreSQL normalisée ne constitue pas une bascule de production.

- Contrôle de source, identifiants, période, droits, révision et reçu avant enregistrement.
- Aucune table, migration, clé étrangère ou variable d'environnement nouvelle.
- Limite de 2 000 lignes et 750 000 octets par fichier CSV UTF-8.
- Pas de calcul de VNC réelle, d'import natif XLSX/PDF, de synchronisation Sage native ni de comptabilisation automatique d'acquisition ou cession.

## Vérifications

Consulter `docs/V4_RC5_AUDIT.json` (audit statique des déclarations SQL et contrats applicatifs) et `docs/V4_RC5_TEST_RESULTS.json` (tests exécutés avec sources fictives). Vérifier l'archive avec `python tools/verify_release.py`. Les tests PostgreSQL réel, Neon, Cloudinary et le passage en production restent à effectuer. Les guides et tests historiques sont conservés.

Pour relancer les tests ciblés :

```bash
python tests/test_asset_import_v4rc5.py
python tests/smoke_asset_import_v4rc5.py
python tests/test_asset_register_rc273.py
python tests/test_cloud7_architecture.py
```
