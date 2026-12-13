# ADR-001 — Progressive modular migration (V5.1)

Status: proposed implementation, phase 1; no production authorization.
Baseline: 287df0a306aea73e7c18da94fe59fb409c583b5a.

## Decision

Keep the current FastAPI, HTML/CSS/JavaScript and PostgreSQL stack. The engineering standard is technology-agnostic. Use a modular monolith, not a rewrite. Create a domain package only when moving actual behavior. Do not duplicate source of truth or change SQL, API, authorization, data, or monetary precision as part of a structural refactor.

## Implemented phase

- Accounting: accounting framework catalogue and exact textual account-code format rules.
- Budgeting: date, amount, revision, currency and lock rules; preserve HTTP 422 mapping in the legacy adapter.
- Procurement: existing pure certificate calculator, unchanged arithmetic; old import path remains available.
- Domain packages use only Python standard-library dependencies; a CI recipe checks that boundary and compatibility.
- Existing routes, schemas, tests, frontend pages, integrations and migration history remain in place. No MPI exports or private data are committed.

## Remaining work / acceptance gates

1. Map every existing file and its callers, including dynamic imports, packaging and frontend build inputs.
2. Extract accounting and budgeting application use cases, transaction ports and repository implementations behind existing endpoints. Preserve permissions, atomicity, optimistic concurrency and exact decimal conventions.
3. Reconcile historical 19/20-table stores and normalized 162-table target; validate all 115 form mappings and historical identities in isolated environments. No automatic production cutover.
4. Migrate remaining modules one vertical slice at a time: treasury, commercial, procurement, property, taxation, risk, reporting, identity and documents.
5. Extract frontend feature modules without a framework mandate; preserve UI behavior and accessibility.
6. Isolate Neon, Cloudinary, Backblaze, Sage and Power BI adapters; verify RLS, encrypted restore and data lineage.
7. Re-run the complete reception on the exact candidate SHA, obtain independent business/security evidence and formal GO. Existing NO-GO remains in force.

No existing release evidence is attributed to the new commit. No live database or production deployment is modified.
