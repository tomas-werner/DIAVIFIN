# DIAVIFIN V3.0 RC29.4 — Reporting de direction & BI

**Candidat de recette, NO-GO production.** Reprise de RC29.3, conservation de toutes les fonctions historiques et des six sources privées MPI à l'identique. Aucun chiffre MPI nouveau, aucune écriture ni connexion externe. Le reporting RC18 des captures approuvées reste distinct.

## Utilisation

1. Démarrer le backend collaboratif comme indiqué au README. Depuis Reporting & BI Center > Dashboard ou Portefeuille, ouvrir « Reporting de direction », ou accéder à `/management-reporting`. L'HTML autonome donne accès aux outils historiques et présente le point d'entrée ; le nouveau calcul nécessite le backend. Pour chaque dossier, sélectionner un reçu RC15 actuel. Le moteur accepte un à six dossiers distincts en lecture complète, y compris des dossiers de périodes différentes, mais n'effectue aucune somme ou conversion. Un dossier n'est pas nécessairement une société juridique distincte.
2. Lancer « Vérifier et calculer ». Tous les accès sont contrôlés, les dossiers verrouillés dans un ordre déterministe et les reçus RC15 revérifiés avec balances, mapping, lignes figées et dépendances. Toute source obsolète ou hors périmètre bloque la requête. La vue de synthèse affiche CA, EBE, résultat net, FRNG, BFR, TN pour chaque dossier avec devise, dates, couverture et statut. Les 30 indicateurs RC29.1 et quatre rubriques explicitement non calculables (CAF, DSCR, ROIC, délais) sont présentés. Des alertes distinguent notamment les sources non approuvées, ratios non calculables, indicateurs sélectionnés négatifs et limites de précision Excel. Il ne s'agit pas d'un scoring crédit.
3. Filtrer par dossier et indicateur. Les filtres n'affectent que l'affichage, pas les exports. Les clés de comparaison dépendent de la formule, des unités, dates exactes, durée de l'exercice et devise ; elles n'attestent pas l'homogénéité des pratiques comptables. Une valeur nulle est différente d'une valeur non calculable. Les sources RC15 restent des brouillons analytiques, même si la balance est approuvée. Le FP&A prévisionnel RC29.2 et la préconsolidation RC29.3 restent des circuits distincts.
4. Exporter le ZIP CSV (six tables et manifeste) ou le classeur Excel (six tables structurées, notice). Chaque requête d'export recalcule et revérifie les accès et l'empreinte complète ; une modification de dossier ou de source bloque l'export jusqu'à recalcul. Les fichiers exportés sont confidentiels ; les changements d'autorisation ne révoquent pas les copies téléchargées.

## Modèle de données exporté

| Table | Grain | Clés et contenu |
|---|---|---|
| Sources | un reçu par dossier | source_id, dossier, société locale, révision, période, devise, mapping, reçu et statut |
| Indicateurs | un indicateur par source | fact_id, source_id, code, valeur, état, motif, formule et nombre de comptes |
| Comptes | une ligne source par reçu | account_key, source_id, compte, rubrique, montant, règle |
| Tracabilite | une paire fait/ligne source | fact_id, account_key, source_id |
| Etats | une rubrique RC15 par reçu | source_id + line_code, type, montant |
| Alertes | une réserve par source ou fait | source_id, fact_id facultatif, code et message |

Chaque table porte `dataset_digest`. Les clés globales sont calculées sur les références locales et leurs sources, pas sur les noms ou codes de comptes. Remplacer l'ensemble des six tables ensemble ; ne jamais concaténer différentes extractions. `value_exact` et `amount_exact` restent du texte décimal (quatre décimales pour les valeurs RC15/RC29.1). `value` et `amount` sont numériques dans Excel quand la représentation à 15 chiffres significatifs est possible ; sinon elles restent vides et la valeur exacte est conservée. Les valeurs sont figées côté serveur, pas des formules Excel. Les dates Excel sont typées. Le CSV est UTF-8 BOM, séparateur point-virgule, décimales avec point ; importer les colonnes exactes et identifiants en texte, ne pas les ouvrir avec détection automatique. Les champs textuels CSV sont protégés contre l'interprétation de formules ; les cellules texte XLSX sont écrites explicitement en type chaîne. Les caractères incompatibles avec XML sont retirés des cellules texte Excel.

