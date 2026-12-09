# DIAVIFIN V5.0 Alpha — États de synthèse normalisés (lot 12)

**NO-GO production.** Lot de recette synthétique, modèle analytique général CGNC, avant solde des comptes de résultat. Aucun chiffre officiel, aucune écriture de clôture ni affectation du résultat n'est créé. Pas de modification de Neon, GitHub, du frontend ni des routes HTTP.

## Architecture et relations

- `core.company` → `core.fiscal_year` → `core.period` → `accounting.journal_entry` → `accounting.journal_line` → `accounting.account`.
- `accounting.mapping_rule` → `accounting.account` (clé société + compte) : version, dates de validité, rubrique, signe, ratio, état de validation et version de ligne. Une seule règle validée couvrant toute la période, pour chaque compte avec ouverture ou mouvements, même si le solde de fin est nul. Aucun mapping automatique par préfixe pour le calcul financier ; classe, rubrique et signe contrôlés. Les comptes 8/9 et les ventilations multiples sont hors périmètre de ce lot. Le plan et la correspondance réels doivent être validés par un comptable.
- `cloud4.ledger_report_opening` fournit une balance à six colonnes avec à-nouveaux et mouvements, exclusivement depuis les écritures postées validées. `cloud4.statement_source` lit les comptes utilisés et les règles de la version sélectionnée. L'accès exige un login individuel, un périmètre société et un rôle analyste/responsable/direction/auditeur ; aucun droit d'écriture n'est ajouté. Lecture du backend dans une transaction REPEATABLE READ et contrôle du rapport détaillé au centime.
- `backend.normalized_statements` réutilise les 31 rubriques du constructeur historique `backend.statement_builder`, sans créer de seconde table de mapping. Les agrégats sont calculés en centimes entiers. Chaque compte conserve l'identifiant de règle, sa version, sa rubrique et ses six montants ; une empreinte SHA-256 du rapport source et des règles accompagne le brouillon. Une empreinte seule ne constitue pas un archivage immuable ni une signature.
- Les tables existantes `accounting.balance_snapshot`, `accounting.balance_line`, `accounting.statement_snapshot`, `accounting.statement_line`, `accounting.analysis_basis` sont réservées au futur circuit de publication et de sélection de la source officielle. Ce lot ne les remplit pas et n'invente aucune nouvelle base métier.

## Sorties de recette

| Sortie | Périmètre |
|---|---|
| Bilan | Masses nettes, actif/passif, capitaux propres résultat inclus, total et écart |
| CPC | Produits et charges d'exploitation, financiers, non courants, résultat avant impôts et résultat net |
| ESG | Marge commerciale, production, consommation, VA, EBE, résultats |
| Masses financières | FP, AI, FRF, AC, PC, BFG, TA, TP, TN ; contrôle FRF - BFG = TN |
| Tableau de financement | Sur deux exercices annuels consécutifs de la même société, avec attestation de comparabilité et mêmes rubriques pour comptes communs : variations nettes, emplois/ressources, contrôle d'équilibre. Les masses et sous-totaux ne s'additionnent pas. Flux bruts non calculés. |
| ETIC | Lignes comptables indicatives pour immobilisations, amortissements, provisions, créances et dettes, avec liste des preuves documentaires à obtenir. Pas de génération réglementaire. |

Le calcul est refusé pour un mapping incomplet, dupliqué, non validé, expiré, partiel ou incompatible avec les classes, pour une balance déséquilibrée ou pour un solde d'ouverture sur un compte de résultat. Une attestation de source avant solde des comptes de résultat est obligatoire ; les journaux explicitement identifiés de clôture/résultat et la classe 8 avec mouvements sont bloqués. Ces contrôles ne détectent pas toutes les clôtures saisies en OD : l'attestation doit être contrôlée humainement. Une rubrique sans compte affecté vaut zéro dans le périmètre des seules écritures présentes ; cela ne prouve pas l'exhaustivité de la comptabilité.

## Installation en recette uniquement

Installer le fichier `integrations/neutral/v5_statements/01_INSTALL_RECETTE.sql` après les migrations Cloud4 et tous les lots Alpha jusqu'à la continuité bancaire, sur une base synthétique PostgreSQL >=15 nommée `diavifin_test_normalized_cloud4` (ou suffixe autorisé). Le script est transactionnel mais non rejouable : il crée une fonction et un rôle. Ne pas exécuter sur une branche Neon réelle ni une base pilote.

```
python tests/test_normalized_statements_v5alpha.py
python -m tools.recipe_postgres_rc301 --execute --profile cloud-journal
python -m backend.normalized_statements --recipe-only --input integrations/neutral/v5_statements/02_REPORT.example.json
python -m backend.normalized_statements --recipe-only --input integrations/neutral/v5_statements/03_COMPARISON.example.json
```

Les IDs et références des JSON sont des exemples fictifs, à remplacer uniquement dans le cadre de la recette. Le scénario physique crée une société de test et un auditeur habilité, poste des écritures équilibrées, vérifie le bilan et le résultat, refuse la consultation inter-société et les règles manquantes/expirées. Les contrôles locaux ne valident pas la syntaxe/exécution PL/pgSQL.

## Limites et prochaine étape

- Bilan/CPC/ESG analytiques agrégés, non formulaires réglementaires exhaustifs (pas de colonnes brut/amortissements/net ventilées, pas de modèle sectoriel ou simplifié). Le référentiel CGNC réel, les comptes mixtes et la non-compensation doivent être revus ; le rapport n'est pas une certification.
- Le tableau de financement exige les flux stables documentés et la CAF. Les variations nettes ne permettent pas de les déduire. Les annexes ETIC exigent les échéanciers contractuels, registres, engagements, méthodes et pièces. CAF, autofinancement, affectation du résultat : volontairement non calculés.
- Aucune édition officielle ou publication automatique dans `accounting.statement_snapshot`. Les règles doivent être provisionnées dans `accounting.mapping_rule` via un circuit de recette contrôlé. Pas de nouvel éditeur de mapping, ni de workflow d'approbation du rapport. Écritures de résultat, affectation du résultat N+1, réouverture et export applicatif restent à développer. Le plafond hérité de 10 000 lignes par rapport demeure.
- Recette physique bloquée faute de Docker, psql et psycopg. Les tests locaux sur contrats et calculs ne valident pas PostgreSQL/Neon. Le build applicatif reste RC22, le lot est une extension V5.0 Alpha non raccordée.
