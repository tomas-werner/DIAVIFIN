# DIAVIFIN RC5 — Résultats de recette

**Résultat : 23/23 scripts de recette rapide terminés avec code retour nul.** Exécution locale, données exclusivement synthétiques, SQLite et FastAPI TestClient; tests JavaScript Node et OCR local. Le script de passerelle SQL couvre la préparation seulement : sa branche PostgreSQL est explicitement ignorée faute de serveur. Ce résultat n'est ni un test d'intrusion ni une certification de production.

## Nouveaux contrôles

| Test | Résultat |
|---|---|
| `test_mfa_rc5.py` | Réussite : vecteurs RFC, preuve de possession, mot de passe, code non réutilisable en concurrence, chiffrement, révocation, mode obligatoire, restauration et reset local; pas de valeur sensible renvoyée sur validation invalide. |
| `test_write_access_rc5.py` | Réussite : lot atomique et instantané, action/ famille, modification à la soumission, refus lecteur, contrôle et approbation séparés, import/configuration, rapport généré, dépôt/retrait coffre, famille personnalisée, politique conservée après changement de rôle, refus par défaut et restauration. |
| `test_migration_rc5.py` | Réussite : copie synthétique dont les deux tables RC5 ont été retirées pour reproduire le schéma RC4; recréation additive, données et historique identiques, droits compatibles. |
| `smoke_permissions.py` | Réussite : Chromium + FastAPI in-process, connexion TOTP, matrice administrateur, consultation des droits dans le dossier, aucune erreur JS détectée. |
| `smoke_operations.py` | Réussite : Chromium + FastAPI in-process, diagnostic administrateur, actualisation. |

La suite rapide a été relancée après les dernières modifications de sécurité et de restauration. Les deux parcours navigateur ciblés ont été exécutés après les dernières modifications d'interface. Les autres parcours navigateur historiques ne sont pas tous relancés dans la RC5.

## Charge synthétique

8 collaborateurs simulés, 200 lignes, 24 écritures distinctes sur 3 séries, aucune modification perdue. Résultats de cette exécution : médiane 155,6 ms; P95 393,5 ms; maximum 395,1 ms. Les résultats incluent la contention de SQLite et le transport en mémoire; ils ne permettent pas de dimensionner l'infrastructure cible. Ce benchmark est effectué en mode compatible, non avec une population TOTP et toutes les politiques strictes.

## Non exécuté / non couvert

PostgreSQL réel (serveur/driver absents), écriture normalisée, proxy HTTPS réel, scripts Windows, MFA avec authentificateur physique, SSO, test d'intrusion et confidentialité de lecture par famille, CGNC/fiscalité, données métier réelles, déploiement GitHub/Power BI. Le DDL des nouvelles tables a été compilé statiquement dans le dialecte PostgreSQL; le code de migration n'a pas été exécuté sur PostgreSQL. 

## Reproduction

`python run_recipe.py --timeout 90`, puis `python tests/smoke_permissions.py` et `python tests/smoke_operations.py` (Playwright et Chromium installés). Voir `.github/workflows/recipe.yml` pour les recettes préparées. Les résultats bruts ci-dessous ne contiennent que des données de test.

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
PASS test_collaboration.py 3.3 s

--- test_records.py
PASS: baseline migration, pagination, permission checks, concurrent disjoint row saves
PASS: atomic rollback, same-row conflict, archive/restore, audit authors, approval and immutable approved rows
PASS: stale context guard, persisted index, full index verification after mixed snapshot/delta writes
PASS test_records.py 3.2 s

--- test_entry_controls.py
PASS business-key conflicts across stale saves, missing amount, missing parent, duplicate financial rubric, locked parent
PASS test_entry_controls.py 2.0 s

--- test_bank_transactions.py
PASS server bank validation, dates, duplicate row, account and sign, concurrent overallocations, partial matching, statement balance submission and parent lock
PASS test_bank_transactions.py 2.1 s

