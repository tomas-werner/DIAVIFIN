# DIAVIFIN RC9 — Résultats de recette

Tous les jeux sont fictifs. SQLite ; pas de serveur PostgreSQL disponible. Python 3.13, Node.js 22, Chromium headless. Trois processus indépendants au maximum ; tests isolés.

**27/27 scripts rapides réussis lors de la dernière exécution.**

| Script | État | Durée (s) |
|---|---|---:|
| `smoke_api.py` | PASS | 1.87 |
| `test_bank_engine.js` | PASS | 0.05 |
| `test_bank_transactions.py` | PASS | 2.93 |
| `test_business_integration_rc7.py` | PASS | 2.84 |
| `test_collaboration.py` | PASS | 4.57 |
| `test_customization_rc9.py` | PASS | 2.78 |
| `test_deployment_rc4.py` | PASS | 2.53 |
| `test_document_review.py` | PASS | 2.01 |
| `test_document_vault.py` | PASS | 2.97 |
| `test_encrypted_backup.py` | PASS | 2.02 |
| `test_entry_controls.py` | PASS | 3.12 |
| `test_financial_engine.js` | PASS | 0.07 |
| `test_financial_server.py` | PASS | 4.62 |
| `test_load_rc4.py` | PASS | 4.96 |
| `test_login_limits.py` | PASS | 2.03 |
| `test_mfa_rc5.py` | PASS | 3.33 |
| `test_migration_rc5.py` | PASS | 1.95 |
| `test_normalized_bridge.py` | PASS | 2.09 |
| `test_planning_engine.js` | PASS | 0.22 |
| `test_planning_transactions.py` | PASS | 2.71 |
| `test_read_access_rc6.py` | PASS | 2.55 |
| `test_records.py` | PASS | 4.25 |
| `test_reporting_transactions.py` | PASS | 3.42 |
| `test_restore_copy.py` | PASS | 1.9 |
| `test_review_transactions.py` | PASS | 3.1 |
| `test_team_work_rc8.py` | PASS | 2.94 |
| `test_write_access_rc5.py` | PASS | 3.22 |

## Parcours navigateur ciblé

PASS `tests/smoke_customization_rc9.py` : navigation, recherche, favoris, isolation des préférences simulées par utilisateur, prévisualisation, création de module et formulaire, renommage, extension facultative, refus de destination d'import dupliquée, invalidation de la prévisualisation modifiée, import de deux lignes et sauvegarde serveur, présentation mobile. Captures 1440 x 950 et 390 x 844.

Le premier essai HTTP avec routage Playwright a échoué avec ERR_BLOCKED_BY_ADMINISTRATOR. Le parcours a été repris via le pont de test FastAPI en mémoire, avec un objet Storage simulé. Le premier lot de régression a produit 26/27 : le test RC6 attendait des réponses identiques pour deux comptes sauf leur rôle ; la nouvelle réponse comporte user_id. L'assertion a été adaptée pour vérifier cet identifiant propre à chaque compte. Le test RC5 utilise désormais un formulaire conforme aux nouvelles contraintes au lieu d'une définition vide. La dernière exécution complète est 27/27, puis les résultats d'interface sont confirmés.

## Limites

- La branche PostgreSQL de `test_normalized_bridge.py` n'est pas exécutée sans instance jetable. La recette CI PostgreSQL demeure non exécutée.
- Aucun test réel de persistance navigateur en origine HTTP/HTTPS ni d'installation Windows, ni recette exhaustive de tous les écrans historiques.
- Pas de validation CGNC/fiscalité, pas de données réelles MPI, pas d'audit indépendant. Aucun test de charge représentatif du site.
- Aucun nouveau DDL : les changements portent sur les contrôles et l'interface. La mise à niveau de vrais catalogues historiques nécessite une recette sur copie.

## Sorties des scripts

### smoke_api.py

```text
OK: health, HTML, XLSX import, XLSX/DOCX/PPTX export
```

### test_bank_engine.js

```text
PASS banking parser, control, strict date/amount, zero/missing, duplicate, cheque, invoice ambiguity and totals, ranked matching, direction and partial allocation
```

### test_bank_transactions.py

```text
PASS server bank validation, dates, duplicate row, account and sign, concurrent overallocations, partial matching, statement balance submission and parent lock
```

### test_business_integration_rc7.py

```text
PASS RC7: balance/journal comparison, missing amounts, discrepancy, filtered edit scope, token tampering, wrong user, replay, revocation, locked parent, restore.
```

### test_collaboration.py

```text
PASS: authentication, CSRF header, membership, reader rights, stale revisions, company boundaries, no hard deletion, approval separation, history, revocation, persistent restart
PASS: password rotation, account deactivation, independent SQLite backup
```

### test_customization_rc9.py

