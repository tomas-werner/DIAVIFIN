# DIAVIFIN V2.0 RC15 — Résultats de recette

**Périmètre :** sources de RC14 extraites du ZIP, puis RC15. Données de test exclusivement fictives ; pas de recette MPI officielle. Tests locaux SQLite, Python et Node. Une exécution de la suite rapide a réussi dans le dossier source RC15. Le nouveau parcours Chromium a réussi via pont TestClient, et non sur une instance HTTPS. L'archive est vérifiée séparément (CRC, manifeste, présence des fichiers obligatoires). La recette PostgreSQL est préparée dans les versions précédentes mais non exécutée ici.

## Contrôles ciblés RC15

| Test | Résultat |
|---|---|
| Mapping réservé au contrôleur ; lecteur/éditeur/externe refusés à la création | Réussi |
| Couverture exacte des quatre comptes fictifs, version de règles persistée | Réussi |
| Affectations manquantes/doubles, ratios non autorisés, dates hors période | Réussi |
| Solde de clôture incohérent, montants manquants et ouverture de résultat non nulle | Réussi |
| Attestation manquante, période non cumulative | Réussi |
| Actif 800, passif 800, CA 1 000, VA 1 000, EBE 600, résultat net 600 | Réussi |
| 43 rubriques générées ; chiffres publiés non simulés ; zéro confirmé distingué | Réussi |
| Continuité entre exercices adjacents ; comptes absents non comparables | Réussi |
| Prévisualisation falsifiée, accès hors dossier, lecture filtrée et droits d'écriture | Réussi |
| Enregistrement transactionnel, révision obsolète, doublon | Réussi |
| Falsification de reçu, modification, ajout ou soumission d'une ligne figée | Réussi |
| Reprise de DF_SALES, NET_RESULT, ASSET_CALC et LIAB_CALC par le moteur financier existant | Réussi |
| Modification d'une règle : reçu obsolète et calcul financier serveur refusé | Réussi |
| Restauration de copie avec reçu et lignes figées | Réussi |
| Chromium : mapping, prévisualisation du bilan et ESG, enregistrement | Réussi |

## Non-régression rapide : résultat effectif

Commande `python run_recipe.py --timeout 90` : **33/33 scripts terminés avec succès.** Les scripts comportant des branches PostgreSQL signalent explicitement leur non-exécution faute d'instance jetable. Les 33 succès ne signifient donc pas 33 recettes PostgreSQL. Les anciens parcours navigateur n'ont pas tous été relancés en RC15. Le test IO vérifie le nouveau numéro de version RC15.

```text
PASS test_financial_engine.js 0.1 s
PASS test_bank_engine.js 0.1 s
PASS test_planning_engine.js 0.1 s
PASS test_collaboration.py 3.5 s
PASS test_records.py 3.3 s
PASS test_entry_controls.py 2.0 s
PASS test_bank_transactions.py 2.1 s
PASS test_planning_transactions.py 2.1 s
PASS test_reporting_transactions.py 2.6 s
PASS test_review_transactions.py 2.6 s
PASS test_restore_copy.py 1.7 s
PASS test_document_vault.py 2.7 s
PASS test_login_limits.py 1.9 s
PASS test_financial_server.py 4.1 s
PASS test_document_review.py 2.0 s
PASS smoke_api.py 1.8 s
PASS test_deployment_rc4.py 2.5 s
PASS test_encrypted_backup.py 2.1 s
PASS test_normalized_bridge.py 2.1 s
PASS test_load_rc4.py 4.7 s
PASS test_mfa_rc5.py 3.2 s
PASS test_write_access_rc5.py 3.0 s
PASS test_migration_rc5.py 2.0 s
PASS test_read_access_rc6.py 3.1 s
PASS test_business_integration_rc7.py 3.4 s
PASS test_team_work_rc8.py 3.5 s
PASS test_customization_rc9.py 2.8 s
PASS test_io_rc10.py 2.0 s
PASS test_sage_intake_rc11.py 2.9 s
PASS test_schema_rc12.py 2.6 s
PASS test_projection_rc13.py 2.6 s
PASS test_pilot_transfer_rc14.py 3.9 s
PASS test_statement_builder_rc15.py 3.4 s
33/33 scripts completed successfully.
Failed: []
```

## Limites

- Aucune validation officielle CGNC, fiscale ou métier.
- Aucun retraitement ou écriture de clôture générés. Les brouillons produits ne peuvent pas être promus automatiquement.
- PostgreSQL, psycopg et Docker absents. Aucune exécution SQL PostgreSQL réelle ni bascule.
- Pas de test de charge spécifique du générateur sur 2 000 comptes ni de test indépendant de cybersécurité.
