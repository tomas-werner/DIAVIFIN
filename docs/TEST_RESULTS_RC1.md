# Résultats de recette RC1

Données synthétiques exclusivement. Les quatre commandes ci-dessous ont terminé avec un code retour 0.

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
PASS test_planning_engine.js 0.2 s

--- test_collaboration.py
PASS: authentication, CSRF header, membership, reader rights, stale revisions, company boundaries, no hard deletion, approval separation, history, revocation, persistent restart
PASS: password rotation, account deactivation, independent SQLite backup
PASS test_collaboration.py 3.6 s

--- test_records.py
PASS: baseline migration, pagination, permission checks, concurrent disjoint row saves
PASS: atomic rollback, same-row conflict, archive/restore, audit authors, approval and immutable approved rows
PASS: stale context guard, persisted index, full index verification after mixed snapshot/delta writes
PASS test_records.py 3.0 s

--- test_entry_controls.py
PASS business-key conflicts across stale saves, missing amount, missing parent, duplicate financial rubric, locked parent
PASS test_entry_controls.py 1.9 s

--- test_bank_transactions.py
PASS server bank validation, dates, duplicate row, account and sign, concurrent overallocations, partial matching, statement balance submission and parent lock
PASS test_bank_transactions.py 1.9 s

--- test_planning_transactions.py
PASS planning server cross-year references, missing/invalid amounts, concurrent duplicate key, cash period, scenario horizon/lock, DCF dated flows
PASS test_planning_transactions.py 1.9 s

--- test_reporting_transactions.py
PASS V0.9 transactions: reviewer-only templates, duplicate revision, frozen content, stale source, viewer rejection, historical values, workflow.
PASS test_reporting_transactions.py 2.3 s

--- test_review_transactions.py
PASS RC1 API: permission, scope, balanced packages, duplicate/overallocations, deletion, scoring weight, risk bounds, dates, payment, server recalculation.
PASS test_review_transactions.py 2.7 s

--- test_restore_copy.py
PASS restore: verified backup/candidate, original untouched, sessions revoked, no overwrite, logical mismatch rejected.
PASS test_restore_copy.py 1.8 s

--- test_document_review.py
Consider using the pymupdf_layout package for a greatly improved page layout analysis.
PASS PDF native table, text, SHA256 and language restriction
PASS local OCR on synthetic image; no invented scanned table
PASS test_document_review.py 1.9 s

--- smoke_api.py
OK: health, HTML, XLSX import, XLSX/DOCX/PPTX export
PASS smoke_api.py 1.6 s

13/13 scripts completed successfully.
Failed: []
```

```text
PASS risk, scoring and calendar
PASS two packages
PASS group entry
PASS RC1 UI: risk creation, heatmap, missing values, scoring, tax/legal calendar, group package and eliminations, exports, server/browser parity.
```

```text
browser errors []
```

```text
PASS reporting UI: selection, custom KPI, template, lineage, missing, interim, archive immutability, CSV/HTML exports and portfolio.
```

PostgreSQL, tests réseau/charge, états officiels MPI et GitHub Actions : non exécutés.
