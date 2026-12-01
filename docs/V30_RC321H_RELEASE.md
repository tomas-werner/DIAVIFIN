# DIAVIFIN V3.0 — RC32.1H | Pré-bascule et exercice de repli

**Candidat de recette. NO-GO production.** Le registre pilote reste la seule source maître. Aucun changement de DDL, de connexion active, de permissions SQL ou de validation officielle. MPI est une fixture confidentielle facultative ; le projet généraliste ne contient pas ses données.

## Nouveau lot

- `backend/cutover_readiness.py` prépare un rapport privé à partir d'une copie SQLite hors ligne : contrôle d'intégrité, révision, empreinte de l'état, inventaire des candidats et des exclusions par formulaire, archives, imports et champs/métadonnées non transférés. Les candidats ne sont pas des données migrées.
- Exercice de repli : restauration dans un nouveau fichier temporaire, validation du schéma et comparaison logique des contenus de **toutes les tables**, à l'exception de `pilot_sessions` dont les sessions sont révoquées volontairement. Les tables hors dossier (utilisateurs, droits, preuves et autres dossiers) sont incluses dans la comparaison. Les empreintes individuelles et les valeurs ne figurent pas dans le rapport. Le fichier source est contrôlé avant/après et la copie temporaire est supprimée.
- Si le plan n'est pas supporté, le repli peut encore être testé, mais le plan demeure bloqué. Une incohérence de restauration ou une modification source invalide la recette. Le rapport n'autorise jamais la production.
- Lecture PostgreSQL facultative avec `--verify-target` : réutilise le lecteur RC32.1G sur une cible jetable déjà publiée, relie les preuves à la révision/empreinte exacte, sans écriture. Pas de nouvel accès HTTP. La couverture du journal et du budget ne certifie pas tous les champs commerciaux ni la migration globale.
- Le centre de projection indique le nombre d'écritures/lignes exclues et l'existence du nouvel outil opérateur. Aucun bouton de bascule.

## Installation et recette

Décompresser dans un nouveau dossier. Conserver les bases et sauvegardes existantes. Suivre RC32.1B pour l'installation.

```sh
python -m tools.verify_release
python -m tools.reception_v3 --report ../plan_rc321h.json
python tests/test_cutover_readiness_rc321h.py
python tests/test_restore_copy.py
python tests/test_unified_read_rc321g.py
```

Version MPI : `--private` pour verify_release et `--private-mpi` pour reception_v3. Les clés et bases de travail ne doivent pas être ajoutées au dépôt.

## Exercice opérateur (copie de recette gelée)

Suivre `docs/RC321H_CUTOVER_RUNBOOK.md`. Utiliser une copie SQLite cohérente, arrêtée, sans journal/WAL non vide et un volume privé, idéalement chiffré. Préparer les clés existantes (coffre et MFA) si nécessaires à la vérification ; ne jamais les enregistrer dans les rapports. Exemple POSIX :

```sh
mkdir -m 700 ../recette-privee
python -m backend.cutover_readiness --offline-copy --source ../copie-recette.sqlite3 --workspace ID_DOSSIER --scratch ../recette-privee --report ../recette-privee/prebascule.json
```

Le répertoire de rapport et le scratch doivent être privés (0700 sur POSIX ; ACL restrictives sous Windows). Le rapport est nouveau (0600 sur POSIX), jamais écrasé. Aucun chemin de production n'est attendu. Code retour 0 : plan préparé et repli vérifié ; 2 : plan bloqué mais repli vérifié et rapport livré ; 1 : contrôle/prérequis échoué, pas de rapport valide. Aucun code retour ne signifie GO production.

Pour `--verify-target`, configurer uniquement l'URL jetable et l'accord explicite du lecteur RC32.1G (`DIAVIFIN_UNIFIED_READER_URL`, `DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST=1`), et publier au préalable la projection de recette de la même copie/révision. Le lecteur impose une transaction PostgreSQL `REPEATABLE READ READ ONLY`, et refuse un dossier périmé. Ne pas utiliser une cible de production. La branche PG est préparée mais non exécutée ici.

## Résultats et limites

20/20 scripts ciblés réussis, dont 17 serveur/statique et 3 Chromium. Sur la fixture synthétique : 68 candidats, 4 autres lignes non mappées, 6 lignes/écritures exclues du journal, 78 lignes sources au total ; restauration des 18 tables hors sessions et comparaison de 265 enregistrements ; sessions révoquées, source inchangée. Altérations logiques et rapport existant refusés. La liaison du lecteur au rapport est testée avec un vrai adaptateur SQL SQLite et un substitut de la connexion PG ; ce n'est pas une recette PostgreSQL.

Audit statique : 19 schémas, 147 tables, 2385 colonnes, 720 FK, 268 index explicites, 28 vues, 45 fonctions, 254 triggers, 31 tables métier candidates à la projection, 69 fichiers Python, 61 contrôles JS, 172 routes dont 35 UI ; aucune erreur détectée dans ce périmètre. 5 branches PostgreSQL ignorées. Le lanceur PostgreSQL réel est bloqué : Docker, psql, psycopg et socket Docker absents ; 0/24 profils exécutés.

Les 16 écarts restent ouverts. Ce lot ne migre pas les écritures officielles, ne met pas en place une synchronisation inverse et ne prouve pas une restauration PostgreSQL ni un RPO/RTO. Il compare des empreintes de toutes les lignes en mémoire ; charge/temps sur des données volumineuses non mesurés. Le rapport reste privé (y compris identifiant et empreinte du dossier). Seule la copie locale est restaurée, pas les documents externes, l'infrastructure, les clés ou les connecteurs. Aucun basculement réel ne doit être tenté avant validation des conditions du runbook.

Rapports : `docs/AUDIT_RC321H.json`, `docs/TEST_RESULTS_RC321H.json`, `docs/POSTGRES_STATUS_RC321H.json`, `docs/RC321H_ECARTS.json`.