--- test_planning_transactions.py
PASS planning server cross-year references, missing/invalid amounts, concurrent duplicate key, cash period, scenario horizon/lock, DCF dated flows
PASS test_planning_transactions.py 1.9 s

--- test_reporting_transactions.py
PASS RC3 reporting: reviewer-only templates, duplicate revision, frozen content, raw client capture rejected, legacy manifest stale/incomplete guard, server captures and independent workflow.
PASS test_reporting_transactions.py 2.6 s

--- test_review_transactions.py
PASS RC1 API: permission, scope, balanced packages, duplicate/overallocations, deletion, scoring weight, risk bounds, dates, payment, server recalculation.
PASS test_review_transactions.py 2.8 s

--- test_restore_copy.py
PASS restore: verified backup/candidate, original untouched, sessions revoked, no overwrite, logical mismatch rejected.
PASS test_restore_copy.py 1.5 s

--- test_document_vault.py
PASS RC2 vault: scope, roles, saved record, bounded raw upload, key, AES-GCM, SHA-256, dedupe, withdrawal, audit, backup/restore and tamper rejection.
PASS test_document_vault.py 2.6 s

--- test_login_limits.py
PASS RC2 login limits: 12 concurrent failures, exactly eight processed, four blocked; anti-framing and origin policy.
PASS test_login_limits.py 1.9 s

--- test_financial_server.py
PASS RC3: server FI/custom KPI, missing values, access, stale revision, forged proof refused, unrelated edit stable, changed source stale, immutable capture, independent workflow and approved sources.
PASS test_financial_server.py 4.0 s

--- test_document_review.py
Consider using the pymupdf_layout package for a greatly improved page layout analysis.
PASS PDF native table, text, SHA256 and language restriction
PASS local OCR on synthetic image; no invented scanned table
PASS test_document_review.py 2.1 s

--- smoke_api.py
OK: health, HTML, XLSX import, XLSX/DOCX/PPTX export
PASS smoke_api.py 1.8 s

--- test_deployment_rc4.py
PASS RC4 TLS profile: peer/host/origin/protocol, cookie security, authenticated auxiliary tools, admin-only status, body limits, logout and fail-closed configuration.
PASS test_deployment_rc4.py 2.3 s

--- test_encrypted_backup.py
PASS RC4 encrypted full backup: actual vault blob and metadata, independent keys, tag validation, tamper rejection, original intact, sessions revoked, no overwrite.
PASS test_encrypted_backup.py 1.9 s

--- test_normalized_bridge.py
SKIP PostgreSQL apply: no disposable server configured
PASS RC4 normalized bridge: exact decimal, 5 tables, omitted scope, approval reset, references/duplicates/period/unit rejected, verified source.
PASS test_normalized_bridge.py 1.9 s

--- test_load_rc4.py
PASS RC4 benchmark {"concurrent_editors": 8, "rounds": 3, "source_records_excluding_company": 200, "successful_writes": 24, "lost_updates": 0, "median_ms": 155.6, "p95_ms": 393.5, "max_ms": 395.1, "elapsed_s": 1.18, "scope": "SQLite; in-process HTTP API; synthetic, no TLS network or actual business load"}
PASS test_load_rc4.py 5.1 s

--- test_mfa_rc5.py
PASS RC5 MFA: RFC vector, possession and password checks, enrollment revokes sessions, concurrent replay rejected, encrypted credential, mandatory mode, restored key verification, local reset.
PASS test_mfa_rc5.py 4.4 s

--- test_write_access_rc5.py
PASS RC5 ACL: whole snapshot, atomic batch, value edits on submission, review separation, role changes, generated reports, imports/configuration, vault, strict defaults, revoked membership, restore and audit.
PASS test_write_access_rc5.py 3.9 s

--- test_migration_rc5.py
PASS RC5 migration: additive create_all on RC4-shaped synthetic schema, identical data, revision, session, legacy permissions and history.
PASS test_migration_rc5.py 2.1 s

23/23 scripts completed successfully.
Failed: []

```
