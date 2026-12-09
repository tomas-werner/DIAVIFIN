# DIAVIFIN V5.0 Alpha — Continuité bancaire et ventilation des à-nouveaux

**NO-GO production.** Lot complémentaire de recette Cloud4, sans données réelles MPI. Les migrations précédentes restent inchangées. Le build applicatif, les routes HTTP et le frontend ne sont pas modifiés. GitHub et Neon ne sont pas modifiés.

## Structure et workflow

Le lot ne crée aucune table ni aucune clé étrangère redondante. Il réutilise `cloud4.closing_request` / `closing_decision` (instantané annuel approuvé), `cloud4.opening_request` / `opening_decision` (lien des exercices et de l'écriture AN), `treasury.bank_account`, `bank_statement`, `bank_transaction`, `accounting.journal_line`, `cloud4.bank_match_request` / `bank_match_decision` et `treasury.reconciliation`. Les identifiants des mouvements originaux restent inchangés. Aucun faux relevé ni écriture de compensation supplémentaire n'est créé. Les fonctions historiques de rapport et de validation bancaires sont renommées `_legacy` et ne sont plus directement accordées aux opérateurs. Les nouvelles fonctions publiques de recette conservent leurs signatures. Réouvrir les connexions après la migration pour éviter les plans SQL historiques mis en cache.

1. La prévisualisation AN est étendue aux comptes bancaires MAD validés et associés au rapport bancaire annuel approuvé. Elle exige que l'écart de clôture banque-comptabilité soit intégralement expliqué par les résidus bancaires et comptables ; toute ligne comptable résiduelle bloquée ou tout compte bancaire non documenté empêche l'ouverture. Les contrôles de clôture, d'approbation et d'équilibre AN restent inchangés.
2. Le solde comptable bancaire AN correspond au solde du compte à la clôture N. Le solde du premier relevé N+1 correspond au solde de clôture bancaire N, même si les deux soldes sont différents.
3. Les éléments encore en circulation sont repris du rapport annuel figé : un chèque émis en N et débité en N+1, ou un encaissement bancaire N dont la comptabilisation intervient en N+1, peuvent être rapprochés avec leurs identifiants originaux. Les éléments entièrement rapprochés en N ne sont pas reportés. Les résidus sont bornés par les montants non rapprochés en N, puis par les affectations approuvées en N+1. Une demande et une approbation distinctes restent nécessaires. Le rapprochement de la ligne AN globale est interdit. Les annulations des affectations N+1 restent possibles en N+1 ; celles de N ne sont pas autorisées en N+1.
4. Le rapport de N+1 distingue les résidus reportés (date originale antérieure au début de l'exercice) et les nouveaux mouvements. Il expose `source_year_id`, `opening_entry_id`, `book_opening`, `carry_bank_net`, `carry_book_net`, en plus du contrat précédent. Le rapprochement de N+1 ne change pas le rapport historique de N. Le rapport de N est relu et comparé à la preuve approuvée ; une dérive de source bloque la continuité. La chaîne de vérifications suit les exercices précédents successifs (bornée par la plage d'années Alpha et le délai d'exécution de la recette ; performances à qualifier).
5. Les soldes de clôture sont calculés séparément : solde d'ouverture bancaire + nouveaux mouvements bancaires ; solde d'ouverture comptable + nouveaux mouvements comptables. L'écart entre les deux soldes doit égaler le résidu bancaire signé moins le résidu comptable signé. Les résidus historiques ne sont jamais ajoutés une deuxième fois au solde bancaire ou comptable.
6. `cloud4.ledger_report_opening` fournit une nouvelle présentation de la balance à six colonnes : au début de l'exercice, l'écriture AN approuvée alimente les colonnes d'ouverture plutôt que les mouvements de période ; les soldes progressifs sont recalculés. Pour un intervalle commençant après le premier jour ou sans AN approuvé, la lecture précédente est conservée. Le rapport brut `cloud4.ledger_report` est maintenu pour les instantanés de clôture et les contrôles historiques ; il inclut les écritures AN dans les mouvements du premier jour. Aucun ancien instantané n'est réécrit.

## Exemple fictif (MAD)

N : solde relevé 1 050, solde comptable 800, réception bancaire non comptabilisée +50, chèque comptabilisé non débité -200. N+1 : débit bancaire du chèque -200 et comptabilisation de la réception +50. Les deux soldes de fin deviennent 850. Une affectation partielle de 150 du chèque laisse 50 non rapprochés sur chaque côté ; l'affectation finale de 50 les solde. Les affectations ne génèrent pas d'écriture comptable. Le compte CGNC 5141 en exemple est illustratif ; le plan réel reste à valider.

## Installation en recette seulement

Installer le fichier `integrations/neutral/v5_bank_continuity/01_INSTALL_RECETTE.sql` après les migrations Cloud4 et tous les lots V5 Alpha jusqu'aux à-nouveaux. Cette migration transactionnelle non rejouable vérifie le nom de la base de recette isolée et PostgreSQL >=15. Ne pas exécuter sur une branche Neon réelle ni sur une base pilote. Aucun mot de passe n'est fourni.

```
python tests/test_normalized_bank_continuity_v5alpha.py
python -m tools.recipe_postgres_rc301 --execute --profile cloud-journal
python -m backend.normalized_bank_reconciliation --recipe-only --input integrations/neutral/v5_bank_continuity/02_REPORT.example.json
python -m backend.normalized_ledger_report --recipe-only --opening-columns --input integrations/neutral/v5_bank_continuity/04_LEDGER.example.json
```

Les JSON sont des exemples synthétiques : remplacer les IDs par ceux de la recette. Le scénario physique prépare une société fictive, réalise une clôture annuelle, génère l'ouverture bancaire, rapproche les résidus dans les deux sens, teste les montants partiels et excessifs, la préservation de l'historique, l'annulation, le refus de rapprocher AN et l'écart du premier relevé. Les tests locaux vérifient les contrats Python et des marqueurs SQL, pas le moteur PostgreSQL.

## Limites / décisions

- Uniquement MAD, comptes bancaires actifs avec une correspondance comptable unique, ouverture N+1 approuvée par le lot normalisé. Les nouveaux comptes bancaires absents de l'instantané N, les clôtures présentant un écart historique non expliqué, les reports avec devise ou dimensions analytiques, les écritures de résultat non soldées et les reprises d'exercices déjà commencés restent hors périmètre. Aucun report bancaire sans preuve de clôture.
- Les demandes peuvent être préparées sur des relevés validés dont le premier solde concorde ; le rapport de clôture exige une couverture complète et continue des relevés. Les écritures et opérations bancaires de N ne sont pas déverrouillées. Le verrou transversal qui impose AN avant toute écriture N+1, l'affectation du résultat et le circuit de correction AN ne sont pas fournis. La génération du bilan/CPC/ESG/tableau de financement/ETIC et l'intégration HTTP/frontend restent à réaliser.
- Aucun test de performance multi-exercices ni de charge sur une base réelle. La recette PostgreSQL physique n'a pas été exécutée dans cet environnement (Docker, psql et psycopg manquants). Les fonctions PL/pgSQL ne sont pas validées physiquement. Ne pas autoriser la mise en production.
