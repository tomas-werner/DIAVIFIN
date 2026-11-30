# Résultats de recette RC13

## Réellement exécuté

- Vérification CRC et manifeste SHA-256 du ZIP RC12 avant reprise des sources.
- `python tests/test_projection_rc13.py` : préparation 12 tables, deux dossiers fictifs, contrôle des références/dates/sens/précision/doublons, diagnostic de solde, conservation du chèque 000123, exclusion des formulaires non pris en charge. Requêtes relationnelles SQL exécutées sur fixture SQLite séparée ; contrôle API FastAPI réel avec pilote SQLite. Refus des accès anonymes, hors dossier, filtrés, tables non autorisées, entrées SQL arbitraires, pagination excessive, écritures et projection périmée. Conservation des identifiants et empreintes sources.
- `DIAVIFIN_RC13_BROWSER=1 python tests/test_projection_rc13.py` : parcours Chromium, transport de test vers API réelle, consultation des deux opérations fictives ; capture `normalized_projection.png`. Aucun serveur PostgreSQL utilisé.
- `python tests/test_normalized_bridge.py` : non-régression de la passerelle initiale, préparation depuis copie SQLite vérifiée, clôture et précision ; test PostgreSQL ignoré faute de serveur.
- `python tests/test_schema_rc12.py` : structure du socle, colonnes du contrat de passerelle et schéma physique pilote ; aucune exécution du DDL PostgreSQL.
- `python run_recipe.py --timeout 40` : **31/31 scripts rapides terminés avec succès** ; journal ci-dessous. Les tests conditionnels PostgreSQL sont explicitement ignorés, ils ne constituent pas des réussites PostgreSQL. Les derniers changements sur la passerelle et le registre ont aussi été vérifiés par les tests ciblés ci-dessus.
- Test de charge hérité RC4 : huit comptes simulés, 200 enregistrements hors société, 24 écritures, aucune perte lors de cet essai SQLite/API en mémoire. Médiane 131,2 ms, p95 242,4 ms ; ne préjuge pas d'une charge réelle PostgreSQL.

## Non exécuté / bloqué

PostgreSQL, psycopg et Docker ne sont pas disponibles. L'installation apt n'a pas pu aboutir (résolution DNS du dépôt Debian impossible). Aucun SQL normalisé/RLS n'a été exécuté sur PostgreSQL. Les 135 tables de cible proposées ne sont pas validées physiquement. Le transfert multi-sociétés, les retours INSERT RETURNING, la protection RLS effective et les deux connexions SQL dédiées sont préparés dans `database/recipe_projection_rc13.sh` et le workflow CI, pas certifiés. Pas de recette réseau, de mise en production, de recette MPI ni d'audit indépendant. Aucun fichier financier réel n'est inclus.

## Journal local

