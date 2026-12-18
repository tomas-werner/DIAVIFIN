# DIAVIFIN V3.0 — RC32.1B | Intégration SQL, lot 2

**Candidat de recette — NO-GO production.** Socle CGNC général, multisociété et multisectoriel ; MPI reste une société privée de test. Aucun changement de données réelles et aucune bascule vers le modèle normalisé.

## Vérification de l’historique en V5.1

La commande `python -m backend.migrate_records` contrôle les révisions et le journal complet de chaque dossier indexé, sous verrou. Prévoir une fenêtre sans saisie et une sauvegarde avant toute migration. La commande sans `--apply` ne reconstruit aucune fiche. En cas d’écart, conserver le dossier et comparer une copie vérifiée de la sauvegarde. Ce contrôle approfondi reste distinct de la vérification courante à chaque accès.

La restauration SQLite et l’audit PostgreSQL de recette vérifient la continuité depuis la création ou le premier lot de reprise explicite (`baseline`). Chaque variation doit correspondre à un événement de la bonne révision, du bon auteur et de la bonne fiche. Un archivage conserve la fiche. Une révision sans modification de fiche peut avoir un journal vide.

Le test `tests/test_form_register_v51.py` décale un événement pour chacun des neuf parcours spécialisés dans des transactions annulées, puis relit le registre. Il couvre la conservation de l’historique dans le registre pilote. La migration vers les tables métier normalisées reste une opération séparée.

## Modifications

- `backend/pilot_repository.py` : contrôle de l'instantané, du dernier historique de dossier, du checkpoint, de toutes les lignes indexées et de leurs derniers événements. Requêtes groupées, sans réparation automatique. Blocage 503 générique sur divergence. Les événements antérieurs au dernier ne sont pas intégralement réaudités.
- `backend/collaboration.py` : vérification avant/après commit du registre, comparaison de révision des lignes modifiées et du checkpoint, refus de reprise automatique sur historique orphelin. Échec post-écriture = rollback de la transaction. La lecture et l'écriture du registre sont toujours sérialisées par dossier.
- `backend/migrate_records.py` et `backend/restore_copy.py` : contrôle du dernier événement et des clés du registre. La vérification de restauration utilise sqlite3 directement ; aucune restauration de production.
- `frontend/shared.js` : navigation paginée liée à la révision du registre ; en cas de conflit, utiliser Filtrer pour revenir à la première page. Le paramètre API `expected_workspace_revision` est optionnel pour compatibilité.
- `database/RC321B_pilot_head_audit.sql` : contrôle PostgreSQL indépendant en lecture seule, dans le nouveau profil `pilot-repository`. Non exécuté ici.

Aucune table ni migration DDL nouvelle. Le registre JSON demeure source maître, la projection normalisée reste partielle. La vérification complète à chaque accès concerné ajoute des lectures et de la mémoire ; dimensionner et profiler sur PostgreSQL avant déploiement.

## Essai local

Décompresser dans un nouveau dossier (ne pas écraser un environnement existant). Suivre le guide RC32.1 pour les dépendances Python/Node et le démarrage local. Le HTML autonome est un essai d'interface ; la recette transactionnelle nécessite le serveur.

```sh
python -m tools.verify_release
python -m tools.reception_v3 --report ../plan_rc321b.json
python tests/test_pilot_repository_rc321b.py
```

Pour le ZIP privé MPI, `python -m tools.verify_release --private` et ajouter `--private-mpi` au plan de recette. Pour le profil PostgreSQL jetable (Docker local, PostgreSQL 16, psql, psycopg installés) :

```sh
python tools/recipe_postgres_rc301.py --execute --profile pilot-repository --report ../postgres_rc321b.json
```

Ne jamais utiliser une base de production. Les 22 scripts ciblés réussis incluent 2 parcours navigateur et un test privé MPI sur base temporaire ; 1 branche PostgreSQL ignorée. Les 9 corruptions préexistantes et 1 faute post-écriture ont été rejetées ou annulées. 0/23 profils PostgreSQL exécutés. Les 16 écarts de réception restent ouverts. Voir `docs/TEST_RESULTS_RC321B.json`, `docs/AUDIT_RC321B.json`, `docs/POSTGRES_STATUS_RC321B.json`, `docs/RC321B_ECARTS.json`.