```text
PASS RC9: API roles, metadata shape, reserved codes, collisions, immutable definitions, optional extensions, formulas, typed custom values, stable IDs, stale revisions, preferences and restricted configuration rights.
```

### test_deployment_rc4.py

```text
PASS RC4 TLS profile: peer/host/origin/protocol, cookie security, authenticated auxiliary tools, admin-only status, body limits, logout and fail-closed configuration.
```

### test_document_review.py

```text
Consider using the pymupdf_layout package for a greatly improved page layout analysis.
PASS PDF native table, text, SHA256 and language restriction
PASS local OCR on synthetic image; no invented scanned table
```

### test_document_vault.py

```text
PASS RC2 vault: scope, roles, saved record, bounded raw upload, key, AES-GCM, SHA-256, dedupe, withdrawal, audit, backup/restore and tamper rejection.
```

### test_encrypted_backup.py

```text
PASS RC4 encrypted full backup: actual vault blob and metadata, independent keys, tag validation, tamper rejection, original intact, sessions revoked, no overwrite.
```

### test_entry_controls.py

```text
PASS business-key conflicts across stale saves, missing amount, missing parent, duplicate financial rubric, locked parent
```

### test_financial_engine.js

```text
PASS 50 inputs / 54 formulas: controls, balance/CPC/CAF, ratios, period length/contiguity, lineage, exact decimals, zero/missing, explicit mapping, currency, duplicate, nonpositive bases, diagnostics.
```

### test_financial_server.py

```text
PASS RC3: server FI/custom KPI, missing values, access, stale revision, forged proof refused, unrelated edit stable, changed source stale, immutable capture, independent workflow and approved sources.
```

### test_load_rc4.py

```text
PASS RC4 benchmark {"concurrent_editors": 8, "rounds": 3, "source_records_excluding_company": 200, "successful_writes": 24, "lost_updates": 0, "median_ms": 127.0, "p95_ms": 257.8, "max_ms": 300.7, "elapsed_s": 0.92, "scope": "SQLite; in-process HTTP API; synthetic, no TLS network or actual business load"}
```

### test_login_limits.py

```text
PASS RC2 login limits: 12 concurrent failures, exactly eight processed, four blocked; anti-framing and origin policy.
```

### test_mfa_rc5.py

```text
PASS RC5 MFA: RFC vector, possession and password checks, enrollment revokes sessions, concurrent replay rejected, encrypted credential, mandatory mode, restored key verification, local reset.
```

### test_migration_rc5.py

```text
PASS RC5 migration: additive create_all on RC4-shaped synthetic schema, identical data, revision, session, legacy permissions and history.
```

### test_normalized_bridge.py

```text
SKIP PostgreSQL apply: no disposable server configured
PASS RC4 normalized bridge: exact decimal, 5 tables, omitted scope, approval reset, references/duplicates/period/unit rejected, verified source.
```

### test_planning_engine.js

```text
PASS integrated statements, missing/duplicate inputs, contiguous periods, signed variance, cash forecast, debt, WACC/DCF, dated NPV/IRR and multiples.
PASS seeded Monte-Carlo reproducibility, degenerate distribution, quantiles and input guards.
```

### test_planning_transactions.py

```text
PASS planning server cross-year references, missing/invalid amounts, concurrent duplicate key, cash period, scenario horizon/lock, DCF dated flows
```

### test_read_access_rc6.py

```text
PASS RC6: filtered fields only, approved-only, forbidden derived/raw APIs, role/revocation/strict mode, nested/long values omitted, restoration and additive schema checks (SQLite).
```

### test_records.py

```text
PASS: baseline migration, pagination, permission checks, concurrent disjoint row saves
PASS: atomic rollback, same-row conflict, archive/restore, audit authors, approval and immutable approved rows
PASS: stale context guard, persisted index, full index verification after mixed snapshot/delta writes
```

### test_reporting_transactions.py

```text
PASS RC3 reporting: reviewer-only templates, duplicate revision, frozen content, raw client capture rejected, legacy manifest stale/incomplete guard, server captures and independent workflow.
```

### test_restore_copy.py

```text
PASS restore: verified backup/candidate, original untouched, sessions revoked, no overwrite, logical mismatch rejected.
```

### test_review_transactions.py

```text
PASS RC1 API: permission, scope, balanced packages, duplicate/overallocations, deletion, scoring weight, risk bounds, dates, payment, server recalculation.
```

### test_team_work_rc8.py

```text
PASS RC8: real account assignment, roles, filtered access, permissions, deadlines, log attribution, concurrency, independent approval, return/reassign/cancel, restore tampering.
```

### test_write_access_rc5.py

```text
PASS RC5 ACL: whole snapshot, atomic batch, value edits on submission, review separation, role changes, generated reports, imports/configuration, vault, strict defaults, revoked membership, restore and audit.
```
