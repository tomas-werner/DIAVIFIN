# RC12 — Tests réellement exécutés

## Source et méthodes

ZIP RC11 vérifié et extrait dans un nouveau dossier. Comparaison avec l'arborescence source : `backend/financial_runner.cjs` était le seul fichier source absent du ZIP (hors caches). Aucun document ni fichier réel n'a été importé. Le runner a été récupéré dans les sources RC11 et ajouté au contrôle des ressources de livraison. L'inventaire DDL est statique, le DDL du pilote est compilé pour le dialecte PostgreSQL, et le schéma physique SQLite a été effectivement créé et interrogé.

## Recette rapide

Première exécution indépendante parallèle (3 processus maximum) : **27/30 réussis**. Les trois échecs concernent l'appel du moteur serveur absent du ZIP. Après restauration du runner, les trois scripts ont réussi séparément. Le test de structure a aussi été relancé après extension de l'analyse du dictionnaire. Tous les 30 scripts distincts ont ainsi terminé avec succès au moins une fois sur RC12 corrigée; cela n'est pas une affirmation de recette PostgreSQL ni de parcours navigateur complet.

| Script | Première exécution | Après correction si nécessaire |
|---|---|---|
| `smoke_api.py` | Réussi | — |
| `test_bank_engine.js` | Réussi | — |
| `test_bank_transactions.py` | Réussi | — |
| `test_business_integration_rc7.py` | Réussi | — |
| `test_collaboration.py` | Réussi | — |
| `test_customization_rc9.py` | Réussi | — |
| `test_deployment_rc4.py` | Réussi | — |
| `test_document_review.py` | Réussi | — |
| `test_document_vault.py` | Réussi | — |
| `test_encrypted_backup.py` | Réussi | — |
| `test_entry_controls.py` | Réussi | — |
| `test_financial_engine.js` | Réussi | — |
| `test_financial_server.py` | Échec moteur absent | Réussi |
| `test_io_rc10.py` | Réussi | — |
| `test_load_rc4.py` | Réussi | — |
| `test_login_limits.py` | Réussi | — |
| `test_mfa_rc5.py` | Réussi | — |
| `test_migration_rc5.py` | Réussi | — |
| `test_normalized_bridge.py` | Réussi | — |
| `test_planning_engine.js` | Réussi | — |
| `test_planning_transactions.py` | Réussi | — |
| `test_read_access_rc6.py` | Réussi | — |
| `test_records.py` | Réussi | — |
| `test_reporting_transactions.py` | Échec moteur absent | Réussi |
| `test_restore_copy.py` | Réussi | — |
| `test_review_transactions.py` | Réussi | — |
| `test_sage_intake_rc11.py` | Réussi | — |
| `test_schema_rc12.py` | Réussi | — |
| `test_team_work_rc8.py` | Réussi | — |
| `test_write_access_rc5.py` | Échec moteur absent | Réussi |

## SQL

- `tools/audit_schema.py` : terminé sans erreur structurelle reconnue sur le socle et les migrations; 688 références déclarées dans la cible proposée RC12, 107 formulaires/1593 champs SQL contrôlés. Les limites du scanner sont documentées.
- `test_schema_rc12.py` : réussi. 18 tables SQLite introspectées; index supprimé, colonne renommée, unicité manquante refusés sans réparation silencieuse; DDL PostgreSQL compilé et comparaison exacte au fichier; colonnes/références de passerelle inattendues rejetées. Il ne valide pas tous les types et comportements PostgreSQL.
- `test_normalized_bridge.py` : préparation SQLite réussie, écriture PostgreSQL explicitement ignorée faute d'instance.
- `bash -n` des deux recettes : réussi. `RC12_integrity_test.sql` et migration 016 non exécutés (aucun serveur ni driver PostgreSQL installé, accès réseau indisponible).
- Recette navigateur générale non relancée à cette étape. Les captures historiques ne constituent pas des preuves RC12.

**Limites :** pas de plan EXPLAIN ni de mesure d'impact des index PostgreSQL; pas d'audit indépendant, de validation CGNC ou d'autorisation de production. Voir le rapport architecture et le dossier de recette.

## Vérification de la livraison ZIP

Nouvelle extraction isolée de l'archive RC12, vérification CRC et de toutes les empreintes SHA-256 du manifeste. Exécution de la recette rapide entière sur cette extraction avec un maximum de trois processus indépendants : **30/30 scripts réussis, aucun échec, aucun délai dépassé.** La documentation de ce résultat a ensuite été ajoutée au ZIP; aucun code exécutable n'a changé après cette recette. Les tests PostgreSQL optionnels ont été ignorés explicitement faute d'instance.

| Script | Résultat | Durée (s, environnement local) |
|---|---|---:|
| `smoke_api.py` | Réussi | 2.18 |
| `test_bank_engine.js` | Réussi | 0.07 |
| `test_bank_transactions.py` | Réussi | 2.59 |
| `test_business_integration_rc7.py` | Réussi | 3.35 |
| `test_collaboration.py` | Réussi | 4.18 |
| `test_customization_rc9.py` | Réussi | 3.1 |
| `test_deployment_rc4.py` | Réussi | 2.69 |
| `test_document_review.py` | Réussi | 2.68 |
| `test_document_vault.py` | Réussi | 3.83 |
| `test_encrypted_backup.py` | Réussi | 2.29 |
| `test_entry_controls.py` | Réussi | 2.9 |
| `test_financial_engine.js` | Réussi | 0.12 |
| `test_financial_server.py` | Réussi | 5.75 |
| `test_io_rc10.py` | Réussi | 2.2 |
| `test_load_rc4.py` | Réussi | 5.39 |
| `test_login_limits.py` | Réussi | 3.03 |
| `test_mfa_rc5.py` | Réussi | 3.75 |
| `test_migration_rc5.py` | Réussi | 2.09 |
| `test_normalized_bridge.py` | Réussi | 2.15 |
| `test_planning_engine.js` | Réussi | 0.17 |
| `test_planning_transactions.py` | Réussi | 2.85 |
| `test_read_access_rc6.py` | Réussi | 2.74 |
| `test_records.py` | Réussi | 4.13 |
| `test_reporting_transactions.py` | Réussi | 3.16 |
| `test_restore_copy.py` | Réussi | 2.4 |
| `test_review_transactions.py` | Réussi | 3.8 |
| `test_sage_intake_rc11.py` | Réussi | 2.78 |
| `test_schema_rc12.py` | Réussi | 2.19 |
| `test_team_work_rc8.py` | Réussi | 3.5 |
| `test_write_access_rc5.py` | Réussi | 3.67 |
