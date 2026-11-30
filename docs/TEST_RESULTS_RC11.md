# RC11 — Résultats des tests

## Contrôles sur les fichiers Sage fournis (lecture seule en mémoire)

| Exercice | Lignes | Comptes distincts | Erreurs bloquantes de format/solde/équilibre |
|---|---:|---:|---:|
| 2023 | 104 | 22 | 0 |
| 2024 | 549 | 62 | 0 |
| 2025 | 4218 | 87 | 0 |
| 2026 au 30 septembre | 5509 | 81 | 0 |
| Total | 10380 | Non additif | 0 |

238 lignes sans pièce. Les regroupements par date, journal et pièce ne permettent pas d'identifier toutes les écritures équilibrées. L'égalité des totaux et la cohérence des soldes ne démontrent ni l'exhaustivité ni la conformité CGNC. Pas de validation des soldes avec les états officiels ni d'enregistrement des données réelles. Les fichiers et montants détaillés restent hors archive.

## Recette synthétique RC11

- `test_sage_intake_rc11.py` : réussi. Format, exactitude à quatre décimales, RAN net par compte, rejets (date, solde, précision, double sens, doublon), contrôle des permissions, prévisualisation périmée et rejouée, création atomique, reçu applicatif immuable, détection des changements de brouillon, restauration isolée SQLite.
- `test_normalized_bridge.py` : réussi pour la préparation SQLite et ses références ; exécution effective PostgreSQL ignorée, aucune instance de recette disponible.
- `smoke_sage_intake_rc11.py` : réussi sur Chromium et transport de test FastAPI : sélection du fichier, prévisualisation, confirmations et enregistrement. Le réseau HTTP réel n'est pas testé par ce parcours.

## Régression générale

15 premiers scripts du lanceur `run_recipe.py` ont terminé avec succès : moteurs financier, bancaire, prévisionnel (JS), collaboration, registre, contrôles de saisie, transactions bancaires, prévisions, reporting, risques, restauration, coffre documentaire, limite de connexion, calcul financier serveur et contrôle OCR/document. Les deux scripts ciblés ci-dessus ont également réussi indépendamment. **17 scripts rapides distincts confirmés sur 29**, plus le parcours navigateur ciblé. La commande générale a dépassé le délai au démarrage de `smoke_api.py` ; les 12 autres scripts rapides ne sont pas comptés comme réussis. Les parcours navigateur historiques de la RC10 n'ont pas été relancés dans RC11. Ne pas confondre avec une recette complète de production.
