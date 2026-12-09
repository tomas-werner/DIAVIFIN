# DIAVIFIN V5.0 RC05.2 — Interconnexion commerciale, comptable et bancaire

**NO-GO production.** Lot cumulatif RC05.1, sur base SQLite en mémoire et transaction physique de recette. Aucune nouvelle route HTTP, aucune modification de DDL, aucun accès Neon ni donnée réelle. Les moteurs historiques restent inchangés.

## Périmètre réalisé

- `backend/normalized_trade_chain.py` expose `prepare(c, company, login, party_id, direction)` et `report(..., expected_source_sha256=..., fiscal_year_id=None, as_of=None, aging_readback=None, bank_account_id=None, bank_readback=None)`. Ces services sont en lecture seule et réutilisent les moteurs RC02.6, RC02.7 et RC02.9. Ils rapprochent sources commerciales, allocations, écritures approuvées, reclassements validés et contreparties de trésorerie. Ils conservent les identifiants des lignes, références, numéros de chèque, dates et preuves SHA-256. Les montants sont des décimaux exacts.
- Le contrôle de lettrage utilise le contrat historique `normalized_matching.check_aging`, puis contrôle les identifiants, dates et montants des lignes du compte normal du tiers. Le compte d'avance reste distinct. Il ne vérifie ni l'authenticité du rapport importé, ni les échéances à la source, ni la réalité des approbations de lettrage. Le rapport complet fourni est contrôlé mathématiquement, mais seuls les détails du tiers sélectionné sont restitués.
- Le contrôle de rapprochement utilise `normalized_bank_reconciliation.check_report` puis compare les lignes du grand livre bancaire, la portée société/compte/exercice, les montants, les écritures, les numéros de chèque présents et les identifiants des transactions éventuellement liés à la source. Il refuse les reprises antérieures et les ouvertures bancaires non nulles dans ce lot. Le solde du compte bancaire porte sur le compte entier et non sur le seul tiers. Un écart nul ne prouve pas le rapprochement intégral.
- La situation commerciale est courante (périodes ouvertes), pas un arrêté historique. Les preuves optionnelles nécessitent un exercice et une date explicites couvrant les sources courantes. Les pièces étrangères exclues et les anomalies bloquent les preuves externes. L'absence de preuve donne `null` / `not_provided`, jamais un montant fictif nul. Les empreintes attestent la cohérence et le changement de données, pas leur authenticité.

## Relations exploitées

| Source | Relation |
| --- | --- |
| operations.party / accounting.account | Tiers et compte auxiliaire |
| operations.invoice / invoice_line / invoice_due | Document, détail, échéancier |
| treasury.payment / bank_account / cash_account | Règlement et contrepartie |
| operations.payment_allocation / credit_allocation | Affectation facture-règlement ou avoir |
| cloud4.commercial_draft_link / commercial_workflow_event | Lien source-écriture et décisions |
| accounting.journal_entry / journal_line | Journal, lignes, comptes, période, référence |
| cloud4.advance_reclass_batch / advance_reclass_item / advance_reclass_event | Reclassements, allocations et décisions |
| Contrats historiques PostgreSQL matching/bank | Restitutions fictives validées, pas de SQL exécuté |

## Recette

`python tests/test_normalized_trade_chain_rc052.py` : 60 contrôles de recette, avec approbations et reclassements effectivement exécutés dans le registre synthétique, invalidation des rapports obsolètes, refus des droits insuffisants et contrôle des cas de lettrage et rapprochement partiels. Les tests de lettrage et de banque portent sur des rapports synthétiques fournis et des contrats offline. Le lettrage et le rapprochement du pilote historique sont testés séparément. La contrepassation physique normalisée n'est pas intégrée au nouveau flux ; son contrat historique offline fait partie des régressions. Aucun rapprochement/lettrage SQL réel ne doit être déduit de ces résultats.

`python -m tools.v5_trade_chain_view docs/v5_rc05_2/RESULTAT_FICTIF.json docs/v5_rc05_2/CYCLE_COMMERCIAL_FICTIF.html` reproduit le document consultable localement. Le rendu vérifie les empreintes, échappe le contenu et interdit les ressources externes. Les données sont uniquement fictives. `docs/v5_rc05_2/RECETTE_LOCALE.json` liste les 16 scripts exécutés, dont les 15 régressions.

## Suite

RC05.3 : chaîne financière commune balance, états de synthèse, CAF, ETIC, financement et FP&A. RC05.4 : adaptateur SQL normalisé, recette PostgreSQL jetable (incluant lettrage, banque, annulation et contrepassation sur le même jeu de données, continuité d'ouverture). RC05.5 : raccordement et tests de bout en bout des fenêtres collaboratives. Aucun changement du kit SQL RC03.4.
