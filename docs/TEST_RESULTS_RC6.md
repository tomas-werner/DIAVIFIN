# Recette DIAVIFIN V1.0 RC6

Exécutée dans l'environnement de développement sur bases SQLite temporaires et données fictives. Les 24 scripts rapides ont été exécutés indépendamment, six en parallèle au maximum, avec contrôle du code de sortie. **24/24 ont terminé avec succès.** Les temps ci-dessous sont des durées de scripts, pas des mesures de performance utilisateur. PostgreSQL et le déploiement réseau réel ne sont pas testés.

| Script | Résultat | Durée (s) |
|---|---|---:|
| `test_financial_engine.js` | PASS | 0.16 |
| `test_bank_engine.js` | PASS | 0.06 |
| `test_planning_engine.js` | PASS | 0.14 |
| `test_collaboration.py` | PASS | 5.35 |
| `test_records.py` | PASS | 6.79 |
| `test_entry_controls.py` | PASS | 3.6 |
| `test_bank_transactions.py` | PASS | 4.05 |
| `test_planning_transactions.py` | PASS | 4.65 |
| `test_reporting_transactions.py` | PASS | 5.36 |
| `test_review_transactions.py` | PASS | 6.02 |
| `test_restore_copy.py` | PASS | 2.93 |
| `test_document_vault.py` | PASS | 6.26 |
| `test_login_limits.py` | PASS | 3.28 |
| `test_financial_server.py` | PASS | 8.39 |
| `test_document_review.py` | PASS | 4.56 |
| `smoke_api.py` | PASS | 3.32 |
| `test_deployment_rc4.py` | PASS | 4.05 |
| `test_encrypted_backup.py` | PASS | 3.48 |
| `test_normalized_bridge.py` | PASS | 3.07 |
| `test_load_rc4.py` | PASS | 6.27 |
| `test_mfa_rc5.py` | PASS | 4.63 |
| `test_write_access_rc5.py` | PASS | 4.15 |
| `test_migration_rc5.py` | PASS | 2.35 |
| `test_read_access_rc6.py` | PASS | 3.26 |

## Parcours navigateur ciblés

- `smoke_read_access_rc6.py` : PASS. Configuration de trois champs autorisés, portail redirigé vers le registre filtré, contrôle des réponses API, retrait de droits puis actualisation. Première exécution : attente de visibilité d'une option HTML inadéquate dans le test ; corrigée en attente de présence DOM, puis parcours réussi.
- `smoke_permissions.py` : PASS. Authentification TOTP, matrice des écritures, espace de droits personnels.
- `smoke_operations.py` : PASS. Diagnostic administrateur et actualisation.

Chromium utilise le transport de recette vers FastAPI (TestClient), et non une connexion TLS sur le réseau. Les autres parcours navigateur historiques n'ont pas tous été relancés. Les captures sont issues de données fictives.

## Vérifications RC6 ciblées

Autorisation administrative ; refus de champs inconnus, techniques et rapports dérivés ; accès approuvé uniquement ; sélection explicite ; absence des valeurs interdites dans le JSON ; omission des objets imbriqués et chaînes longues ; refus des API brutes (instantanés, registre, historique, coffre et rapports) ; refus des écritures ; isolation entre dossiers ; modification de politique dans la même session ; changement de rôle et révocation ; mode obligatoire ; restauration d'une copie et rejet d'une politique altérée ; migration additive RC5 simulée. La branche PostgreSQL du test est préparée mais non exécutée. Ce test n'est pas un audit de sécurité exhaustif.
