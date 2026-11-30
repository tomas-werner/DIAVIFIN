# DIAVIFIN RC4 — Résultats de recette

## Synthèse

- 20/20 scripts rapides terminés avec code 0 sur SQLite et données fictives. Le test de préparation normalisée comprend explicitement un SKIP de l'application PostgreSQL; ce dernier n'est PAS réussi.
- Diagnostic administrateur : Chromium, API FastAPI en transport in-process, actualisation et refus d'accès pour non-administrateur. Réussi. Capture `operations_center.png`.
- HTTP réel loopback : démarrage Uvicorn sur port libre, GET /api/health avec version RC4. Réussi. Port 8080 occupé dans l'environnement; aucun service précédent arrêté. Le port est désormais configurable.
- Préflight local : Python 3.13.5, Node 22.16.0, dépendances présentes, Tesseract fra/eng disponibles; aucune clé réelle configurée.
- Deux exécutions du benchmark synthétique : 8 éditeurs, 200 lignes, 24 écritures réussies, 0 perte. Mesures de la recette rapide : médiane 115,8 ms, P95 225,8 ms, maximum 226,3 ms. Il s'agit de requêtes in-process SQLite, pas de capacité de production.
- Test TLS : simulation des en-têtes du proxy et du pair loopback; aucun serveur HTTPS, certificat ou reverse proxy réel testé.
- Non exécutés : PostgreSQL (binaire, serveur, psycopg non disponibles), GitHub Actions, proxy Nginx, unité systemd, scripts Windows, recette réelle MPI, test de charge à l'échelle cible et audit de sécurité.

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
PASS test_collaboration.py 3.2 s

--- test_records.py
PASS: baseline migration, pagination, permission checks, concurrent disjoint row saves
PASS: atomic rollback, same-row conflict, archive/restore, audit authors, approval and immutable approved rows
PASS: stale context guard, persisted index, full index verification after mixed snapshot/delta writes
PASS test_records.py 2.8 s

--- test_entry_controls.py
PASS business-key conflicts across stale saves, missing amount, missing parent, duplicate financial rubric, locked parent
PASS test_entry_controls.py 2.0 s

--- test_bank_transactions.py
PASS server bank validation, dates, duplicate row, account and sign, concurrent overallocations, partial matching, statement balance submission and parent lock
PASS test_bank_transactions.py 2.2 s

--- test_planning_transactions.py
PASS planning server cross-year references, missing/invalid amounts, concurrent duplicate key, cash period, scenario horizon/lock, DCF dated flows
PASS test_planning_transactions.py 2.0 s

--- test_reporting_transactions.py
PASS RC3 reporting: reviewer-only templates, duplicate revision, frozen content, raw client capture rejected, legacy manifest stale/incomplete guard, server captures and independent workflow.
PASS test_reporting_transactions.py 2.7 s

--- test_review_transactions.py
PASS RC1 API: permission, scope, balanced packages, duplicate/overallocations, deletion, scoring weight, risk bounds, dates, payment, server recalculation.
PASS test_review_transactions.py 2.7 s

--- test_restore_copy.py
PASS restore: verified backup/candidate, original untouched, sessions revoked, no overwrite, logical mismatch rejected.
PASS test_restore_copy.py 1.7 s

--- test_document_vault.py
PASS RC2 vault: scope, roles, saved record, bounded raw upload, key, AES-GCM, SHA-256, dedupe, withdrawal, audit, backup/restore and tamper rejection.
PASS test_document_vault.py 2.5 s

--- test_login_limits.py
PASS RC2 login limits: 12 concurrent failures, exactly eight processed, four blocked; anti-framing and origin policy.
PASS test_login_limits.py 1.8 s

--- test_financial_server.py
PASS RC3: server FI/custom KPI, missing values, access, stale revision, forged proof refused, unrelated edit stable, changed source stale, immutable capture, independent workflow and approved sources.
PASS test_financial_server.py 3.6 s

--- test_document_review.py
Consider using the pymupdf_layout package for a greatly improved page layout analysis.
PASS PDF native table, text, SHA256 and language restriction
PASS local OCR on synthetic image; no invented scanned table
PASS test_document_review.py 1.8 s

--- smoke_api.py
OK: health, HTML, XLSX import, XLSX/DOCX/PPTX export
PASS smoke_api.py 1.8 s

--- test_deployment_rc4.py
PASS RC4 TLS profile: peer/host/origin/protocol, cookie security, authenticated auxiliary tools, admin-only status, body limits, logout and fail-closed configuration.
PASS test_deployment_rc4.py 2.0 s

--- test_encrypted_backup.py
PASS RC4 encrypted full backup: actual vault blob and metadata, independent keys, tag validation, tamper rejection, original intact, sessions revoked, no overwrite.
PASS test_encrypted_backup.py 1.8 s

--- test_normalized_bridge.py
SKIP PostgreSQL apply: no disposable server configured
PASS RC4 normalized bridge: exact decimal, 5 tables, omitted scope, approval reset, references/duplicates/period/unit rejected, verified source.
PASS test_normalized_bridge.py 1.8 s

--- test_load_rc4.py
PASS RC4 benchmark {"concurrent_editors": 8, "rounds": 3, "source_records_excluding_company": 200, "successful_writes": 24, "lost_updates": 0, "median_ms": 115.8, "p95_ms": 225.8, "max_ms": 226.3, "elapsed_s": 0.72, "scope": "SQLite; in-process HTTP API; synthetic, no TLS network or actual business load"}
PASS test_load_rc4.py 4.5 s

20/20 scripts completed successfully.
Failed: []

```
