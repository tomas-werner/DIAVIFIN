# DIAVIFIN RC12 — Audit SQL et architecture

Livraison de recette issue du ZIP RC11. Aucun changement du plan comptable ni des données réelles. La structure physique du registre est contrôlée au bootstrap et le DDL canonique PostgreSQL du pilote est fourni séparément. La migration 016 est destinée exclusivement au socle financier normalisé dans une autre base. Elle n'est pas appliquée automatiquement par l'application. Les contraintes et index SQL proposés restent non exécutés sous PostgreSQL dans cet environnement.

## Mise à niveau locale

- Décompresser dans un nouveau dossier. Sauvegarder la base et les clés, et tester d'abord sur une copie isolée. Aucun nouveau champ/table pilote n'est exigé par RC12; les 18 tables existantes et les historiques sont conservés.
- `python -m pip install -r backend/requirements.txt`, `python build.py`, `python tools/package_release.py --check-only`, `python -m backend.preflight --require-runtime`.
- `python tests/test_schema_rc12.py` puis `python run_recipe.py`. Une structure incompatible est refusée; ne jamais supprimer une contrainte ou une colonne pour forcer le démarrage. Les tables entières manquantes peuvent encore être créées par la reprise additive prévue. Le contrôle de structure n'est pas une preuve d'intégrité du contenu; exécuter la vérification du registre et tester la restauration.
- Le moteur Node 22 est fourni dans `backend/financial_runner.cjs`; le diagnostic vérifie aussi ses trois modules JS. Le mode de travail collaboratif exige le serveur local. Les anciens reçus restent valables.

## SQL et architecture

Voir `ARCHITECTURE_SQL_RC12.md` pour les métriques, les constats, les limites, les choix et l'ordre de migration. `SQL_INVENTORY_RC12.json` fournit la liste détaillée des clés étrangères candidates à une revue d'indexation. Le DDL `pilot_schema_RC12.sql` est compilé de la metadata SQLAlchemy, non exécuté sur PostgreSQL. `migrations/016_normalized_integrity_RC12.sql` et `RC12_integrity_test.sql` sont une proposition et sa recette SQL. Ne jamais les appliquer à la base pilote. Les scripts de recette et le workflow CI sont prêts mais non exécutés sous PostgreSQL.

La version ne permet pas de contourner le besoin de valider les tables métiers, le CGNC, la fiscalité, la sécurité réseau, les accès et l'acceptation des collaborateurs. **Production non autorisée.**
