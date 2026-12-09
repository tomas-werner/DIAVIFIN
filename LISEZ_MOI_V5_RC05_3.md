# DIAVIFIN V5.0 RC05.3 — Interconnexion financière

**NO-GO production.** Dossier financier analytique et prévisionnel en lecture seule, sur archive annuelle fictive et base de scénarios SQLite en mémoire. Aucun DDL, route HTTP, accès Neon ou donnée réelle. Les moteurs historiques sont conservés.

## Périmètre

- `backend/normalized_finance_chain.py` : `build(c, company, login, scenario_id, period_ids, request=..., sources=..., bundle=..., forecast_request=..., parent=None)` exige une connexion de recette autorisée, rejoue intégralement le dossier annuel RC01 (journal, balance, bilan, CPC, ESG, CAF, financement, ETIC), vérifie les identités et empreintes, calcule les ratios descriptifs et le diagnostic, puis appelle le moteur FP&A RC03.4.
- `verify(...)` rejoue le rapport entier, y compris les hypothèses et les éventuelles comparaisons de budgets réalisés, et refuse un rapport altéré même si son empreinte est recalculée. Les empreintes ne sont pas des signatures.
- Passage simplifié : immobilisations nettes, BFR, trésorerie nette, dettes de financement, capitaux propres résultat inclus. Les cinq hypothèses doivent être égales aux montants de l'archive; même un bilan prévisionnel équilibré mais décalé est rejeté. Le premier mois commence le lendemain de la clôture. Les autres financements stables et passifs de trésorerie non nuls sont refusés, et nécessitent une modélisation spécifique. Aucune écriture d'ouverture créée. Les hypothèses FP&A restent déclaratives et validées dans le registre de recette.
- Ratios de liquidité, marge, financement, résultat sur capitaux propres de clôture et couverture des charges financières (pas des seuls intérêts). Dénominateurs non positifs : null. Aucun scoring automatique ni seuil sectoriel universel. Les comparatifs sans exercice précédent sont null.
- Continuité indicative par code de compte 1 à 5, avec résultat N-1 porté au 1191 ou 1199. Les écarts ne sont pas compensés. Il ne s'agit pas d'une preuve de continuité physique ni d'un contrôle des écritures d'affectation. Les deux exercices historiques de l'exemple sont indépendants : sept différences à revoir. Le financement conserve un résiduel documenté de 9 000 MAD. Les états ne sont ni certifiés ni publiables.

## Recette

`python tests/test_normalized_finance_chain_rc053.py` (62 contrôles), `python -m tools.v5_finance_chain_view docs/v5_rc05_3/RESULTAT_FICTIF.json docs/v5_rc05_3/CHAINE_FINANCIERE_FICTIVE.html`. Les 15 régressions sélectionnées sont listées dans `docs/v5_rc05_3/RECETTE_LOCALE.json`. Le rendu HTML est statique, sans réseau, avec échappement et vérification d'empreinte. La chaîne historique est rejouée à partir d'un dossier fourni, pas extraite du journal physique de RC05.2. Les tests ne constituent pas une recette PostgreSQL ou une preuve de concordance avec Neon. La liaison des fenêtres collaboratives reste prévue en RC05.5.

## Suite

RC05.4 : adaptateur de lecture SQL normalisé, isolation des droits et contrôle de parité sur PostgreSQL jetable. RC05.5 : raccordement des moteurs aux fenêtres et recette bout en bout. Les flux réels, l'ouverture physique, le lettrage, la banque, la contrepassation et les écritures du cycle commercial sur la même base normalisée restent à vérifier. Kit SQL cumulatif RC03.4 inchangé.
