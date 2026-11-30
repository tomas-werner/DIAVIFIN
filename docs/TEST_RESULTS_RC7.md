# Résultats de recette RC7

**Données fictives exclusivement.** 25/25 scripts de recette rapide ont terminé avec un code de sortie 0. La branche PostgreSQL de la passerelle normalisée a été explicitement ignorée ; aucun serveur PostgreSQL réel n'était disponible. Les nouveaux tests RC7 couvrent la concordance, les données absentes, les écarts, l'équilibre des écritures, le périmètre de modification, l'altération et le rejeu de jeton, le mauvais utilisateur, le retrait des droits, le verrouillage de la version et la restauration.

Deux parcours Chromium ciblés terminés avec succès : `smoke_business_integration_rc7.py` (contrôle balance/journal, anomalies, édition filtrée, administration de la cible) et `smoke_read_access_rc6.py` (non-régression de lecture filtrée et révocation). Les réponses utilisent FastAPI en mémoire, pas une infrastructure réseau réelle. Les autres parcours navigateur historiques n'ont pas été intégralement relancés. La régénération HTML et la vérification finale de l'archive sont effectuées après la recette ; les derniers changements de libellés de version sont cosmétiques.

## Journal de recette rapide

```text

--- test_financial_engine.js
PASS 50 inputs / 54 formulas: controls, balance/CPC/CAF, ratios, period length/contiguity, lineage, exact decimals, zero/missing, explicit mapping, currency, duplicate, nonpositive bases, diagnostics.
PASS test_financial_engine.js 0.1 s

--- test_bank_engine.js
PASS banking parser, control, strict date/amount, zero/missing, duplicate, cheque, invoice ambiguity and totals, ranked matching, direction and partial allocation
PASS test_bank_engine.js 0.1 s

--- test_planning_engine.js
PASS integrated statements, missing/duplicate inputs, contiguous periods, signed variance, cash forecast, debt, WACC/DCF, dated NPV/IRR and multiples.
PASS seeded Monte-Carlo reproducibility, degenerate distribution, quantiles and input guards.
PASS test_planning_engine.js 0.1 s

--- test_collaboration.py
PASS: authentication, CSRF header, membership, reader rights, stale revisions, company boundaries, no hard deletion, approval separation, history, revocation, persistent restart
PASS: password rotation, account deactivation, independent SQLite backup
PASS test_collaboration.py 3.5 s

--- test_records.py
PASS: baseline migration, pagination, permission checks, concurrent disjoint row saves
PASS: atomic rollback, same-row conflict, archive/restore, audit authors, approval and immutable approved rows
PASS: stale context guard, persisted index, full index verification after mixed snapshot/delta writes
PASS test_records.py 3.1 s

--- test_entry_controls.py
PASS business-key conflicts across stale saves, missing amount, missing parent, duplicate financial rubric, locked parent
PASS test_entry_controls.py 2.2 s

--- test_bank_transactions.py
PASS server bank validation, dates, duplicate row, account and sign, concurrent overallocations, partial matching, statement balance submission and parent lock
PASS test_bank_transactions.py 2.3 s

--- test_planning_transactions.py
PASS planning server cross-year references, missing/invalid amounts, concurrent duplicate key, cash period, scenario horizon/lock, DCF dated flows
PASS test_planning_transactions.py 2.1 s

--- test_reporting_transactions.py
PASS RC3 reporting: reviewer-only templates, duplicate revision, frozen content, raw client capture rejected, legacy manifest stale/incomplete guard, server captures and independent workflow.
PASS test_reporting_transactions.py 2.7 s

--- test_review_transactions.py
PASS RC1 API: permission, scope, balanced packages, duplicate/overallocations, deletion, scoring weight, risk bounds, dates, payment, server recalculation.
PASS test_review_transactions.py 2.9 s

--- test_restore_copy.py
PASS restore: verified backup/candidate, original untouched, sessions revoked, no overwrite, logical mismatch rejected.
PASS test_restore_copy.py 1.8 s

--- test_document_vault.py
PASS RC2 vault: scope, roles, saved record, bounded raw upload, key, AES-GCM, SHA-256, dedupe, withdrawal, audit, backup/restore and tamper rejection.
PASS test_document_vault.py 2.6 s

--- test_login_limits.py
PASS RC2 login limits: 12 concurrent failures, exactly eight processed, four blocked; anti-framing and origin policy.
PASS test_login_limits.py 1.9 s

--- test_financial_server.py
PASS RC3: server FI/custom KPI, missing values, access, stale revision, forged proof refused, unrelated edit stable, changed source stale, immutable capture, independent workflow and approved sources.
PASS test_financial_server.py 3.7 s

--- test_document_review.py
Consider using the pymupdf_layout package for a greatly improved page layout analysis.
PASS PDF native table, text, SHA256 and language restriction
PASS local OCR on synthetic image; no invented scanned table
PASS test_document_review.py 2.0 s

--- smoke_api.py
OK: health, HTML, XLSX import, XLSX/DOCX/PPTX export
PASS smoke_api.py 1.6 s

--- test_deployment_rc4.py
PASS RC4 TLS profile: peer/host/origin/protocol, cookie security, authenticated auxiliary tools, admin-only status, body limits, logout and fail-closed configuration.
PASS test_deployment_rc4.py 1.9 s

--- test_encrypted_backup.py
PASS RC4 encrypted full backup: actual vault blob and metadata, independent keys, tag validation, tamper rejection, original intact, sessions revoked, no overwrite.
PASS test_encrypted_backup.py 1.6 s

--- test_normalized_bridge.py
SKIP PostgreSQL apply: no disposable server configured
PASS RC4 normalized bridge: exact decimal, 5 tables, omitted scope, approval reset, references/duplicates/period/unit rejected, verified source.
PASS test_normalized_bridge.py 1.7 s

--- test_load_rc4.py
PASS RC4 benchmark {"concurrent_editors": 8, "rounds": 3, "source_records_excluding_company": 200, "successful_writes": 24, "lost_updates": 0, "median_ms": 122.2, "p95_ms": 236.8, "max_ms": 280.3, "elapsed_s": 0.79, "scope": "SQLite; in-process HTTP API; synthetic, no TLS network or actual business load"}
PASS test_load_rc4.py 4.2 s

--- test_mfa_rc5.py
PASS RC5 MFA: RFC vector, possession and password checks, enrollment revokes sessions, concurrent replay rejected, encrypted credential, mandatory mode, restored key verification, local reset.
PASS test_mfa_rc5.py 3.3 s

--- test_write_access_rc5.py
PASS RC5 ACL: whole snapshot, atomic batch, value edits on submission, review separation, role changes, generated reports, imports/configuration, vault, strict defaults, revoked membership, restore and audit.
PASS test_write_access_rc5.py 3.1 s

--- test_migration_rc5.py
PASS RC5 migration: additive create_all on RC4-shaped synthetic schema, identical data, revision, session, legacy permissions and history.
PASS test_migration_rc5.py 1.7 s

--- test_read_access_rc6.py
PASS RC6: filtered fields only, approved-only, forbidden derived/raw APIs, role/revocation/strict mode, nested/long values omitted, restoration and additive schema checks (SQLite).
PASS test_read_access_rc6.py 2.6 s

--- test_business_integration_rc7.py
PASS RC7: balance/journal comparison, missing amounts, discrepancy, filtered edit scope, token tampering, wrong user, replay, revocation, locked parent, restore.
PASS test_business_integration_rc7.py 2.7 s

25/25 scripts completed successfully.
Failed: []

```
