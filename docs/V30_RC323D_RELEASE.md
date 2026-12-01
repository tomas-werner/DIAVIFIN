# DIAVIFIN V3.0 — RC32.3D | Retenues à la source documentaires

**Recette locale ciblée ; NO-GO production.** Le registre pilote demeure la source maître. Ce module est un papier de travail, sans liquidation réglementaire, télé-déclaration, écriture ou sauvegarde du brouillon fiscal.

## Accès et périmètre

Depuis le serveur FastAPI : **Référentiel comptable & contrôle TVA → Retenues à la source**, ou **Analyse financière avancée → Retenues à la source** (`/workspace/{workspace_id}/withholding-review`). Le bundle HTML autonome reste inchangé et ne propose pas ce service.

- Sélectionner l'exercice, la période de virement, confirmer le périmètre et renseigner sa référence, charger les candidats puis ajouter les opérations. Les contrôles définitifs sont réalisés côté serveur.
- Une facture fournisseur ordinaire et un seul paiement sortant effectif approuvé, en MAD, pour le même tiers et le même exercice. Facture et lignes approuvées ; date du paiement dans la période. Le virement doit correspondre exactement à une opération bancaire unique, approuvée, sur relevé et compte bancaire approuvés. Une unique affectation active approuvée et valide doit relier intégralement ce paiement net à cette facture. Avoirs, autres affectations, paiements multiples, règlements non bancaires, devises et exercices antérieurs exclus.
- La comparaison TTC = net bancaire + retenue déclarée suppose une opération de solde complet explicitement attestée. Le moteur n'infère ni le fait générateur ni les droits et obligations fiscaux. La retenue n'est pas une affectation commerciale additionnelle ; l'encours fournisseur n'est pas modifié.
- L'assiette, la retenue, la retenue comptabilisée et le versement sont des montants déclarés accompagnés d'une référence documentaire. Pas de rapprochement autonome avec les comptes de retenue ni la banque pour le versement fiscal. Référence de versement positive unique par ligne, sans ventilation automatique d'un bordereau commun. Montants non négatifs en chaînes décimales jusqu'à quatre décimales, plafonnés par le TTC de la facture dans ce périmètre. Maximum 200 opérations ; aucun montant absent converti en zéro. Totaux inconnus si une composante manque.
- Le code RAS est choisi explicitement dans le référentiel versionné ; la règle applicable à la date bancaire est résolue sans repli automatique. Cette date est une convention documentaire, pas un fait générateur fiscal légal. Le scénario assiette × taux utilise un arrondi HALF_UP à quatre décimales. Une règle documentaire sans taux ne produit aucun montant candidat. Aucun taux réglementaire préchargé. Les bases et taux ne sont pas juridiquement validés.
- Écarts signés : `gross_gap = net + retenue - TTC`, `rate_gap = retenue - scénario`, `book_gap = comptabilisée - retenue`, `outstanding = retenue - versement`. Le dernier n'est ni une dette ni une créance certifiée. Concordance documentaire ne signifie pas exhaustivité ou conformité fiscale. Les flags `workpaper_complete`, `legal_applicability_verified`, `tax_return_eligible` et `published` restent faux.

## Contrat technique

- `backend/withholding_review.py` : moteur en lecture seule, accès intégral au dossier exigé, contrôle de révision et empreinte SHA-256. Les dossiers soumis à des restrictions de lecture ne peuvent pas exploiter ce service global.
- `POST /api/collab/workspaces/{wid}/accounting-reference/withholding-review` : `revision`, `year_id`, `start`, `end`, `scope_reference`, `confirm_scope`, `items` (chaque ligne contient `invoice_id`, `payment_id`, `operation_reference`, `rule_code` facultatif, `basis`, `withheld`, `booked`, `remitted` facultatifs, chacun sous la forme `{amount, reference}`). Les deux pièces et le règlement doivent être déjà enregistrés dans le cycle commercial.
- `POST /api/collab/workspaces/{wid}/accounting-reference/withholding-export` : mêmes paramètres + `expected_digest` et `dataset` (`items`, `issues`, `json`). Le serveur recalcule l'ensemble et refuse une révision ou une empreinte obsolète. CSV UTF-8 BOM, point-virgule et protection des textes contre les formules. Le JSON conserve les règles et réserves. Pas de mutation du registre métier.
- `frontend/withholding_review.html` : sélection des sources candidates, ajout/retrait de lignes, écarts et exports. Les données changées invalident le résultat affiché.
- Aucune migration DDL : les 44 fichiers du dossier `database` sont inchangés. Deux routes API et une interface ajoutées. Les tests RC32.3B, C et D ont été inscrits dans le lanceur local général.

## Exemple fictif vérifié

Facture TTC 600 MAD ; virement 538,30 ; retenue déclarée 61,70 ; assiette 500 ; taux de recette 12,34 % (fictif, non légal) ; scénario 61,70 ; montant comptabilisé déclaré 61,70 ; versement déclaré 60. Le TTC est rapproché, le scénario et le montant comptabilisé concordent, mais le solde documentaire est de 1,70 MAD. L'encours commercial reste 61,70 MAD ; aucune écriture ou liquidation n'est créée. Les tests couvrent également le zéro explicite, les absences, les agrégats sur deux factures, les doublons, les dates, les habilitations et cinq corruptions simulées des sources.

## Recette et installation

Décompresser dans un dossier neuf et isolé, puis :

```sh
python -m tools.verify_release
python tests/test_withholding_review_rc323d.py
python tests/smoke_withholding_review_rc323d.py
python -m tools.audit_rc312
python -m tools.recipe_postgres_rc301 --execute --profile withholding-review
```

Pour MPI, ajouter `--private` à verify_release ; ne pas diffuser hors périmètre autorisé. Voir les guides précédents pour installer le serveur. 14 scripts ciblés réussis dont 3 Chromium, aucun saut explicite ; audit structurel privé et général réussi. Le profil PostgreSQL est préparé, 0/35 profils réels exécutés : Docker, psql, psycopg et socket Docker absents. Les tests sont synthétiques, non une recette métier de MPI, et les tests Chromium sont effectués avec transport HTTP simulé vers le client de test.

## Réserves et prochaine étape

16 écarts de réception ouverts. Pas de régime légal automatisé, moteur RAS TVA/IS/IR spécifique, retenues sur ventes, non-résidents, factures mixtes, paiements fractionnés, attestations automatiques, échéances réglementaires, rapprochement comptable et bancaire des versements fiscaux, workflow de validation/persistance ni télé-déclaration. Le référentiel des taux officiels, la projection normalisée complète et la validation juridique restent à finaliser. RC32.3E : calendrier fiscal paramétrable par société, exercice et obligation, avec échéances documentées, statuts et contrôles. Production interdite à ce stade.
