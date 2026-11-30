# DIAVIFIN RC10 - Rapport de recette synthétique

Exécution locale sur données fictives ; aucun accès à une base de production. Python 3.13.5, Node v22.16.0, SQLite et FastAPI TestClient, Chromium.

## Synthèse

- Scripts rapides : 28/28 réussis.
- Parcours navigateur de la liste : 13 réussis, 2 non conclusifs (délai dépassé), 4 non relancés séparément.
- La navigation HTTP réelle (smoke_shared_browser.py) est hors de ces 19 parcours et non exécutée.
- Test d’installation Windows, proxy TLS, PostgreSQL, CI GitHub et recette métier non exécutés.
- Les tests de charge in-process ne prouvent pas les performances du serveur cible.

## Scripts rapides

| Script | Résultat |
|---|---|
| `test_financial_engine.js` | PASS 0.08s |
| `test_bank_engine.js` | PASS 0.06s |
| `test_planning_engine.js` | PASS 0.13s |
| `test_collaboration.py` | PASS 3.88s |
| `test_records.py` | PASS 3.68s |
| `test_entry_controls.py` | PASS 2.67s |
| `test_bank_transactions.py` | PASS 2.33s |
| `test_planning_transactions.py` | PASS 2.39s |
| `test_reporting_transactions.py` | PASS 2.83s |
| `test_review_transactions.py` | PASS 3.22s |
| `test_restore_copy.py` | PASS 2.13s |
| `test_document_vault.py` | PASS 3.06s |
| `test_login_limits.py` | PASS 2.7s |
| `test_financial_server.py` | PASS 5.31s |
| `test_document_review.py` | PASS 3.0s |
| `smoke_api.py` | PASS 1.96s |
| `test_deployment_rc4.py` | PASS 2.32s |
| `test_encrypted_backup.py` | PASS 2.06s |
| `test_normalized_bridge.py` | PASS 2.11s |
| `test_load_rc4.py` | PASS 5.07s |
| `test_mfa_rc5.py` | PASS 3.64s |
| `test_write_access_rc5.py` | PASS 3.34s |
| `test_migration_rc5.py` | PASS 2.15s |
| `test_read_access_rc6.py` | PASS 3.13s |
| `test_business_integration_rc7.py` | PASS 3.49s |
| `test_team_work_rc8.py` | PASS 3.6s |
| `test_customization_rc9.py` | PASS 3.3s |
| `test_io_rc10.py` | PASS 2.32s |

## Parcours navigateur

| Script | Résultat |
|---|---|
| `smoke_browser.py` | NON RELANCE |
| `smoke_missions.py` | NON RELANCE |
| `smoke_studio.py` | PASS 14.23s |
| `smoke_studio_shared.py` | PASS 18.79s |
| `smoke_shared_browser_inprocess.py` | NON RELANCE |
| `smoke_records_browser.py` | NON RELANCE |
| `smoke_financial.py` | PASS 5.01s |
| `smoke_bank.py` | PASS 5.03s |
| `smoke_planning.py` | PASS 17.92s |
| `smoke_reporting.py` | PASS 4.94s |
| `smoke_review.py` | TIMEOUT 22.03s |
| `smoke_vault.py` | PASS 5.21s |
| `smoke_financial_server.py` | PASS 9.0s |
| `smoke_operations.py` | PASS 3.16s |
| `smoke_permissions.py` | PASS 5.82s |
| `smoke_read_access_rc6.py` | PASS 4.96s |
| `smoke_business_integration_rc7.py` | PASS 5.0s |
| `smoke_team_work_rc8.py` | PASS 5.5s |
| `smoke_customization_rc9.py` | TIMEOUT 22.03s |

Le test smoke_studio_shared.py avait échoué au premier passage à cause d’un sélecteur de lien historique ambigu ; il a réussi après ciblage du lien Ouvrir le dossier. Les scripts historiques analogues ont reçu le même changement mais n’ont pas été relancés séparément. Les parcours risques et personnalisation ont été interrompus après la limite de 22 secondes, sans verdict fonctionnel définitif. Les tests API correspondants ont réussi. Les préférences de navigateur du test RC9 utilisent un stockage simulé.

## Sorties des scripts rapides

### test_financial_engine.js

```text
PASS 50 inputs / 54 formulas: controls, balance/CPC/CAF, ratios, period length/contiguity, lineage, exact decimals, zero/missing, explicit mapping, currency, duplicate, nonpositive bases, diagnostics.
```

### test_bank_engine.js

```text
PASS banking parser, control, strict date/amount, zero/missing, duplicate, cheque, invoice ambiguity and totals, ranked matching, direction and partial allocation
```

### test_planning_engine.js

```text
PASS integrated statements, missing/duplicate inputs, contiguous periods, signed variance, cash forecast, debt, WACC/DCF, dated NPV/IRR and multiples.
PASS seeded Monte-Carlo reproducibility, degenerate distribution, quantiles and input guards.
```

### test_collaboration.py

```text
PASS: authentication, CSRF header, membership, reader rights, stale revisions, company boundaries, no hard deletion, approval separation, history, revocation, persistent restart
PASS: password rotation, account deactivation, independent SQLite backup
```

