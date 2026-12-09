# RC05.4 — Adaptateur de rapports Cloud4 (recette locale uniquement)

**Ne pas installer ce rôle sur Neon.** Le fichier `01_ROLE_RECETTE.sql` est une extension de recette locale, pas une migration de production. Il crée un rôle NOLOGIN avec accès aux trois fonctions de restitution existantes. L'administrateur de recette doit rattacher un login individuel à ce rôle seul et aux droits métier de la société dans `cloud4.login_scope`, `core.company_access` et `core.organization_member`. Aucun secret dans le ZIP. Ne jamais utiliser un superutilisateur pour le lecteur.

Le programme refuse les URL distantes, les autres bases, les identités privilégiées, les appartenances supplémentaires, les droits directs sur les tables et séquences, la propriété d'objets et les fonctions applicatives accessibles hors liste. Les fonctions historiques contrôlent la société et l'acteur par `session_user`. Le programme utilise une transaction REPEATABLE READ READ WRITE avec verrous historiques FOR SHARE, mais sans API de mutation, et effectue systématiquement ROLLBACK. Le mode READ ONLY de PostgreSQL est incompatible avec ces verrous. Les extensions système restent hors audit des fonctions applicatives. Cette recette ne certifie pas RLS, les droits de production ou les fonctions de sécurité sur une installation physique.

La recette automatisée du profil `cloud-journal` installe l'ensemble des prérequis sur un cluster Docker jetable, ajoute le rôle, crée un dossier fictif et tente une comparaison exacte des rapports PostgreSQL avec la référence indépendante SQLite. Elle vérifie également les accès inter-sociétés et les droits de lecture et d'écriture. La base et les rôles ne sont pas réutilisés en production.

Depuis la racine du projet, dans un environnement isolé :

```bash
python -m pip install -r backend/requirements-postgres.txt httpx
python tests/test_normalized_pg_adapter_rc054.py
python -m tools.recipe_postgres_rc301 --profile cloud-journal --execute --report /tmp/diavifin_rc054_postgres.json
```

Docker local et `psql` nécessaires. Le dernier appel ne lit pas les secrets Neon, crée puis supprime son propre cluster jetable. Le fichier `02_REQUETE_FICTIVE.json` montre le contrat, pas les identifiants d'une vraie base. L'outil CLI `python -m backend.normalized_pg_adapter --recipe-only --input ... --report ...` requiert une URL de recette locale autorisée par les variables d'environnement, et écrit un nouveau rapport privé sans écraser les précédents. L'arrêté commence au premier jour de l'exercice. Maximum dix comptes bancaires. Le rapport exige des preuves de relevés continus. Les reports bancaires inter-exercices sont bloqués dans cet adaptateur.

**État de livraison :** SQLite indépendant et transport PostgreSQL simulé testés. Installation physique du rôle, fonctions PostgreSQL, contrôle inter-sociétés réel et parité physique non exécutés ici. Les scripts historiques de lettrage, banque, contrepassation et continuité figurent dans le profil; leurs résultats physiques restent à obtenir. Aucun lien avec une base réelle ni autorisation de production.
