# DIAVIFIN V3.0 — RC32.3F | Risques et supervision fiscale documentaire

**Recette locale ciblée ; NO-GO production.** Le registre pilote demeure la source maître. Les quatre moteurs de contrôle ne constituent pas des déclarations certifiées ni une liquidation fiscale réglementaire.

## Accès et utilisation

Depuis FastAPI : **Référentiel comptable & contrôle TVA → Risques fiscaux**, ou **Analyse financière → Risques fiscaux** (`/workspace/{workspace_id}/fiscal-risk`). Le HTML autonome ne fournit pas cette nouvelle interface serveur.

1. Choisir l'exercice, la date de suivi du calendrier et l'horizon d'alerte (0–365 jours). Le calendrier fiscal est recalculé même si aucun papier fiscal n'est fourni.
2. Dans chaque module TVA, IS ou RAS, calculer le papier de travail documentaire, puis cliquer sur « Paramètres risques fiscaux (privé) ». Le bouton fait contrôler l'export source par le serveur avant de télécharger une enveloppe JSON contenant le module, l'identifiant du dossier, les paramètres et l'empreinte attendue. **Ces fichiers peuvent contenir des données sensibles : conserver dans le périmètre autorisé.** Ne pas confondre avec les rapports JSON de résultats.
3. Importer facultativement une enveloppe par module dans le tableau de bord, dans le même dossier, au même exercice et à la même révision. Après modification du registre, recalculer les papiers et réexporter leurs paramètres. Les contrôles absents restent inconnus et déclenchent une alerte. Le tableau de couverture indique les dates du périmètre de chaque papier, pas une couverture annuelle garantie.
4. Examiner les alertes par module, priorité ou recherche. Les identifiants de responsables du calendrier sont repris lorsqu'ils existent ; ils ne constituent pas une affectation vérifiée. Les actions sont des suggestions et ne sont ni enregistrées, ni affectées, ni suivies par un workflow de correction.
5. Exporter la synthèse JSON, la couverture CSV ou les alertes CSV ; l'export intégral est indépendant des filtres (l'écran affiche au plus 500 alertes filtrées). Aucun montant fiscal cumulé ou dette présumée.

## Contrat technique

- `backend/fiscal_risk.py` : `POST /api/collab/workspaces/{wid}/fiscal-risk`, modèle `Request` hérité des paramètres du calendrier + `vat`, `income_tax`, `withholding` (enveloppes optionnelles strictes, au plus une par type). Le moteur appelle les fonctions serveur existantes dans le même instantané lu avec `indexed_read`. Il vérifie la révision, l'identifiant du dossier, la société, l'exercice, la devise MAD et les empreintes recalculées des papiers. Le reçu IS est relu via le moteur RC15. Une enveloppe n'est ni une signature ni une preuve d'identité ; seuls les droits du dossier sont utilisés pour autoriser l'accès. Les assertions de l'analyste restent documentaires.
- `POST /api/collab/workspaces/{wid}/fiscal-risk/export` : mêmes paramètres + `expected_digest` et `dataset` (`issues`, `coverage`, `json`). Recalcul complet avant export ; rejet HTTP 409 si révision/empreinte différente. CSV UTF-8 BOM, séparateur point-virgule, protection des cellules textes. Les résultats ne sont pas enregistrés. Les quatre indicateurs `legal_verified`, `coverage_complete`, `tax_return_eligible`, `published` restent faux.
- Chaque alerte conserve module, code, message, référence source et périmètre disponibles. Identifiant déterministe d'occurrence. Priorités opérationnelles à deux niveaux : certains écarts chiffrés, doublons/incohérences documentaires et échéances dépassées/du jour sont prioritaires ; les autres réserves, échéances proches et contrôles inconnus restent à examiner. Les comptages portent sur les alertes, pas sur des risques juridiques uniques. Aucun score global ni agrégation financière qui pourrait compter deux fois les mêmes obligations.
- La date de suivi s'applique **uniquement au calendrier**. Les autres papiers portent sur les périodes explicitement renseignées et ne constituent pas une reconstitution à date. Un papier mensuel ne couvre pas l'année. Les données absentes et non calculables ne sont pas des zéros. Le rapport de couverture porte sur quatre contrôles et non sur l'ensemble des obligations fiscales marocaines.
- Le moteur conserve les structures SQL existantes ; les 44 fichiers `database` n'ont pas été modifiés. Pas de projection fiscale normalisée, ni de nouvelles écritures, ni de persistance des actions. Interface dédiée `frontend/fiscal_risk.html`, deux routes API, une route interface, liens dans les écrans de référence et d'analyse financière.

## Recette et installation

Décompresser dans un dossier isolé. Voir les guides antérieurs pour démarrer FastAPI.

```sh
python -m tools.verify_release
python tests/test_fiscal_risk_rc323f.py
python tests/smoke_fiscal_risk_rc323f.py
python -m tools.audit_rc312
python -m tools.recipe_postgres_rc301 --execute --profile fiscal-risk-calendar --profile fiscal-risk-vat --profile fiscal-risk-is --profile fiscal-risk-ras
```

Pour la version MPI, `verify_release --private`. Les recettes locales utilisent uniquement des données synthétiques, sans MPI. Les quatre scénarios serveur sont exécutés sur des bases séparées, non simultanément sur un dossier contenant les trois papiers. Ils vérifient les anomalies remontées, les empreintes et les paramètres modifiés, les restrictions d'accès, la révision, les exports et la distinction entre contrôles présents et absents. Les cinq parcours Chromium incluent les trois exports de paramètres, l'import RAS, la couverture incomplète, les filtres, le rejet d'un autre dossier, les exports complets et le contrôle mobile. Transport HTTP simulé via client de test, pas de recette réseau de production. 16 scripts réussis, zéro saut explicite, audit statique réussi. 40 profils PostgreSQL préparés, zéro exécuté faute de Docker, psql, psycopg et socket Docker.

## Prochaine étape

RC32.4 : analyse financière et consolidation — contrôle des indicateurs, comparabilité des exercices, périmètres de groupe et éliminations documentées. Les 16 écarts de réception restent ouverts. Les obligations réglementaires complètes, les workflows de remédiation persistés, l'intégration fiscale SQL et le passage à PostgreSQL restent à finaliser ; pas d'autorisation de production.
