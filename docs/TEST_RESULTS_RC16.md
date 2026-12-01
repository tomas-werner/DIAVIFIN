# Recette RC16 — Données synthétiques uniquement

- Premier passage complet des scripts rapides : 33/34, un échec d'assertion de version dans `test_io_rc10.py` (attendait RC15). Assertion mise à jour pour RC16, contrôles fonctionnels d'import/export inchangés ; relance ciblée réussie. Recette finale depuis une extraction neuve du ZIP avec empreintes SHA-256 vérifiées : **34/34 scripts réussis**. Seuls le présent rapport et les fichiers de livraison sont mis à jour après cette exécution ; le code et les tests restent identiques.
- `test_business_cycle_rc16.py` : succès local SQLite / TestClient : facture TTC 1 200, échéances 600 + 600 ; lettrage de 400 en attente conserve encours 1 200, approbation indépendante donne encours 800 et retard 200 à la coupure du 20/03. Avoir de 100 sur une facture de 500, paiement fournisseur de 200 sur une dette de 700. Refus des paiements en attente, tiers/sens/devise/date incompatibles, précision > 4, montants invalides, dépassement d'échéance, exercice/période clôturés, dépassement de capacité bancaire et ajout d'affectation via API générique. Test de concurrence : deux demandes même révision, une réussite et un 409 ; nouvelle tentative dépassant la capacité refusée. Test permissions filtrées et droits d'écriture. Test d'analyse de données dégradées : ligne ou taux manquant, devise incompatible, absence de total exploitable ; non assimilés à zéro. 
- `smoke_business_cycle_rc16.py` : Chromium, via pont de test vers l'API FastAPI réelle et base SQLite temporaire. Affichage du résumé, choix des pièces, création du brouillon, registre des affectations, approbation via deux comptes, actualisation des encours, détail d'échéance. Captures exclusivement fictives.
- PostgreSQL réel, RLS, transfert normalisé et recette métier : NON EXÉCUTÉS, aucun serveur, pilote psycopg ni Docker disponibles dans cet environnement.
- Aucune mise en production. Pas de test sur données réelles MPI. Pas de test de charge représentatif du cycle RC16. Pas d'extension de la passerelle ni du schéma physique.

- Essai supplémentaire distinct : affectation d’un règlement daté du 02/01/2027 à une facture de 2026 ; encours inchangé au 31/12/2026, puis réduit de 100 au 02/01/2027 après approbation. Réussi.

## Journal de la recette rapide depuis le ZIP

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
PASS test_collaboration.py 3.7 s

--- test_records.py
PASS: baseline migration, pagination, permission checks, concurrent disjoint row saves
PASS: atomic rollback, same-row conflict, archive/restore, audit authors, approval and immutable approved rows
PASS: stale context guard, persisted index, full index verification after mixed snapshot/delta writes
PASS test_records.py 3.4 s

--- test_entry_controls.py
PASS business-key conflicts across stale saves, missing amount, missing parent, duplicate financial rubric, locked parent
PASS test_entry_controls.py 2.4 s

--- test_bank_transactions.py
PASS server bank validation, dates, duplicate row, account and sign, concurrent overallocations, partial matching, statement balance submission and parent lock
PASS test_bank_transactions.py 2.3 s

--- test_planning_transactions.py
PASS planning server cross-year references, missing/invalid amounts, concurrent duplicate key, cash period, scenario horizon/lock, DCF dated flows
PASS test_planning_transactions.py 2.2 s

--- test_reporting_transactions.py
PASS RC3 reporting: reviewer-only templates, duplicate revision, frozen content, raw client capture rejected, legacy manifest stale/incomplete guard, server captures and independent workflow.
PASS test_reporting_transactions.py 2.6 s

--- test_review_transactions.py
PASS RC1 API: permission, scope, balanced packages, duplicate/overallocations, deletion, scoring weight, risk bounds, dates, payment, server recalculation.
PASS test_review_transactions.py 2.8 s

--- test_restore_copy.py
PASS restore: verified backup/candidate, original untouched, sessions revoked, no overwrite, logical mismatch rejected.
PASS test_restore_copy.py 2.1 s

--- test_document_vault.py
PASS RC2 vault: scope, roles, saved record, bounded raw upload, key, AES-GCM, SHA-256, dedupe, withdrawal, audit, backup/restore and tamper rejection.
PASS test_document_vault.py 3.1 s

--- test_login_limits.py
PASS RC2 login limits: 12 concurrent failures, exactly eight processed, four blocked; anti-framing and origin policy.
PASS test_login_limits.py 2.1 s

--- test_financial_server.py
PASS RC3: server FI/custom KPI, missing values, access, stale revision, forged proof refused, unrelated edit stable, changed source stale, immutable capture, independent workflow and approved sources.
PASS test_financial_server.py 4.6 s

--- test_document_review.py
Consider using the pymupdf_layout package for a greatly improved page layout analysis.
PASS PDF native table, text, SHA256 and language restriction
PASS local OCR on synthetic image; no invented scanned table
PASS test_document_review.py 2.2 s

--- smoke_api.py
OK: health, HTML, XLSX import, XLSX/DOCX/PPTX export
PASS smoke_api.py 1.9 s