### test_records.py

```text
PASS: baseline migration, pagination, permission checks, concurrent disjoint row saves
PASS: atomic rollback, same-row conflict, archive/restore, audit authors, approval and immutable approved rows
PASS: stale context guard, persisted index, full index verification after mixed snapshot/delta writes
```

### test_entry_controls.py

```text
PASS business-key conflicts across stale saves, missing amount, missing parent, duplicate financial rubric, locked parent
```

### test_bank_transactions.py

```text
PASS server bank validation, dates, duplicate row, account and sign, concurrent overallocations, partial matching, statement balance submission and parent lock
```

### test_planning_transactions.py

```text
PASS planning server cross-year references, missing/invalid amounts, concurrent duplicate key, cash period, scenario horizon/lock, DCF dated flows
```

### test_reporting_transactions.py

```text
PASS RC3 reporting: reviewer-only templates, duplicate revision, frozen content, raw client capture rejected, legacy manifest stale/incomplete guard, server captures and independent workflow.
```

### test_review_transactions.py

```text
PASS RC1 API: permission, scope, balanced packages, duplicate/overallocations, deletion, scoring weight, risk bounds, dates, payment, server recalculation.
```

### test_restore_copy.py

```text
PASS restore: verified backup/candidate, original untouched, sessions revoked, no overwrite, logical mismatch rejected.
```

### test_document_vault.py

```text
PASS RC2 vault: scope, roles, saved record, bounded raw upload, key, AES-GCM, SHA-256, dedupe, withdrawal, audit, backup/restore and tamper rejection.
```

### test_login_limits.py

```text
PASS RC2 login limits: 12 concurrent failures, exactly eight processed, four blocked; anti-framing and origin policy.
```

### test_financial_server.py

```text
PASS RC3: server FI/custom KPI, missing values, access, stale revision, forged proof refused, unrelated edit stable, changed source stale, immutable capture, independent workflow and approved sources.
```

### test_document_review.py

```text
Consider using the pymupdf_layout package for a greatly improved page layout analysis.
PASS PDF native table, text, SHA256 and language restriction
PASS local OCR on synthetic image; no invented scanned table
```

### smoke_api.py

```text
OK: health, HTML, XLSX import, XLSX/DOCX/PPTX export
```

### test_deployment_rc4.py

```text
PASS RC4 TLS profile: peer/host/origin/protocol, cookie security, authenticated auxiliary tools, admin-only status, body limits, logout and fail-closed configuration.
```

### test_encrypted_backup.py

```text
PASS RC4 encrypted full backup: actual vault blob and metadata, independent keys, tag validation, tamper rejection, original intact, sessions revoked, no overwrite.
```

### test_normalized_bridge.py

```text
SKIP PostgreSQL apply: no disposable server configured
PASS RC4 normalized bridge: exact decimal, 5 tables, omitted scope, approval reset, references/duplicates/period/unit rejected, verified source.
```

### test_load_rc4.py

```text
PASS RC4 benchmark {"concurrent_editors": 8, "rounds": 3, "source_records_excluding_company": 200, "successful_writes": 24, "lost_updates": 0, "median_ms": 141.6, "p95_ms": 247.5, "max_ms": 292.3, "elapsed_s": 0.83, "scope": "SQLite; in-process HTTP API; synthetic, no TLS network or actual business load"}
```

### test_mfa_rc5.py

```text
PASS RC5 MFA: RFC vector, possession and password checks, enrollment revokes sessions, concurrent replay rejected, encrypted credential, mandatory mode, restored key verification, local reset.
```

### test_write_access_rc5.py

```text
PASS RC5 ACL: whole snapshot, atomic batch, value edits on submission, review separation, role changes, generated reports, imports/configuration, vault, strict defaults, revoked membership, restore and audit.
```

### test_migration_rc5.py

```text
PASS RC5 migration: additive create_all on RC4-shaped synthetic schema, identical data, revision, session, legacy permissions and history.
```

### test_read_access_rc6.py

```text
PASS RC6: filtered fields only, approved-only, forbidden derived/raw APIs, role/revocation/strict mode, nested/long values omitted, restoration and additive schema checks (SQLite).
```

### test_business_integration_rc7.py

```text
PASS RC7: balance/journal comparison, missing amounts, discrepancy, filtered edit scope, token tampering, wrong user, replay, revocation, locked parent, restore.
```

### test_team_work_rc8.py

```text
PASS RC8: real account assignment, roles, filtered access, permissions, deadlines, log attribution, concurrency, independent approval, return/reassign/cancel, restore tampering.
```

### test_customization_rc9.py

```text
PASS RC9: API roles, metadata shape, reserved codes, collisions, immutable definitions, optional extensions, formulas, typed custom values, stable IDs, stale revisions, preferences and restricted configuration rights.
```

### test_io_rc10.py

```text
PASS RC10: actual dimensions, missing dimension, sparse cells, blank versus zero, malformed coordinates, bounded rectangle, invalid ZIP and DTD.
PASS RC10: invalid/empty reports, bounds, XML characters, finite numbers, literal Excel strings, blank values, header-only PPTX.
```
