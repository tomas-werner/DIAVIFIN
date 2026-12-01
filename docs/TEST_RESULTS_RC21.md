# Recette RC21

- Départ : archive RC20, 324 fichiers, CRC et 323 empreintes vérifiés.
- Tests ciblés exécutés : test_normalized_bridge.py, test_projection_rc13.py, test_commercial_projection_rc21.py. Tous réussis sur préparation Python, contrôles de schéma statiques et fixture de lecture SQLite.
- Contrat de 19 tables : les colonnes écrites, référencées et lues existent dans le DDL de fondation. Les 19 noms figurent dans la liste de politiques RLS. Cela n'est pas une exécution du DDL.
- Cas commercial : deux sociétés fictives, 16 enregistrements commerciaux par société, factures/avoirs/lignes/échéances/caisse/règlements/affectations. TTC 1 200 MAD sur le cas de base, provenance approuvée conservée mais validation cible brouillon. 12 cas incohérents refusés ; référence forgée, périmètre et obsolescence refusés ; pagination testée. Vérification d'arrondi au demi supérieur. Les montants générés de la fixture de consultation SQLite sont fournis par le moteur Python.
- PostgreSQL réel, RLS et colonnes générées PostgreSQL : NON EXÉCUTÉS. Job CI et recette dédiée ajoutés, à exécuter dans une base jetable. Aucun déploiement ni autorisation de production.
- Recette de non-régression : voir le rapport JSON séparé et la conclusion ajoutée à ce document.