```text

--- test_financial_engine.js
PASS 50 inputs / 54 formulas: controls, balance/CPC/CAF, ratios, period length/contiguity, lineage, exact decimals, zero/missing, explicit mapping, currency, duplicate, nonpositive bases, diagnostics.
PASS test_financial_engine.js 0.2 s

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
PASS test_collaboration.py 3.6 s

--- test_records.py
PASS: baseline migration, pagination, permission checks, concurrent disjoint row saves
PASS: atomic rollback, same-row conflict, archive/restore, audit authors, approval and immutable approved rows
PASS: stale context guard, persisted index, full index verification after mixed snapshot/delta writes
PASS test_records.py 3.1 s

--- test_entry_controls.py
PASS business-key conflicts across stale saves, missing amount, missing parent, duplicate financial rubric, locked parent
PASS test_entry_controls.py 2.5 s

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
PASS test_review_transactions.py 3.4 s

--- test_restore_copy.py
PASS restore: verified backup/candidate, original untouched, sessions revoked, no overwrite, logical mismatch rejected.
PASS test_restore_copy.py 2.3 s

--- test_document_vault.py
PASS RC2 vault: scope, roles, saved record, bounded raw upload, key, AES-GCM, SHA-256, dedupe, withdrawal, audit, backup/restore and tamper rejection.
PASS test_document_vault.py 3.7 s

--- test_login_limits.py
PASS RC2 login limits: 12 concurrent failures, exactly eight processed, four blocked; anti-framing and origin policy.
PASS test_login_limits.py 2.3 s

--- test_financial_server.py
PASS RC3: server FI/custom KPI, missing values, access, stale revision, forged proof refused, unrelated edit stable, changed source stale, immutable capture, independent workflow and approved sources.
PASS test_financial_server.py 5.0 s

--- test_document_review.py
Consider using the pymupdf_layout package for a greatly improved page layout analysis.
PASS PDF native table, text, SHA256 and language restriction
PASS local OCR on synthetic image; no invented scanned table
PASS test_document_review.py 2.3 s

--- smoke_api.py
OK: health, HTML, XLSX import, XLSX/DOCX/PPTX export
PASS smoke_api.py 1.7 s

--- test_deployment_rc4.py
PASS RC4 TLS profile: peer/host/origin/protocol, cookie security, authenticated auxiliary tools, admin-only status, body limits, logout and fail-closed configuration.
PASS test_deployment_rc4.py 2.1 s

--- test_encrypted_backup.py
PASS RC4 encrypted full backup: actual vault blob and metadata, independent keys, tag validation, tamper rejection, original intact, sessions revoked, no overwrite.
PASS test_encrypted_backup.py 2.4 s

--- test_normalized_bridge.py
SKIP PostgreSQL apply: no disposable server configured
PASS RC11 normalized bridge: exact decimal, 8 tables, omitted scope, approval reset, references/duplicates/period/unit rejected, verified source.
PASS test_normalized_bridge.py 2.0 s

--- test_load_rc4.py
PASS RC4 benchmark {"concurrent_editors": 8, "rounds": 3, "source_records_excluding_company": 200, "successful_writes": 24, "lost_updates": 0, "median_ms": 131.2, "p95_ms": 242.4, "max_ms": 297.5, "elapsed_s": 0.81, "scope": "SQLite; in-process HTTP API; synthetic, no TLS network or actual business load"}
PASS test_load_rc4.py 4.5 s

--- test_mfa_rc5.py
PASS RC5 MFA: RFC vector, possession and password checks, enrollment revokes sessions, concurrent replay rejected, encrypted credential, mandatory mode, restored key verification, local reset.
PASS test_mfa_rc5.py 3.5 s

--- test_write_access_rc5.py
PASS RC5 ACL: whole snapshot, atomic batch, value edits on submission, review separation, role changes, generated reports, imports/configuration, vault, strict defaults, revoked membership, restore and audit.
PASS test_write_access_rc5.py 2.9 s

--- test_migration_rc5.py
PASS RC5 migration: additive create_all on RC4-shaped synthetic schema, identical data, revision, session, legacy permissions and history.
PASS test_migration_rc5.py 1.7 s

--- test_read_access_rc6.py
PASS RC6: filtered fields only, approved-only, forbidden derived/raw APIs, role/revocation/strict mode, nested/long values omitted, restoration and additive schema checks (SQLite).
PASS test_read_access_rc6.py 2.4 s

--- test_business_integration_rc7.py
PASS RC7: balance/journal comparison, missing amounts, discrepancy, filtered edit scope, token tampering, wrong user, replay, revocation, locked parent, restore.
PASS test_business_integration_rc7.py 2.8 s

--- test_team_work_rc8.py
PASS RC8: real account assignment, roles, filtered access, permissions, deadlines, log attribution, concurrency, independent approval, return/reassign/cancel, restore tampering.
PASS test_team_work_rc8.py 3.1 s

--- test_customization_rc9.py
PASS RC9: API roles, metadata shape, reserved codes, collisions, immutable definitions, optional extensions, formulas, typed custom values, stable IDs, stale revisions, preferences and restricted configuration rights.
PASS test_customization_rc9.py 2.5 s

--- test_io_rc10.py
PASS RC10: actual dimensions, missing dimension, sparse cells, blank versus zero, malformed coordinates, bounded rectangle, invalid ZIP and DTD.
PASS RC10: invalid/empty reports, bounds, XML characters, finite numbers, literal Excel strings, blank values, header-only PPTX.
PASS test_io_rc10.py 1.8 s

--- test_sage_intake_rc11.py
PASS RC11: strict source format, exact decimals, net RAN, atomic balance draft, permissions, duplicate/replay, immutable receipts, provenance and changed draft detection.
PASS test_sage_intake_rc11.py 2.5 s

--- test_schema_rc12.py
PASS static DDL inventory and PostgreSQL pilot compilation; NOT PostgreSQL execution
PASS RC12 schema drift refusal (SQLite), bridge identifier and reference contracts
PASS test_schema_rc12.py 2.2 s

--- test_projection_rc13.py
PASS 12-table bridge: banking references, exact amounts, leading zeros, rejected invalid input, discrepancy manifest
SKIP PostgreSQL apply/RLS: no disposable server configured; actual SQLite query fixture only
PASS RC13 API membership, filtered denial, pagination, allowlist, stale rejection, disabled default, no write
PASS test_projection_rc13.py 2.6 s

31/31 scripts completed successfully.
Failed: []

```
