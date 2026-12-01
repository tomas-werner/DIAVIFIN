# DIAVIFIN V3.0 — RC32.3C | Passage fiscal IS documentaire

**Recette locale ciblée ; NO-GO production.** Le registre pilote reste la source maître. Ce module est un papier de travail fiscal, pas une liquidation légale ni une déclaration.

## Livrable et accès

Depuis l'interface serveur FastAPI : **Analyse financière avancée → Passage fiscal IS** (`/workspace/{workspace_id}/income-tax`). Sélectionner un reçu RC15 annuel en MAD, dont la balance, le mapping et les états sont recalculés et vérifiés par le serveur. Le statut d'approbation est affiché ; le reçu reste analytique. Le bundle HTML autonome ne comporte pas ce service.

- `backend/income_tax_review.py` : moteur de passage fiscal et export, en lecture seule. Contrôle des accès au dossier complet et de la révision. La charge globale d'impôts sur les résultats (DF_TAX) est neutralisée par le passage du résultat net au résultat avant impôt. L'identité avec les résultats exploitation, financier et non courant est vérifiée.
- `POST /api/collab/workspaces/{wid}/financial-analysis/income-tax` : `revision`, `receipt_id`, `scope_reference`, `confirm_scope`, `adjustments`, `adjustment_reference`, `loss_used`, `ordinary_rule_code`, `minimum_tax`, `gross_tax`, `gross_basis`, `advances`. Références documentaires explicites ; aucune modification du registre.
- Les réintégrations et déductions portent un code unique (insensible à la casse), un libellé, une nature (`addback` / `deduction`), un montant non négatif et une référence. Un rattachement facultatif `account_id` à un compte du reçu est disponible par API ; l'écran permet la saisie documentaire sans rattachement. Le moteur refuse un rattachement à la rubrique TAX déjà neutralisée. Les autres ajustements restent déclaratifs, sous attestation de non-double-compte. La liste peut être absente (`null`) ou vide (`[]`), ce dernier cas exigeant une référence de la liste. Maximum 500 lignes.
- Les montants sont des chaînes décimales non négatives (12 chiffres avant la virgule, 4 après au maximum, séparateur point). Les montants calculés sont signés et restitués à quatre décimales (arrondi HALF_UP). Les valeurs manquantes ne deviennent pas zéro. Les déficits antérieurs imputés doivent être justifiés et ne peuvent excéder le résultat fiscal documentaire positif du scénario ; aucune validation de leur disponibilité ou de leur report légal.
- `ordinary_rule_code` sélectionne une règle IS existante, du profil documenté couvrant tout l'exercice. Une règle dont la date ne couvre pas l'exercice entier est rejetée. Un taux nul explicite est accepté ; une règle documentaire sans taux ne produit aucun scénario chiffré. Le scénario calcule le produit du taux unique et du maximum entre zéro et le résultat après imputation. Il ne gère pas les seuils, tranches, régimes dérogatoires ou conditions légales. Aucun taux légal préchargé.
- La cotisation minimale est saisie en montant avec référence, non calculée. L'impôt brut retenu est également déclaré, avec `gross_basis` (`ordinary`, `minimum`, `other`). Aucun maximum automatique. Écart avec le candidat choisi, signalement du brut inférieur à la cotisation minimale déclarée et écart indicatif avec la rubrique globale des impôts comptables. Un solde négatif ne représente pas un droit à remboursement. Les acomptes et imputations sont un total documentaire, pas des paiements rapprochés avec la banque.
- `POST /api/collab/workspaces/{wid}/financial-analysis/income-tax-export` : mêmes paramètres et `expected_digest`, `dataset` (`summary`, `adjustments`, `json`). Recalcul côté serveur, rejet d'une révision ou empreinte obsolète. CSV UTF-8 BOM, séparateur point-virgule, protection des textes contre les formules. Le JSON conserve les réserves et la règle choisie. Les champs `published`, `tax_return_eligible` et `legal_applicability_verified` valent toujours `false`. `arithmetic_complete` signifie seulement que les opérandes attendus sont renseignés, pas que le résultat est concordant ; `selected_candidate_matches` distingue concordance, divergence et comparaison impossible.

## Exemple fictif testé (aucun taux légal)

RC15 : résultat net 550 MAD, impôt sur les résultats 50 MAD, résultat avant impôt 600 MAD. Réintégrations 100, déductions 50, déficit imputé 100, résultat fiscal après imputation 550. Taux fictif de recette 0,1234 (12,34 %), scénario IS 67,87 ; minimum documenté 75 ; brut retenu 67,87 ; acomptes 80 ; solde documentaire -12,13 MAD. Le brut inférieur au minimum déclaré et l'écart avec l'impôt comptable restent signalés. Le taux n'est pas une recommandation fiscale.

## Recette et installation

Décompresser dans un dossier neuf et isolé, puis :

```sh
python -m tools.verify_release
python tests/test_income_tax_review_rc323c.py
python tests/smoke_income_tax_review_rc323c.py
python -m tools.audit_rc312
python -m tools.recipe_postgres_rc301 --execute --profile income-tax-review
```

Pour MPI, ajouter `--private` à verify_release ; ne pas diffuser cette archive hors du périmètre autorisé. Voir les guides précédents pour l'installation du serveur. Les 14 scripts ciblés (dont 3 Chromium) et l'audit statique avec bundle privé ont réussi ; aucun saut explicite de test dans ces scripts. Les 34 profils PostgreSQL restent bloqués par Docker, psql, psycopg et socket Docker indisponibles. Les 44 fichiers de `database` restent inchangés. Aucune nouvelle table. Deux routes API et une route d'interface ajoutées.

## Réserves et étapes suivantes

Pas de moteur réglementaire IS, de sélection automatique des taux, de calcul des seuils, de calcul de la cotisation minimale, de registre des déficits par millésime, de déduction ou d'imputation validée, de rapprochement bancaire des acomptes, de calcul des échéances, de sauvegarde/validation du dossier fiscal, d'écriture comptable ni de télé-déclaration. Les justificatifs sont des références saisies, non des pièces indépendamment vérifiées. Le moteur dépend des états RC15 et de leurs mappings documentés, non certifiés. Les 16 écarts de réception restent ouverts ; aucune mise en production autorisée. Prochaine étape RC32.3D : retenues à la source documentaires, rapprochement des montants et justificatifs.
