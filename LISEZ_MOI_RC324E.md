# DIAVIFIN V3.0 — RC32.4E | Périmètre et participations de groupe

**Recette locale ciblée, NO-GO production.** Papier de travail documentaire, pas des comptes consolidés. Le registre pilote reste maître.

## Utilisation

Démarrer FastAPI comme indiqué dans le guide. Depuis la revue de groupe `/group-review`, choisir de deux à six dossiers distincts, leurs reçus RC15 compatibles et la mère déclarée. Confirmer le périmètre et les politiques comparables. Activer « Contrôle des participations », préparer les liens et renseigner le détenteur direct de chaque filiale, les pourcentages de capital et de votes directs (0 à 100 en pourcentage, capital > 0, au plus quatre décimales), la méthode déclarée, les dates de validité et les références documentaires. Une fin vide signifie une période déclarée ouverte. Le bouton « Contrôler le périmètre » ne crée pas d'états agrégés. Les résultats et les codes de blocage/réserve sont exportables en CSV même si l'agrégation est bloquée.

## Convention et périmètre

- Arbre à racine unique : exactement un détenteur direct par société hors mère. Les liens parallèles, croisements, cycles, membres dupliqués, liens hors périmètre et dates invalides sont refusés. Un chemin indirect est le produit exact des pourcentages de capital (Decimal, précision 64). 80 % × 60 % = 48 % d'intérêt du groupe ; complément à 100 % = 52 % d'intérêt hors groupe indicatif. Les droits de vote sont directs, jamais multipliés pour déduire le contrôle. Aucun montant de minoritaires n'est calculé.
- Les méthodes global/equity/excluded sont des déclarations documentaires, pas des conclusions juridiques. Seules les chaînes déclarées globales, couvrant toute la période annuelle compatible, autorisent le papier de préconsolidation RC29.3. Les autres méthodes, ancêtres non intégrés globalement, sources infra-annuelles et chaînes non couvertes bloquent ce calcul. Les votes directs ≤ 50 % sur un lien global déclenchent une réserve, non une qualification automatique. Les sources non approuvées sont signalées ; aucune certification implicite.
- La revue existante à 100 % n'applique pas les pourcentages d'intérêt aux rubriques ; les rapprochements réciproques de créances/dettes, ventes/charges et produits/charges financiers restent soumis aux limites par compte et à la concordance des deux montants. Aucune élimination partielle automatique. Le mode historique sans participations reste accessible comme somme arithmétique déclarée (pas une consolidation juridique).
- Les participations sont saisies dans le papier de travail, non extraites automatiquement des enregistrements `core.participation` ni persistées. Les pièces ne sont pas contrôlées indépendamment. Pas de rapprochement avec les titres, coût d'acquisition, écarts d'évaluation/goodwill, minoritaires en montants, mise en équivalence, marges internes, dividendes, impôts différés, conversion de devises ou publication.

## Contrat technique

`backend/group_scope.py` définit le modèle de liens et le calcul exact ; `backend/group_review.py` réutilise la vérification des sources RC15 et les droits de lecture intégraux. Deux routes POST `/api/collab/group-review/scope` et `/scope-export` ajoutées. Les routes historiques `/report` et `/export` acceptent un champ facultatif `ownership`; la vue `ownership` est exportable après recalcul. Révisions des dossiers, preuves de source et sélection intégrées à l'empreinte ; changement d'un dossier ou retrait d'accès invalide l'export. Le CSV porte les codes des réserves et blocages ainsi que l'éligibilité documentaire ; neutralisation des chaînes pouvant être interprétées comme formules. Aucune écriture du registre. Interface `frontend/group_review.html` enrichie, lien dans le centre de revue. Les fonctions serveur nécessitent FastAPI.

Le SQL normalisé est inchangé : 44 fichiers. L'audit statique étend les vérifications à `core.participation`, `reporting.group_package`, `reporting.group_elimination` et cinq relations de référence. Ces tables ne constituent pas le stockage du nouveau papier. Les contraintes réelles, RLS et la persistance restent à valider sur PostgreSQL.

## Recette synthétique

Trois dossiers fictifs distincts avec sources RC15 revalidées : mère A, B à 80 % du capital (90 % des votes), C à 60 % de B (70 % des votes). 48 % d'intérêt indirect, 52 % hors groupe. Chaîne 66,6667 % × 33,3333 % = 22,2222111111 % sans arrondi intermédiaire. Agrégation à 100 % avec deux rapprochements réciproques de 100 MAD : actif 2 400 MAD, CA 3 000 MAD, résultat net 1 800 MAD et écart de bilan 0. Quatorze entrées incohérentes refusées ; méthodes non supportées, période partielle, export obsolète, droits filtrés, absence d'écriture. Parcours navigateur sur trois dossiers, export CSV, blocage de la mise en équivalence, invalidation après modification et mobile.

16 scripts ciblés réussis (dont quatre parcours Chromium et audit public), aucun saut explicite ; audit complet avec bundle privé réussi séparément. 17/17 contrôles ciblés, audit complet inclus. Voir `docs/TEST_RESULTS_RC324E.json`, `docs/AUDIT_RC324E.json` et `docs/POSTGRES_STATUS_RC324E.json`.

```sh
python -m tools.verify_release
python tests/test_group_scope_rc324e.py
python tests/smoke_group_scope_rc324e.py
python tests/test_group_review_rc293.py
python tools/audit_rc312.py
python tools/recipe_postgres_rc301.py --execute
```

## Réserves et suite

Les 16 écarts de réception restent ouverts. 45 profils PostgreSQL préparés, zéro exécuté : Docker, psql, psycopg et socket Docker absents. Aucune qualification juridique ni validation comptable réglementaire. Les modèles de groupe complexes et la persistance doivent être approfondis. Suite RC32.4F : cockpit et reporting financier de direction. Aucune bascule ni autorisation de production.