## Power Query / Power BI

Extraire le ZIP dans un emplacement privé. Créer le paramètre texte `Management_Folder`, puis une requête vide `Management_Dataset` et coller `integrations/powerbi/Management_Dataset.pq` dans l'éditeur avancé. La requête retourne un enregistrement de six tables, vérifie le schéma déclaré, les nombres de lignes, les empreintes et les clés. Créer les six requêtes références (`= Management_Dataset[Sources]`, etc.). Le manifeste permet un contrôle de cohérence d'extraction, pas une signature ni une preuve contre un fichier falsifié. Les tests Python ont vérifié le contenu CSV, le classeur et les relations ; le moteur M n'a pas été exécuté dans Power BI Desktop.

Relations recommandées : `Sources[source_id]` 1:N vers `Indicateurs`, `Comptes`, `Etats`, `Alertes`, et `Indicateurs[fact_id]` 1:N vers `Tracabilite`. Pour consulter les comptes d'un indicateur, effectuer une jointure de détail sur `source_id` + `account_key` entre `Tracabilite` et `Comptes` dans Power Query, ou utiliser une relation inactive / mesure dédiée ; éviter les doubles chemins actifs de filtrage. Ne pas sommer les ratios, des devises différentes, des périodes superposées, les états cumulés ou les rubriques dérivées et primitives.

Exemple DAX de restitution d'un fait unique (ne pas utiliser SUM) :

```dax
Valeur KPI unique =
IF(HASONEVALUE(Indicateurs[fact_id]), SELECTEDVALUE(Indicateurs[value]), BLANK())
```

Aucun connecteur direct Power BI Service, aucune publication ni actualisation planifiée. Les tableaux de bord personnalisables existants restent disponibles ; les filtres RC29.4 ne sont pas mémorisés dans un profil collaborateur. Les vues comptables, fiscales, immobilières et budgétaires existantes sont conservées ; elles ne sont pas fusionnées automatiquement dans le nouveau reporting. Le moteur est plafonné à six dossiers, 10 000 lignes de comptes et 150 000 liens de traçabilité, seuils de recette non benchmarkés en production.

## Architecture et recette

- `backend/management_reporting.py` : réutilise la vérification des reçus RC15 de RC29.1 et les contrôles d'accès RC18/RC29.3. Trois routes : GET `/api/collab/management-reporting/workspaces`, POST `/report`, POST `/export` sous ce préfixe. Lecture métier seule, aucun changement de révision. Export XLSX avec la dépendance openpyxl déjà présente. Export CSV et Excel de même empreinte logique, sans données additionnelles.
- `frontend/management_reporting.html`, liens depuis `frontend/reporting_studio.js` et `/bi` ; les versions HTML autonomes sont reconstruites.
- Aucune migration SQL : 145 tables et 713 clés étrangères selon l'inventaire historique RC26.2. Les six relations d'export sont logiques, pas de nouvelles clés SQL. Le raccordement au modèle normalisé et la recette PostgreSQL réelle restent à faire.
- `tests/test_management_reporting_rc294.py` et `tests/smoke_management_reporting_rc294.py` couvrent un périmètre fictif de deux dossiers, 68 faits (30 calculs + 4 indisponibilités par dossier), 86 lignes RC15 et 11 lignes de comptes, les relations d'export, les types Excel, la prévention d'injection de formules, l'accès et les révisions, la sélection, les filtres et deux téléchargements. Les trois tests historiques dépendant du numéro de version ont été actualisés ; deux tests RC29.3 auparavant absents de la recette générale ont été enregistrés, ainsi que les deux tests RC29.4. Voir `docs/TEST_RESULTS_RC294.json` : 24/24 scripts de recette ciblée réussis, non recette intégrale. Le parcours historique RC1 `smoke_review.py`, interrompu en RC29.3, n'a pas été rejoué ; le test métier RC1 et la nouvelle interface de groupe ont réussi. PostgreSQL, Power BI Desktop, charge réelle et connecteurs natifs non testés.

Prochaine étape : RC30.1, réception technique et infrastructure hybride (environnement PostgreSQL, droits, concurrence et sauvegardes). Intégration native Sage/Avialux, workflows paramétrables, états réglementaires, consolidation réglementaire, rapprochement avec les balances officielles MPI et publication en production restent ouverts. Aucun déploiement réel ni autorisation de production.
