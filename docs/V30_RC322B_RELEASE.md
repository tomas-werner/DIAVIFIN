# DIAVIFIN V3.0 - RC32.2B | Tableau de financement

**Candidat de recette locale. NO-GO production.** Le registre pilote reste source maître. Le périmètre est généraliste ; MPI est un jeu privé facultatif.

## Développements

- Nouveau moteur `backend/funding_table.py` en lecture seule : deux reçus RC15 vérifiés, exercices annuels consécutifs, même société, MAD, dates et classifications compatibles. Révision obligatoire. La preuve existante RC15 est recalculée, le reçu et ses lignes figées sont vérifiés. Les bilans RC15 sont analytiques, avant clôture des comptes de résultat, et peuvent être non entièrement approuvés. Les ajouts/retraits de comptes sont signalés ; le périmètre comparable doit être attesté par l'analyste.
- Synthèse des masses (financement permanent, actif immobilisé net, actif/passif circulants hors trésorerie, trésorerie actif/passif), FRF, BFG et TN. Calcul Decimal exact à quatre décimales ; convention N moins N-1 ; une hausse de FRF est une ressource, une hausse de BFG ou TN est un emploi. Contrôle FRF - BFG = TN sur les deux bilans et leurs variations. Le total des emplois/ressources de synthèse utilise uniquement FRF/BFG/TN, pas les masses détaillées en double.
- Partie II facultative : dix rubriques documentaires de N (CAF signée, distributions, cessions/réductions d'actifs, augmentation de capitaux propres et assimilés, dettes nouvelles, autres ressources, acquisitions, remboursement de capitaux propres et de dettes, autres emplois). Chaque montant doit être explicite, zéro inclus, avec référence documentaire. CAF - distributions = autofinancement ; une insuffisance est présentée comme emploi. Les flux sont des déclarations analyste, jamais déduits du bilan. Neutraliser virements internes et écarts de conversion dans les montants déclarés. Le solde des flux stables est rapproché de la variation FRF ; ajout des variations BFG/TN et contrôle du total emplois/ressources. Un écart reste affiché, sans écriture de correction automatique.
- API POST `/api/collab/workspaces/{wid}/financial-analysis/funding` et `/funding-export` (mêmes gardes d'accès que les rapports financiers). Le second recalcule et vérifie l'empreinte avant export. Aucune modification du dossier métier. CSV avec deux reçus, empreintes, révision, montants, origines et références ; champs textuels saisis protégés contre les formules de tableur.
- Nouvelle interface `/workspace/{workspace_id}/funding-table`, accessible depuis Analyse financière avancée, avec sélection des reçus, saisie facultative des flux, contrôles et export. HTML autonome : seulement l'interface existante, serveur requis pour les nouveaux calculs.
- Aucun changement DDL. Réutilisation des sources RC15 du registre pilote. Le profil `funding-table` est ajouté au lanceur PostgreSQL isolé ; le code ne présuppose pas la recette réelle.

## Référentiel documentaire

CGNC, modèle normal, titre sur les états de synthèse, section D Tableau de financement, pages PDF 51-52 (version diffusée par l'Ordre des experts-comptables de Rabat-Salé-Kénitra) : https://oecrsk.ma/docs/finance-compta/CGNC%20maroc.pdf#page=51. Distinction entre variations nettes et flux stables bruts, rapprochement FRF/BFG/TN. Cette référence guide le papier de travail, pas une certification de conformité.

## Recette

Décompresser dans un dossier neuf ; conserver les sauvegardes et bases existantes. Ne jamais utiliser la base de production pour les tests. Depuis le dossier du projet :

```sh
python -m tools.verify_release
python tests/test_funding_table_rc322b.py
python tests/smoke_funding_table_rc322b.py
python -m tools.reception_v3 --report ../plan_rc322b.json
python -m tools.recipe_postgres_rc301 --execute --profile funding-table
```

Archive MPI : `--private` pour verify_release, `--private-mpi` pour reception_v3. Ne pas publier les fichiers privés.

Recette ciblée : 11 contrôles exécutés et réussis (3 Chromium, 6 autres scripts de tests et 2 contrôles d'audit). Données synthétiques uniquement, transport API in-process pour Chromium. Tests du calcul, flux absents, AF négatif, écart de 25 MAD, références invalides, exercices incompatibles, sources périmées, accès filtré ou hors société, export périmé, absence de mutation, continuité annuelle et non-régression des états RC15 et des indicateurs. Audit statique privé : 19 schémas, 147 tables, 2385 colonnes, 720 FK, 268 index, 176 routes dont 36 UI, 71 fichiers Python, 62 vérifications JS, aucune erreur dans le périmètre contrôlé. PostgreSQL : 0/26 profils exécutés ; Docker, psql et psycopg absents, socket Docker absent. Pas de validation de production.

## Limites

Ce n'est pas le tableau réglementaire complet. La ventilation officielle des flux par sous-rubriques, l'extraction automatique des mouvements bruts depuis grand livre/ESG, le contrôle des pièces et flux non financiers, les flux comparatifs N-1 (qui nécessitent notamment N-2), la CAF réglementaire, les régimes sectoriels, l'ETIC et la validation comptable restent à finaliser. Les reçus RC15 doivent rester recalculables et disponibles ; les exercices verrouillés/fermés peuvent nécessiter une autre source validée. Les 16 écarts restent ouverts. Les résultats de concordance ne démontrent pas l'exhaustivité ni la conformité. Power Query/BI peut consommer le CSV, mais aucune exécution réelle Power BI. Aucune bascule transactionnelle vers PostgreSQL, aucune écriture, aucun envoi Sage.

Rapports : `docs/AUDIT_RC322B.json`, `docs/TEST_RESULTS_RC322B.json`, `docs/POSTGRES_STATUS_RC322B.json`, `docs/RC322B_ECARTS.json`.
