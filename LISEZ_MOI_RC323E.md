# DIAVIFIN V3.0 — RC32.3E | Calendrier fiscal documentaire

**Recette locale ciblée ; NO-GO production.** Le registre pilote est toujours la source maître. Le calendrier ne génère ni dates légales, ni déclaration, ni dette fiscale, ni écriture, ni notification externe.

## Accès et utilisation

Depuis FastAPI : **Référentiel comptable & contrôle TVA → Calendrier fiscal**, ou **Analyse financière avancée → Calendrier fiscal** (`/workspace/{workspace_id}/tax-calendar`). Le HTML autonome n'offre pas ce service serveur.

1. Dans les formulaires existants du registre fiscal (famille 13), enregistrer les obligations, régimes, fréquences, dates de validité, responsable et justificatifs, les déclarations par période et les paiements/acompte(s). Les échéances doivent être établies et justifiées par le responsable fiscal ; aucun préchargement réglementaire. Utiliser le circuit de validation existant.
2. Sélectionner l'exercice, la date de suivi et l'horizon (0 à 365 jours), puis actualiser. Les échéances peuvent être postérieures à la clôture de l'exercice.
3. Filtrer les tâches par type, statut, impôt, régime ou identifiant du responsable. Les filtres d'affichage ne changent pas le contenu des exports.
4. Vérifier les alertes dans les formulaires sources ; recharger et recalculer après toute modification. Les exports CSV/JSON sont en lecture seule et liés à la révision et à l'empreinte du résultat.

## Règles documentaires et réserves

- Un dossier, une société, un exercice, MAD. Les obligations dont la validité intersecte l'exercice sont inventoriées, ainsi que celles référencées par les déclarations et paiements de l'exercice. Les sources supprimées sont exclues. Les relations et dates sont vérifiées à nouveau à la lecture, y compris les références héritées, orphelines ou mal rattachées.
- Une échéance de dépôt par déclaration et une échéance de paiement par ligne de paiement/acompte. La date de paiement figurant sur la déclaration reste informative si des paiements lui sont liés ; une date déclarée sans ligne liée donne une tâche de paiement à documenter, sans montant présumé. Une divergence de dates est signalée pour contrôle. Une déclaration accomplie n'implique pas un paiement accompli, et réciproquement.
- L'accomplissement du dépôt requiert un statut de registre approuvé, une obligation approuvée, une date effective au plus tard à la date de suivi et une référence documentaire, avec un statut de déclaration filed/corrected/closed. Un dépôt tardif conserve ce caractère. Les preuves ne sont pas authentifiées auprès de l'administration fiscale.
- Pour les paiements, montant attendu, montant déclaré payé et date sont contrôlés ; un paiement positif requiert une référence individualisée, non réutilisée dans le registre de la société. Les doublons de grain obligation/période/acompte et les références de trésorerie partagées sont signalés. Les bordereaux communs doivent être ventilés manuellement. Les paiements non approuvés ou incohérents ne sont pas retenus pour le calcul du reste ; le futur n'est pas constaté à la date de suivi. Un montant absent reste inconnu. Un montant attendu nul explicitement renseigné et approuvé n'est pas une dispense réglementaire. Le reste documentaire = attendu − payé constaté, uniquement si les deux montants sont connus et la ligne admissible. Les montants attendus restent des données déclarées, non des dettes certifiées. Aucun total financier agrégé pour éviter les doubles comptes.
- La couverture de planification compare les périodes comptables existantes du type mois/trimestre/année à la fréquence déclarée, sans déduire qu'une déclaration est légalement exigée pour chacune. Une obligation sans enregistrement ou une période candidate sans enregistrement est signalée pour vérification ; pas de génération des périodes manquantes. L'identifiant du responsable est repris du registre sans vérification de l'affectation réelle ni du compte utilisateur actif.
- La date de suivi filtre les événements déclarés dans la révision actuelle, et ne constitue pas une reconstruction historique des statuts, corrections ou suppressions. Les obligations absentes du registre sont inconnues. Les quatre indicateurs legal_deadlines_verified, coverage_verified, tax_return_eligible et published restent faux. Pas de contrôle bancaire effectif des versements, ni calcul de liquidation ou de pénalités, ni notifications planifiées. Les alertes sont affichées lors de la consultation.

## Contrat technique

- `backend/tax_calendar.py` : moteur en lecture seule, accès complet au dossier exigé, vérification de révision, empreinte SHA-256 déterministe. Maximum 50 000 enregistrements et 250 000 couples candidats de couverture.
- `POST /api/collab/workspaces/{wid}/tax-calendar` : `revision`, `year_id`, `as_of` (ISO), `horizon_days` (entier 0–365, défaut 30).
- `POST /api/collab/workspaces/{wid}/tax-calendar/export` : mêmes paramètres + `expected_digest`, `dataset` (`tasks`, `obligations`, `issues`, `json`). Recalcul intégral avant export, HTTP 409 si révision ou empreinte obsolète. CSV UTF-8 BOM, séparateur point-virgule, neutralisation des formules sur les champs textes, nombres exacts à quatre décimales et inconnus vides.
- `frontend/tax_calendar.html` : consultation responsive, paramètres, compteurs, filtres locaux, exports et invalidation du résultat. Les deux liens de navigation sont ajoutés aux interfaces de référence fiscale et d'analyse avancée.
- Aucune migration DDL : 44 fichiers du dossier database inchangés. Le contrôle statique des colonnes et des neuf FK composites attendues sur les trois tables fiscales est ajouté à `tools/audit_rc312.py`. Les tables fiscales ne sont pas encore projetées dans le modèle SQL normalisé à partir du pilote.

## Recette et installation

Décompresser dans un dossier neuf et isolé. Voir les guides précédents pour installer et démarrer le serveur.

```sh
python -m tools.verify_release
python tests/test_tax_calendar_rc323e.py
python tests/smoke_tax_calendar_rc323e.py
python -m tools.audit_rc312
python -m tools.recipe_postgres_rc301 --execute --profile tax-calendar
```

Pour MPI, utiliser `--private` à verify_release, ne pas diffuser hors du périmètre autorisé. Recette synthétique : 12 tâches, 4 obligations incluses, dépôt tardif, paiement partiel (100 attendu, 40 déclaré payé, reste 60), paiement futur et brouillon exclus de la constatation, zéro distinct de l'absence, échéance de 2027 rattachée à 2026, dix altérations simulées détectées, couverture trimestrielle supplémentaire sur une copie. 16 scripts ciblés réussis dont 3 Chromium, aucun saut explicite ; audit statique réussi. Le transport HTTP des tests Chromium est simulé vers le client de test ; pas de recette réseau de production. 36 profils PostgreSQL préparés, 0 exécuté faute de Docker, psql, psycopg et socket Docker. Les données privées MPI ne sont pas utilisées dans cette recette synthétique.

## Prochaine étape

RC32.3F : tableau de bord des risques et contrôles fiscaux, consolidation documentaire des réserves TVA/IS/RAS/calendrier. Les 16 écarts de réception demeurent ouverts ; ni liquidation légale ni déploiement autorisés. Les règles officielles, la validation métier, les notifications réelles, le workflow d'affectation et le suivi historique restent à finaliser.
