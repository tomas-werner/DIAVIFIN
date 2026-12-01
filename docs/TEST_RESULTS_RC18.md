# Recette RC18 — données synthétiques uniquement

**37/37 scripts rapides réussis depuis les sources RC18**, exécutés en lots parallèles indépendants. Le test historique IO attendait encore le titre RC17 ; ses deux assertions de version ont été mises à jour, sans modification des contrôles d'import/export. Le premier montage de la fixture RC18 ne contenait pas le mapping SALES nécessaire : le moteur a correctement refusé l'approbation ; la fixture a été complétée par une association explicite, sans assouplissement du contrôle.

- API RC18 : deux dossiers fictifs, mêmes identifiants locaux, huit faits uniques ; chiffres d'affaires 1 000 et 2 000, valeurs manquantes nulles, zéro explicite, valeurs négatives conservées. Un seul candidat de comparaison technique standard, KPI personnalisés isolés, devises séparées. Refus des doublons de dossier, brouillons, mauvaises versions, rapport hors dossier, accès anonyme ou hors habilitation, accès filtré, preuves altérées et sources obsolètes ; refus d'export si empreinte ou révision change. Aucun changement de révision métier lors de la consultation.
- CSV serveur : encodage BOM, huit lignes, empreinte commune, zéros numériques, valeurs manquantes vides, textes à risque de formule protégés ; pas de notes détaillées ou de données de pièce.
- Chromium RC18 via pont TestClient vers les véritables routes FastAPI : sélection de deux dossiers, affichage de huit faits, téléchargement CSV, largeur mobile 390 px, effacement des résultats et refus d'export après révocation, aucune erreur JS. Captures exclusivement synthétiques.
- Démarrage HTTP réel via `python -m backend.server` : pages RC15 à RC18 accessibles, API sans session refusée (401).
- Pas de recette de tous les parcours historiques navigateur dans ce lot. Power BI Desktop/Service, requête M/DAX, PostgreSQL réel, RLS, Docker, sécurité indépendante et recette MPI NON EXÉCUTÉS. Les tests SQL relationnels restent structurels ou utilisent SQLite. Aucun nouveau schéma.

## Registre des scripts rapides

| Script | Résultat |
|---|---|
| `test_financial_engine.js` | Réussi |
| `test_bank_engine.js` | Réussi |
| `test_planning_engine.js` | Réussi |
| `test_collaboration.py` | Réussi |
| `test_records.py` | Réussi |
| `test_entry_controls.py` | Réussi |
| `test_bank_transactions.py` | Réussi |
| `test_planning_transactions.py` | Réussi |
| `test_reporting_transactions.py` | Réussi |
| `test_review_transactions.py` | Réussi |
| `test_restore_copy.py` | Réussi |
| `test_document_vault.py` | Réussi |
| `test_login_limits.py` | Réussi |
| `test_financial_server.py` | Réussi |
| `test_document_review.py` | Réussi |
| `smoke_api.py` | Réussi |
| `test_deployment_rc4.py` | Réussi |
| `test_encrypted_backup.py` | Réussi |
| `test_normalized_bridge.py` | Réussi |
| `test_load_rc4.py` | Réussi |
| `test_mfa_rc5.py` | Réussi |
| `test_write_access_rc5.py` | Réussi |
| `test_migration_rc5.py` | Réussi |
| `test_read_access_rc6.py` | Réussi |
| `test_business_integration_rc7.py` | Réussi |
| `test_team_work_rc8.py` | Réussi |
| `test_customization_rc9.py` | Réussi |
| `test_io_rc10.py` | Réussi |
| `test_sage_intake_rc11.py` | Réussi |
| `test_schema_rc12.py` | Réussi |
| `test_projection_rc13.py` | Réussi |
| `test_pilot_transfer_rc14.py` | Réussi |
| `test_statement_builder_rc15.py` | Réussi |
| `test_business_cycle_rc16.py` | Réussi |
| `test_financial_automation_rc17.py` | Réussi |
| `test_server_entrypoint_rc17.py` | Réussi |
| `test_bi_portfolio_rc18.py` | Réussi |
