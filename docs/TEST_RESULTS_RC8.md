# Recette RC8

Données fictives exclusivement. 26 scripts rapides ont terminé avec code 0 en deux lots parallèles (3 travailleurs). Cela comprend trois moteurs JavaScript et 23 scripts Python. Branche PostgreSQL de la passerelle normalisée ignorée faute d'instance jetable. La nouvelle recette PostgreSQL n'a pas été exécutée.

Le parcours `smoke_team_work_rc8.py` est réussi dans Chromium avec pont vers l'API FastAPI en mémoire : affectation, filtre personnel, saisie du temps, soumission et approbation. Captures inspectées. La migration additive a été vérifiée séparément sur un schéma SQLite synthétique : DDL manuel, retrait des nouvelles tables puis création automatique, nombre de lignes du registre conservé. Tous les anciens parcours navigateur n'ont pas été relancés. Les derniers ajustements de libellés RC8 et de documentation sont cosmétiques.

## Résultats détaillés

```text
--- test_financial_engine.js (0.1s) exit 0
PASS 50 inputs / 54 formulas: controls, balance/CPC/CAF, ratios, period length/contiguity, lineage, exact decimals, zero/missing, explicit mapping, currency, duplicate, nonpositive bases, diagnostics.

--- test_bank_engine.js (0.1s) exit 0
PASS banking parser, control, strict date/amount, zero/missing, duplicate, cheque, invoice ambiguity and totals, ranked matching, direction and partial allocation

--- test_planning_engine.js (0.1s) exit 0
PASS integrated statements, missing/duplicate inputs, contiguous periods, signed variance, cash forecast, debt, WACC/DCF, dated NPV/IRR and multiples.
PASS seeded Monte-Carlo reproducibility, degenerate distribution, quantiles and input guards.

--- test_collaboration.py (4.0s) exit 0
PASS: authentication, CSRF header, membership, reader rights, stale revisions, company boundaries, no hard deletion, approval separation, history, revocation, persistent restart
PASS: password rotation, account deactivation, independent SQLite backup

--- test_records.py (3.8s) exit 0
PASS: baseline migration, pagination, permission checks, concurrent disjoint row saves
PASS: atomic rollback, same-row conflict, archive/restore, audit authors, approval and immutable approved rows
PASS: stale context guard, persisted index, full index verification after mixed snapshot/delta writes

--- test_entry_controls.py (2.7s) exit 0
PASS business-key conflicts across stale saves, missing amount, missing parent, duplicate financial rubric, locked parent

--- test_bank_transactions.py (2.5s) exit 0
PASS server bank validation, dates, duplicate row, account and sign, concurrent overallocations, partial matching, statement balance submission and parent lock

--- test_planning_transactions.py (2.4s) exit 0
PASS planning server cross-year references, missing/invalid amounts, concurrent duplicate key, cash period, scenario horizon/lock, DCF dated flows

--- test_reporting_transactions.py (3.2s) exit 0
PASS RC3 reporting: reviewer-only templates, duplicate revision, frozen content, raw client capture rejected, legacy manifest stale/incomplete guard, server captures and independent workflow.

--- test_review_transactions.py (3.2s) exit 0
PASS RC1 API: permission, scope, balanced packages, duplicate/overallocations, deletion, scoring weight, risk bounds, dates, payment, server recalculation.

--- test_restore_copy.py (1.9s) exit 0
PASS restore: verified backup/candidate, original untouched, sessions revoked, no overwrite, logical mismatch rejected.

--- test_document_vault.py (3.8s) exit 0
PASS RC2 vault: scope, roles, saved record, bounded raw upload, key, AES-GCM, SHA-256, dedupe, withdrawal, audit, backup/restore and tamper rejection.

--- test_login_limits.py (2.6s) exit 0
PASS RC2 login limits: 12 concurrent failures, exactly eight processed, four blocked; anti-framing and origin policy.

--- test_financial_server.py (5.3s) exit 0
PASS RC3: server FI/custom KPI, missing values, access, stale revision, forged proof refused, unrelated edit stable, changed source stale, immutable capture, independent workflow and approved sources.

--- test_document_review.py (2.4s) exit 0
Consider using the pymupdf_layout package for a greatly improved page layout analysis.
PASS PDF native table, text, SHA256 and language restriction
PASS local OCR on synthetic image; no invented scanned table

--- smoke_api.py (1.9s) exit 0
OK: health, HTML, XLSX import, XLSX/DOCX/PPTX export

--- test_deployment_rc4.py (2.4s) exit 0
PASS RC4 TLS profile: peer/host/origin/protocol, cookie security, authenticated auxiliary tools, admin-only status, body limits, logout and fail-closed configuration.

--- test_encrypted_backup.py (2.1s) exit 0
PASS RC4 encrypted full backup: actual vault blob and metadata, independent keys, tag validation, tamper rejection, original intact, sessions revoked, no overwrite.

--- test_normalized_bridge.py (2.1s) exit 0
SKIP PostgreSQL apply: no disposable server configured
PASS RC4 normalized bridge: exact decimal, 5 tables, omitted scope, approval reset, references/duplicates/period/unit rejected, verified source.

--- test_load_rc4.py (5.6s) exit 0
PASS RC4 benchmark {"concurrent_editors": 8, "rounds": 3, "source_records_excluding_company": 200, "successful_writes": 24, "lost_updates": 0, "median_ms": 162.8, "p95_ms": 385.7, "max_ms": 395.8, "elapsed_s": 1.13, "scope": "SQLite; in-process HTTP API; synthetic, no TLS network or actual business load"}

--- test_mfa_rc5.py (4.2s) exit 0
PASS RC5 MFA: RFC vector, possession and password checks, enrollment revokes sessions, concurrent replay rejected, encrypted credential, mandatory mode, restored key verification, local reset.

--- test_write_access_rc5.py (3.8s) exit 0
PASS RC5 ACL: whole snapshot, atomic batch, value edits on submission, review separation, role changes, generated reports, imports/configuration, vault, strict defaults, revoked membership, restore and audit.

--- test_migration_rc5.py (2.0s) exit 0
PASS RC5 migration: additive create_all on RC4-shaped synthetic schema, identical data, revision, session, legacy permissions and history.

--- test_read_access_rc6.py (2.9s) exit 0
PASS RC6: filtered fields only, approved-only, forbidden derived/raw APIs, role/revocation/strict mode, nested/long values omitted, restoration and additive schema checks (SQLite).

--- test_business_integration_rc7.py (3.0s) exit 0
PASS RC7: balance/journal comparison, missing amounts, discrepancy, filtered edit scope, token tampering, wrong user, replay, revocation, locked parent, restore.

--- test_team_work_rc8.py (3.1s) exit 0
PASS RC8: real account assignment, roles, filtered access, permissions, deadlines, log attribution, concurrency, independent approval, return/reassign/cancel, restore tampering.


PASS RC8 Chromium: manager assignment, personal queue, time entry, submission and reviewer approval.
PASS additive RC7 synthetic schema: manual SQL and automatic create_all preserve records.
```
