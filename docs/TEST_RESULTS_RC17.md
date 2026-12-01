# Recette RC17 — Données synthétiques uniquement

**36/36 scripts rapides ont réussi au terme de plusieurs passages.** Le premier lot parallèle a été interrompu au délai de l'outil après 29 résultats explicites : 28 réussis et 1 échec d'assertion de version dans `test_io_rc10.py` (attendait `2.0-rc16`). Seule l'assertion de version a été corrigée, sans changement des tests d'import/export. Les huit scripts restants, incluant la relance de l'IO, ont réussi depuis une extraction neuve du ZIP. Il ne s'agit pas d'une recette complète de tous les navigateurs ni de 36 exécutions depuis le ZIP final.

## Nouveaux contrôles

- Calendrier RC17 : 1 700 MAD de créances fictives initiales, 1 100 en retard et 600 en semaine 2 ; lettrage brouillon 400 sans réduction de l'encours ; après approbation 1 300 ouverts, 700 en retard et 600 en semaine 2. Échéance à J0, J+91 inclus, J+92 hors horizon, échéance absente, devises séparées, données inexploitables nulles, conservation du total, pagination, empreinte stable après modification hors cycle, changement après affectation, absence d'écriture du résultat, contrôle des droits.
- Dépendances : génération d'un état RC15 puis d'un rapport financier serveur, les deux à jour ; modification d'une règle de mapping rend les deux obsolètes. Les captures restent inchangées. Altération simulée du reçu SQL identifiée comme preuve incohérente. Accès filtré et hors dossier refusés.
- Chromium : parcours de consultation réelle via pont TestClient, choix de coupure, CSV téléchargé (26 lignes pour deux groupes fictifs), mise à jour après lettrage, deux dépendances obsolètes, largeur mobile 390px, aucune erreur JavaScript. Captures synthétiques. Navigation HTTP directe du navigateur non testée ; le démarrage serveur a fait l'objet d'un essai HTTP distinct.
- Serveur : lancement réel en boucle locale par `python -m backend.server`, trois pages RC15/16/17 HTTP 200, API anonyme HTTP 401. Arrêt du processus à la fin du test.
- PostgreSQL réel, RLS, transfert normalisé, Docker, recette sur les données MPI, sécurité indépendante et charge représentative : NON EXÉCUTÉS. Pas de changement de schéma ni de couverture de passerelle (12 tables). Aucun basculement production.

## Registre des scripts

| Script | Résultat | Lot |
|---|---|---|
| `test_financial_engine.js` | Réussi | Premier lot sources |
| `test_bank_engine.js` | Réussi | Premier lot sources |
| `test_planning_engine.js` | Réussi | Premier lot sources |
| `test_collaboration.py` | Réussi | Premier lot sources |
| `test_records.py` | Réussi | Premier lot sources |
| `test_entry_controls.py` | Réussi | Premier lot sources |
| `test_bank_transactions.py` | Réussi | Premier lot sources |
| `test_planning_transactions.py` | Réussi | Premier lot sources |
| `test_reporting_transactions.py` | Réussi | Premier lot sources |
| `test_review_transactions.py` | Réussi | Premier lot sources |
| `test_restore_copy.py` | Réussi | Premier lot sources |
| `test_document_vault.py` | Réussi | Premier lot sources |
| `test_login_limits.py` | Réussi | Premier lot sources |
| `test_financial_server.py` | Réussi | Premier lot sources |
| `test_document_review.py` | Réussi | Premier lot sources |
| `smoke_api.py` | Réussi | Premier lot sources |
| `test_deployment_rc4.py` | Réussi | Premier lot sources |
| `test_encrypted_backup.py` | Réussi | Premier lot sources |
| `test_normalized_bridge.py` | Réussi | Premier lot sources |
| `test_load_rc4.py` | Réussi | Premier lot sources |
| `test_mfa_rc5.py` | Réussi | Premier lot sources |
| `test_write_access_rc5.py` | Réussi | Premier lot sources |
| `test_migration_rc5.py` | Réussi | Premier lot sources |
| `test_read_access_rc6.py` | Réussi | Premier lot sources |
| `test_business_integration_rc7.py` | Réussi | Premier lot sources |
| `test_team_work_rc8.py` | Réussi | Premier lot sources |
| `test_customization_rc9.py` | Réussi | Premier lot sources |
| `test_io_rc10.py` | Réussi | Archive extraite |
| `test_sage_intake_rc11.py` | Réussi | Archive extraite |
| `test_schema_rc12.py` | Réussi | Premier lot sources |
| `test_projection_rc13.py` | Réussi | Archive extraite |
| `test_pilot_transfer_rc14.py` | Réussi | Archive extraite |
| `test_statement_builder_rc15.py` | Réussi | Archive extraite |
| `test_business_cycle_rc16.py` | Réussi | Archive extraite |
| `test_financial_automation_rc17.py` | Réussi | Archive extraite |
| `test_server_entrypoint_rc17.py` | Réussi | Archive extraite |
