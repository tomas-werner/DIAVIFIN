# RC32.1 — Fiabilisation de l'intégration SQL, lot 1

## Architecture

Le chemin en exploitation pilote reste frontend → FastAPI → registre pilote (19 tables). Le chemin de projection synthétique contrôlé RC31.2 reste distinct de la comptabilité officielle. Le modèle normalisé (147 tables, 717 clés étrangères selon l'inventaire statique) n'est pas la source transactionnelle maître. Aucune migration DDL de production n'a été ajoutée.

## Modifications et garanties du périmètre testé

- `backend/projection_reconciliation.py` : comparaison exacte de chaque correspondance (identifiant source, table et identifiant cible, révision, statut et empreinte), de chaque ligne et écriture du journal projeté, de la liaison société, de l'instantané et du scellement. Rejet des identifiants supplémentaires, manquants ou dupliqués et des périmètres inattendus. Les erreurs ne contiennent pas les valeurs financières ou identifiants source. Les valeurs des tables commerciales/référentiels restent contrôlées par les RETURNING existants à l'insertion ; il ne s'agit pas d'une relecture exhaustive de toutes les tables normalisées.
- `backend/unified_projection.py` : intégration de cette relecture avant validation de la transaction synthétique. En cas de différence, rollback. Le manifeste ne porte la preuve `exact_readback` que lorsque cette relecture a abouti ; le diagnostic HTTP à blanc n'en fabrique pas. `cutover` expose les exclusions et maintient le NO-GO.
- `frontend/normalized.html` : visibilité de la couverture et des blocages, sans nouvel endpoint ni écriture. Les métriques sont effacées lorsque l'accès est refusé ou le contrôle relancé.
- `database/RC321_reconciliation_audit.sql` : audit PostgreSQL indépendant en lecture seule, ajouté au profil `unified`. Vérifie les preuves et volumes physiques, l'empreinte au format attendu, la révision et le périmètre, les écritures équilibrées individuellement. Ce script n'a pas été exécuté réellement ici et ne recompare pas toutes les valeurs à la source.
- `tools/audit_rc312.py` : inventaire des colonnes utilisées dans la relecture étendu.

## Preuves locales

Les 19 scripts ciblés distincts ont terminé avec succès (16 Python/statique, 3 Chromium). Quatre branches PostgreSQL sont explicitement non exécutées. Le test de projection injecte sept anomalies dans la cible SQLite : empreinte, révision, libellé d'écriture, nom de compte, débit, empreinte de l'instantané, scellement absent. Toutes sont rejetées avec rollback du lot ; un cas sain est ensuite accepté. Les contrôles sont également intégrés au profil PostgreSQL existant, mais ces tests sur SQLite ne valident pas les migrations, les contraintes ou la concurrence PostgreSQL. Le diagnostic et les permissions sont testés en navigateur in-process, pas sur le réseau de production.

## Conditions restantes

Les 16 écarts du registre de réception restent ouverts. En priorité : exécuter les 22 profils PostgreSQL 16, compléter les mappings (données, historiques, pièces, approbations), tester la réconciliation sur volumes représentatifs, établir une couche d'accès transactionnelle et une procédure de bascule/repli, examiner les index par plans réels et valider l'isolation et la concurrence. L'unification n'est donc pas terminée. Les autres chantiers comptables, fiscaux, Sage, Avialux, BI, sécurité et réception métier restent à traiter. Les six fichiers sources privés MPI sont conservés à l'identique ; aucune donnée réelle n'est modifiée.
