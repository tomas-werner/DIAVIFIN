# DIAVIFIN V3.0 — RC32.3B | Rapprochement documentaire TVA

**Recette locale ciblée ; NO-GO production.** Le pilote reste source maître. Le nouveau moteur est un papier de travail en MAD, non une déclaration de TVA ou une liquidation fiscale.

## Livrable

- `backend/vat_declaration_review.py` réutilise le moteur RC31.9 `vat_timing.report`. Le résultat de ce moteur est recalculé côté serveur et son empreinte contrôlée. Toutes les réserves de simulation restent visibles, y compris les événements exclus ; aucune présomption de couverture totale.
- `POST /api/collab/workspaces/{wid}/accounting-reference/vat-declaration-review` : demande contenant `timing` (la demande RC31.9 complète, avec sa révision), `timing_digest` (SHA-256 de la simulation) et `declaration` (rubriques renseignées). Accès au dossier complet, contrôle CSRF existant et révision. Aucune modification du registre.
- `declaration.reference` obligatoire. `sales_vat`, `purchase_vat`, `prior_credit`, `net_adjustments`, `payable`, `closing_credit` : chaînes décimales en MAD, au maximum quatre décimales, bornées comme les montants du cycle commercial ; null signifie absent. Seul `net_adjustments` peut être négatif. Un crédit antérieur même nul doit être explicitement documenté par `credit_as_of` (veille de la période) et `credit_reference`. Une régularisation non nulle doit porter `adjustment_reference`.
- Comparaison ventes/achats : montant renseigné moins montant candidat partiel. Un candidat absent ne vaut jamais zéro. L'identité de contrôle du brouillon utilise uniquement ses propres montants : ventes − achats − crédit antérieur + régularisations nettes. Elle est comparée à payer − crédit final ; la présence simultanée de montants positifs à payer et à reporter est signalée. Il ne s'agit pas d'une formule réglementaire de liquidation.
- `POST /api/collab/workspaces/{wid}/accounting-reference/vat-declaration-export` : mêmes paramètres, `expected_digest` et `dataset` (`comparison`, `issues`, `json`). Recalcul, vérification de l'empreinte et refus de l'export obsolète. CSV séparateur point-virgule, UTF-8 BOM, protection des références textuelles contre les formules ; imports Power Query à valider.
- `frontend/accounting_reference.html` : nouveau panneau sous la simulation TVA, disponible via le serveur FastAPI ; montant vide distinct de zéro ; invalidation des résultats lorsque les rubriques ou paramètres changent ; conservation de toutes les réserves ; export comparatif et justificatifs. Le bundle autonome n'est pas un serveur fiscal.

## Exemple fictif (aucun taux légal)

Pour une simulation de février 2026 déjà calculée avec une révision courante et son SHA-256, saisir les rubriques suivantes (en MAD) :

```json
{"reference":"Brouillon fictif","sales_vat":"150","purchase_vat":"25","prior_credit":"30","credit_as_of":"2026-01-31","credit_reference":"Credit fictif","net_adjustments":"-5","adjustment_reference":"Correction fictive","payable":"90","closing_credit":"0"}
```

Le solde algébrique vaut 90, l'écart est nul. Les montants candidats du jeu de recette sont 150 et 25 ; la concordance reste partielle, car le moteur de simulation comporte des réserves (dont avoirs et paiements non affectés). Les propriétés `workpaper_complete`, `tax_return_eligible` et `legal_applicability_verified` restent toujours `false`.

## Recette et installation

Décompresser dans un dossier neuf. Vérifier l'archive et, dans un environnement de test isolé :

```sh
python -m tools.verify_release
python tests/test_vat_declaration_review_rc323b.py
python tests/smoke_vat_declaration_review_rc323b.py
python -m tools.audit_rc312
python -m tools.recipe_postgres_rc301 --execute --profile vat-declaration-review
```

Pour MPI, ajouter `--private` à verify_release ; ne jamais diffuser cette archive en dehors du périmètre autorisé. Voir les guides d'installation précédents. Les 13 scripts ciblés (dont 3 Chromium) et l'audit statique incluant le bundle privé ont réussi ; aucun skip explicite dans ces scripts. Les 33 profils PostgreSQL n'ont pas démarré faute de Docker, psql, psycopg et socket local. Aucune modification du DDL ni des 44 fichiers de `database`.

## Réserves

Pas d'enregistrement des déclarations, validation officielle, vérification des justificatifs fiscaux, calcul légal du crédit, report automatique inter-périodes, télé-déclaration, traitement exhaustif des opérations spéciales (acomptes, avoirs, compensations, retenues, régularisations légales, prorata, opérations hors exercice), ni règle fiscale légale ajoutée. Les saisies sont déclaratives, à rapprocher avec les pièces. Le moteur RC31.9 conserve ses limites, notamment les changements de version/régime dans l'exercice et les achats par virement. Le calcul légal et le modèle relationnel normalisé restent à finaliser. Les 16 écarts de réception restent ouverts. Prochaine étape RC32.3C : passage du résultat comptable au résultat fiscal et IS documentaire, sans taux présumé.
