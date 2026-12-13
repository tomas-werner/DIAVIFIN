# DIAVIFIN V5.1 — Structure réelle et nettoyage, lot comptabilité

Candidat de restructuration, NO-GO exploitation. Base du lot : 940cb4957a4eab4e5949807976ef7ad5f93e2188.

## Structure effective

- accounting/domain : référentiels, codes de comptes textuels et validation exacte des écritures/corrections, sans SQL ni HTTP.
- accounting/application : contrats de numérotation et de restitution grand livre/balance, validation de la cohérence des montants en centimes.
- accounting/infrastructure : transactions de recette PostgreSQL, contrôles de rôle, CLI. Les anciens chemins restent des entrées compatibles.
- budgeting et procurement : domain, application, infrastructure, presentation. Les routes de recette restent opt-in.
- infrastructure/providers : Cloudinary et Backblaze. Aucune activation réelle.
- frontend : organisation historique conservée ; migration par fonctionnalité encore ouverte.

## Nettoyage

Retrait de hello.ts, neon.ts, .neon, package.json et package-lock.json : amorçage d'un assistant Neon/Node distinct du runtime Python/HTML/JS. Les recherches dans les sources de l'archive applicative et les workflows n'ont pas identifié d'utilisation runtime; les anciennes mentions documentaires sont conservées comme historique. Ces fichiers restent récupérables via Git. Les exemples .env, les dépendances Python et les moteurs Node natifs sont conservés. Les guides historiques, les migrations SQL et les preuves de reprise ne sont pas supprimés, car leur conservation est contrôlée par le packaging.

## Contrôles locaux

Sur une reconstruction locale du candidat, test_accounting_boundaries_v51.py, test_cloud_journal_rc325a.py, test_normalized_numbered_journal_v5alpha.py, test_normalized_ledger_report_v5alpha.py et test_provider_boundaries_v51.py réussis. Les deux tests de numérotation/grand livre ont rejeté 46 et 37 cas invalides. Ces essais utilisent des données neutres, des mocks et du SQL statique. Ils ne constituent pas une recette physique PostgreSQL ni une preuve CI du SHA final.

## Reste à réaliser

Cartographie complète des dépendances, autres modules comptables et métier, frontend, packaging complet, recette CI sur le candidat exact, unification des sources, intégrations réelles, validation métier et sécurité, choix de l'hébergeur et autorisation GO. Voir PRODUCTION_CHECKLIST_V51.md et le dossier de mise en service V5.0. Aucun changement de schéma, données MPI, services cloud ou production.
