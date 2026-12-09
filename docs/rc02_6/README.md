# DIAVIFIN V5.0 RC02.6 — Affectations commerciales et soldes

## Périmètre réalisé

Réutilisation des tables normalisées `operations.payment_allocation`, `operations.credit_allocation`, `operations.invoice_due`, `operations.invoice`, `operations.invoice_line`, `treasury.payment` et des règles historiques RC262. Pas de nouvelle table métier officielle. Le service `backend.normalized_commercial_allocations` fonctionne uniquement avec une transaction physique SQLite en mémoire, à partir de fixtures et de rôles fictifs Cloud4. Pas de route HTTP, ni de writer PostgreSQL.

- `create_allocation`: création d'une réservation draft par analyste autorisé, montants exacts au centime MAD, contrôle société/tiers/type/échéance/date et capacités facture/paiement/avoir, y compris les réservations draft/submitted historiques. Rejeu de la même clé et même demande par le même auteur sans nouvelle ligne ; une requête identique active sous une autre clé est refusée (consolidation/revue manuelle). Relecture de l'affectation et de sa provenance, savepoint sous transaction externe.
- `decide_allocation`: décision motivée approve/reject par reviewer/director distinct, état terminal et version 2 ; relecture de l'empreinte source et des capacités à l'approbation. Refus possible même après fermeture de période ou changement de source, pour libérer une réservation. Pas de réactivation automatique ni annulation d'une affectation validée.
- `party_balance`: situation commerciale courante par société, tiers et sens vente/achat. Restant confirmé = TTC moins affectations validées ; disponible = restant confirmé moins réservations actives. Solde commercial net = factures TTC moins règlements effectifs moins avoirs, affectés ou non. Les montants non affectés ne sont PAS certifiés en tant qu'avances CGNC. Le report expose les exclusions de devise ; il n'est pas un relevé historique, une balance âgée ni un grand livre. Aucune conversion FX, ni preuve bancaire certifiée.
- Règles prudentes reprises de RC262 : paiement à une échéance précise si échéancier ; avoir rattaché à sa facture d'origine sans échéancier ; pièces validées, paiement cleared, montant non nul et cohérent, période mensuelle ouverte à la création/approbation. Un avoir sur facture avec échéancier nécessite une règle métier supplémentaire. Les pièces non MAD ou avec change ne sont pas incluses dans les totaux ; leur présence est signalée. Les anomalies actives sont refusées et non corrigées automatiquement.
- L'intégration locale RC02.3 → RC02.4 → RC02.5 → RC02.6 vérifie qu'après approbation des écritures sources, l'affectation commerciale n'ajoute ni ne modifie les écritures/lignes. Aucun reclassement des avances 3411/4421, lettrage comptable, ou rapprochement bancaire automatique dans ce lot.

## Exécution

Depuis la racine `python tests/test_normalized_commercial_allocations_rc026.py`. Le rapport JSON détaille les assertions et les autres régressions exécutées. Les montants et identités sont fictifs. L'idempotence n'est pas une garantie contre les doublons métier non identiques. Les schémas SQLite attachés ne reproduisent pas les FK interschémas PostgreSQL.

## Suite vers la production

Le SQL candidat propose un registre de demandes et décisions relié aux tables existantes (FK société + affectation). Il est distinct des migrations officielles, termine par ROLLBACK, n'accorde aucun droit et n'est pas exécuté physiquement. Ne pas remplacer ROLLBACK par COMMIT. Le futur service PG doit réutiliser les contrôles et verrous RC261/RC262, garantir la sérialisation des capacités et des clés entre sessions, contrôler l'identité authentifiée et les droits RLS, écrire les deux tables atomiquement, revalider toutes les colonnes métier et tester les mutations des parents, les concurrences, les reprises et la traçabilité. La recette locale ne certifie pas ces points. Aucun déploiement Neon, aucune autorisation de production.

Prochain lot : rapprochement affectations commerciales / comptes auxiliaires et reclassement contrôlé des avances ; intégration budgets/réalisations et coûts de revient, puis interfaces et recette réelle.
