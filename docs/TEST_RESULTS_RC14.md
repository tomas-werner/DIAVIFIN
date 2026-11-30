# DIAVIFIN V2.0 RC14 — Résultats de recette

## Exécution locale confirmée

- 32/32 scripts rapides : succès sur la suite locale SQLite/Node. Les variantes PostgreSQL des anciennes recettes sont explicitement ignorées en l'absence de serveur.
- Nouveau `test_pilot_transfer_rc14.py` : 18 tables sources inspectées, 17 contiennent des lignes dans la copie ; la table sessions est volontairement vide. Source originale intacte. Vérification des preuves financières, coffre AES-GCM, MFA et politiques. Types et colonnes non compatibles rejetés, copie corrompue rejetée. Relecture exacte, refus d'écrasement et annulation des DDL et DML en cas d'échec injecté sur cible SQLite.
- Après copie sur SQLite, anciennes sessions refusées, nouvelles connexions acceptées, rejeu MFA refusé, lecture du document identique, preuve financière actuelle, tâche conservée, accès filtré et cloisonnement par API maintenus, deux écritures concurrentes enregistrées sans perte et source inchangée. Test ciblé final relancé après ajout de la concurrence.
- Initialisation `python -m backend.collaboration init-admin` : création effective des 18 tables et d'un administrateur fictif dans une base neuve, en console de test. Aucun compte livré.
- Diagnostic des dépendances : psycopg absent, psql absent, Docker absent. Aucun PostgreSQL local détecté. Script bash contrôlé par `bash -n`, fichiers Python compilés. La recette PostgreSQL/permissions est préparée et **non exécutée**. Pas de test navigateur nouveau ; les changements sont principalement backend et CLI.

## Non validé

Migration SQLite -> PostgreSQL réelle, transaction PG et lecture BYTEA, contrôle de privilèges du rôle réel et refus DDL PostgreSQL, RLS de projection, sauvegardes natives et capacité de charge. Ces contrôles doivent être réalisés sur une instance jetable dédiée, via `database/recipe_pilot_transfer_rc14.sh` et les recettes séparées RC12/RC13. Les tests SQLite ne remplacent pas les tests PG. Pas de certification ni d'autorisation de production.
