# DIAVIFIN V3.0 — RC32.4D | Contrôle de valorisation DCF

**Recette locale ciblée, NO-GO production.** Valorisation indicative et non expertise indépendante. Le registre pilote reste maître.

## Utilisation

Démarrer FastAPI selon le guide du projet. Créer un modèle DCF dans le studio de planification existant et enregistrer ses flux `valuation.cash_flow`. Depuis le dossier société, ouvrir **Analyse financière avancée > Valorisation DCF** (`/workspace/{workspace_id}/valuation-review`). Sélectionner le modèle et définir le pas du taux et, en mode Gordon, le pas de croissance (points de pourcentage, strictement positifs jusqu'à 20 ; hors Gordon, le pas de croissance vaut zéro). La date de valorisation doit se situer dans la période et l'exercice enregistrés. Le champ `notes` du modèle documente les hypothèses, et chaque flux doit avoir une `source_reference`. Aucun taux, prime de risque ou benchmark préchargé.

## Convention de calcul

- Taux en fractions dans le modèle (0,085 = 8,5 %). Si `discount_rate` est renseigné, il est prioritaire, sinon WACC = poids des fonds propres × (taux sans risque + bêta × prime de marché + prime spécifique) + poids dette × coût dette × (1 − taux fiscal). Les poids sont positifs ou nuls et totalisent exactement 1. Taux d'actualisation strictement positif et au plus 200 %.
- FCFF datés, devise de base et FX = 1 ; regroupement par date, actualisation ACT/365. Maximum 200 sources et 36 525 jours. Les flux négatifs explicites sont autorisés. Aucun FCFE, flux d'investissement distinct ou ajustement séparé dans ce contrôleur. Les comparables liés sont signalés hors calcul DCF.
- Gordon : FCFF annuels consécutifs (364 à 367 jours entre dates), dernier FCFF positif, −1 < g < taux. Valeur terminale = dernier FCFF × (1+g)/(taux−g). Aucun terminal explicite simultané. Mode explicite : une valeur terminale positive ou nulle, à la dernière date FCFF. Mode sans terminal : aucun flux terminal et valeur terminale égale à zéro.
- VE = somme des FCFF actualisés + valeur terminale actualisée. Valeur des capitaux propres = VE − dette nette + actifs hors exploitation. Les deux compléments sont obligatoires, zéro explicite compris, dette nette signée et actifs hors exploitation positifs ou nuls. Le pont ne couvre pas tous les ajustements possibles de prix de transaction.
- Calcul Decimal, précision 50 chiffres (exponentiation décimale approximée à cette précision), arrondi à quatre décimales seulement à la restitution ; taux exact conservé dans le JSON. Les flux actualisés arrondis peuvent ne pas sommer au dernier chiffre du total affiché. La sensibilité 3 × 3, ou 3 × 1 hors Gordon, maintient les autres hypothèses inchangées ; scénarios invalides sans valeur, pas de probabilités. Part de valeur terminale calculée seulement pour VE positive.

## Contrat technique

- `backend/valuation_review.py` réutilise les enregistrements `valuation.model`, `valuation.cash_flow`, `core.period`, `core.fiscal_year` et `core.company`. Aucun nouveau DDL, ni recalcul de la prévision, ni raccord automatique au CPC RC15. Les modèles et flux sont des hypothèses documentaires même si leur statut est approuvé. Pas de réconciliation automatique avec les pièces ou les données de marché.
- GET `/api/collab/workspaces/{wid}/valuation-review`, POST `/report` et `/export` sur ce chemin. Lecture intégrale du dossier via `indexed_read`, révision exacte, protection CSRF existante. Empreinte des données du modèle, de la période, de l'exercice, de la devise et des enfants ; empreinte du rapport. Export recalculé, rejet si révision ou empreinte diffère. Aucune écriture ni changement de statut métier. Les empreintes ne sont pas des signatures de validation.
- Interface serveur `frontend/valuation_review.html`, lien depuis l'analyse financière. Résultats, hypothèses, flux et matrice, avec invalidation si les paramètres changent. Le HTML autonome conserve les calculateurs existants ; il ne fournit pas le nouveau contrôle serveur.
- JSON complet ; CSV multi-grain avec colonne `kind` (résultats, flux sources, flux actualisés, sensibilité), métadonnées répétées ; ne pas agréger plusieurs grains ensemble. Les champs textuels sont neutralisés contre les formules CSV.

## Recette locale synthétique

WACC 8,5 % : fonds propres 75 % au coût de 10 %, dette 25 % au coût après impôt de 4 %. FCFF 120, 140, 160 MAD au 31/12/2027, 2028 et 2029 ; origine 31/12/2026 ; croissance 2 %, dette nette 100 et actifs hors exploitation 20. VE 2319,9958 MAD ; capitaux propres 2239,9958 MAD ; part terminale 84,7097 %. Neuf scénarios, cas invalides, modes terminal explicite et sans terminal, neuf altérations isolées rejetées, exports, habilitations, révision et absence de modification du registre.

19 scripts ciblés réussis (dont cinq parcours Chromium et audit public), aucun saut explicite ; audit complet avec bundle privé réussi séparément. Voir `docs/TEST_RESULTS_RC324D.json`, `docs/AUDIT_RC324D.json` et `docs/POSTGRES_STATUS_RC324D.json`. Les tests utilisent des données synthétiques, pas des données de marché ni les données MPI.

```sh
python -m tools.verify_release
python tests/test_valuation_review_rc324d.py
python tests/smoke_valuation_review_rc324d.py
node tests/test_planning_engine.js
python tools/audit_rc312.py
python tools/recipe_postgres_rc301.py --execute
```

## Réserves

Les 16 écarts de réception restent ouverts. 44 profils PostgreSQL préparés, 0 réellement exécuté : Docker, psql, psycopg et socket Docker absents. Les 44 fichiers du dossier database et les six fichiers sources privés MPI sont inchangés. Les méthodes VAN, TRI et multiples existantes côté navigateur ne sont pas transférées au serveur dans ce lot ; contrôle des comparables, flux de financement, validation des hypothèses, projection SQL et valorisation métier restent à compléter. Aucune bascule ni autorisation de production.