--- test_deployment_rc4.py
PASS RC4 TLS profile: peer/host/origin/protocol, cookie security, authenticated auxiliary tools, admin-only status, body limits, logout and fail-closed configuration.
PASS test_deployment_rc4.py 2.1 s

--- test_encrypted_backup.py
PASS RC4 encrypted full backup: actual vault blob and metadata, independent keys, tag validation, tamper rejection, original intact, sessions revoked, no overwrite.
PASS test_encrypted_backup.py 1.8 s

--- test_normalized_bridge.py
SKIP PostgreSQL apply: no disposable server configured
PASS RC11 normalized bridge: exact decimal, 8 tables, omitted scope, approval reset, references/duplicates/period/unit rejected, verified source.
PASS test_normalized_bridge.py 2.0 s

--- test_load_rc4.py
PASS RC4 benchmark {"concurrent_editors": 8, "rounds": 3, "source_records_excluding_company": 200, "successful_writes": 24, "lost_updates": 0, "median_ms": 125.4, "p95_ms": 235.1, "max_ms": 289.9, "elapsed_s": 0.75, "scope": "SQLite; in-process HTTP API; synthetic, no TLS network or actual business load"}
PASS test_load_rc4.py 4.2 s

--- test_mfa_rc5.py
PASS RC5 MFA: RFC vector, possession and password checks, enrollment revokes sessions, concurrent replay rejected, encrypted credential, mandatory mode, restored key verification, local reset.
PASS test_mfa_rc5.py 2.9 s

--- test_write_access_rc5.py
PASS RC5 ACL: whole snapshot, atomic batch, value edits on submission, review separation, role changes, generated reports, imports/configuration, vault, strict defaults, revoked membership, restore and audit.
PASS test_write_access_rc5.py 3.0 s

--- test_migration_rc5.py
PASS RC5 migration: additive create_all on RC4-shaped synthetic schema, identical data, revision, session, legacy permissions and history.
PASS test_migration_rc5.py 1.8 s

--- test_read_access_rc6.py
PASS RC6: filtered fields only, approved-only, forbidden derived/raw APIs, role/revocation/strict mode, nested/long values omitted, restoration and additive schema checks (SQLite).
PASS test_read_access_rc6.py 2.6 s

--- test_business_integration_rc7.py
PASS RC7: balance/journal comparison, missing amounts, discrepancy, filtered edit scope, token tampering, wrong user, replay, revocation, locked parent, restore.
PASS test_business_integration_rc7.py 2.9 s

--- test_team_work_rc8.py
PASS RC8: real account assignment, roles, filtered access, permissions, deadlines, log attribution, concurrency, independent approval, return/reassign/cancel, restore tampering.
PASS test_team_work_rc8.py 3.1 s

--- test_customization_rc9.py
PASS RC9: API roles, metadata shape, reserved codes, collisions, immutable definitions, optional extensions, formulas, typed custom values, stable IDs, stale revisions, preferences and restricted configuration rights.
PASS test_customization_rc9.py 2.7 s

--- test_io_rc10.py
PASS RC10: actual dimensions, missing dimension, sparse cells, blank versus zero, malformed coordinates, bounded rectangle, invalid ZIP and DTD.
PASS RC10: invalid/empty reports, bounds, XML characters, finite numbers, literal Excel strings, blank values, header-only PPTX.
PASS test_io_rc10.py 2.0 s

--- test_sage_intake_rc11.py
PASS RC11: strict source format, exact decimals, net RAN, atomic balance draft, permissions, duplicate/replay, immutable receipts, provenance and changed draft detection.
PASS test_sage_intake_rc11.py 2.5 s

--- test_schema_rc12.py
PASS static DDL inventory and PostgreSQL pilot compilation; NOT PostgreSQL execution
PASS RC12 schema drift refusal (SQLite), bridge identifier and reference contracts
PASS test_schema_rc12.py 2.0 s

--- test_projection_rc13.py
PASS 12-table bridge: banking references, exact amounts, leading zeros, rejected invalid input, discrepancy manifest
SKIP PostgreSQL apply/RLS: no disposable server configured; actual SQLite query fixture only
PASS RC13 API membership, filtered denial, pagination, allowlist, stale rejection, disabled default, no write
PASS test_projection_rc13.py 2.5 s

--- test_pilot_transfer_rc14.py
PASS: full 18-table source inspection, source untouched, proof, vault, MFA and ACL verified
PASS: target emptiness, strict types/schema, tampered source refusal, exact readback, atomic rollback
PASS: post-copy fresh login, preserved MFA replay counter, data, vault, financial proof, team, isolation and concurrent writes; dialect=sqlite
PASS test_pilot_transfer_rc14.py 3.6 s

--- test_statement_builder_rc15.py
PASS RC15: complete mapping, exact balance/CPC/ESG, zero attestation, missing/duplicate/range controls, role and write policies, CAS, immutable receipt/output, FI integration, stale dependency, filtered access and restore.
PASS test_statement_builder_rc15.py 3.1 s

--- test_business_cycle_rc16.py
PASS RC16: exact TTC, approved exposure, dated allocations, scheduled dues, credit notes, customer/supplier, pending payment, generic guards, concurrency, write policies, filtered access.
PASS test_business_cycle_rc16.py 3.3 s

34/34 scripts completed successfully.
Failed: []

```
