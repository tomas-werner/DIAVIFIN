# DIAVIFIN V3.0 — RC30.1 | Infrastructure PostgreSQL et architecture hybride

**Statut : candidat de recette, NO-GO production.** Reprise de RC29.4. Docker/daemon local, `psql` et `psycopg` ne sont pas disponibles ; le téléchargement des composants est bloqué par DNS. Dix profils sont préparés. Le comportement du lanceur est testé par simulation de commandes, ce qui ne valide pas les contraintes, RLS ou la concurrence de PostgreSQL. Aucun transfert réel.

## Architecture et décisions

Multisociété, multisectoriel, aucune IA, propositions validées humainement, exports Excel/CSV et intégration Sage/Avialux prévue. Sage maître des comptes officiels pendant la transition reste une hypothèse à confirmer. Trois périmètres séparés :

| Périmètre | Actuel et cible |
|---|---|
| Pilote (18 tables) | API collaboratives, état canonique et preuves. Copie à l'identique SQLite vers PostgreSQL de recette via RC14, avec vérification des empreintes, pièces, MFA et révocation des sessions. |
| Normalisé (145 tables/713 FK statiquement recensées) | PostgreSQL séparé, socle et projections. Passerelle générale RC21 sur 19 tables métier, projection spécifique RC26 distincte. Les fonctions RC27–RC29 ne sont pas toutes projetées. |
| Sage et Avialux | Échanges neutres ; interfaces natives et droits à confirmer. Pas de double maître, pas d'envoi réel. |

Aucune migration physique ajoutée. La copie du pilote vers PostgreSQL ne constitue pas sa fusion avec le normalisé.

## Lanceur de recette isolé

`compose.rc301.yaml`, `tools/recipe_postgres_rc301.py`, `database/RC301_catalog_audit.sql`, `.github/workflows/postgres-rc301.yml`.

Linux/WSL seulement : socket Docker local `/var/run/docker.sock`. Le plan par défaut vérifie les prérequis, sans démarrage ni connexion. `--execute` crée une instance fictive, avec projet Compose aléatoire, mot de passe aléatoire, port loopback éphémère. Le lanceur filtre les paramètres PostgreSQL/Compose/Docker et DIAVIFIN hérités. Il ne monte ni données métier ni volumes existants. Un conflit de port bloque le démarrage. Identité, PostgreSQL 16 et UTF8 sont vérifiés avant création des bases distinctes. Les profils de projection utilisent une source SQLite synthétique distincte du modèle normalisé. Une relecture physique confirme la présence des lignes en cible. Les délais, échecs et nettoyages sont enregistrés ; un profil échoué ne peut pas être validé. Le nettoyage ne concerne que le projet nouvellement généré. Les sorties brutes sont volontairement exclues des rapports pour protéger les secrets de recette.

| Profil | Vérification prévue |
|---|---|
| normalized | Fondation et migrations jusqu'à 021, sécurité Sage, projection RC26, contrôles et concurrence RC26.1/26.2, inventaire catalogue |
| bridge | Projection et exactitude décimale |
| projection | Projection RC13, RLS multisociété, refus d'écriture |
| commercial | Projection RC21 sur 19 tables, montants commerciaux |
| pilot | Installation des 18 tables, API records et révisions |
| acl | Habilitations de lecture |
| team | Tâches collaboratives, séparation des acteurs |
| transfer | Copie SQLite vers PG, MFA, rôle d'application à privilèges limités, reprise sur copie |
| proposals | Propositions comptables RC27.1 sur pilote PostgreSQL |
| reporting | Reporting RC29.4 et exports sur pilote PostgreSQL |

Le catalogue en lecture seule mesure les schémas, tables, FK, contraintes non validées, triggers désactivés ou non actifs en mode origine, index invalides, présence des politiques sur les 12 tables RLS ciblées et protection des six vues Sage, absence de tables pilotes dans le normalisé. Les seuils de 145 tables/713 FK sont issus de l'inventaire statique et doivent être confrontés à la réalité. Un écart bloque la recette pour examen. Les relations sans préfixe d'index B-tree complet sont indicatives ; aucun index n'est automatiquement ajouté. L'audit ne remplace ni les tests RLS avec logins distincts ni les tests de charge.

## Installation et recette par IT (sans données réelles)

Prérequis : Linux/WSL, Docker Engine local avec Compose v2 acceptant `up --wait`, client PostgreSQL `psql`, Node 22, Python 3.12. L'image `postgres:16` doit être accessible ; son digest reste à figer après validation IT. Ne pas installer sur un serveur de production. Vérifier l'accès au daemon et l'espace disque.

```bash
python -m venv .venv
. .venv/bin/activate
python -m pip install -r backend/requirements-postgres.txt httpx
python -m tools.verify_release
python tools/recipe_postgres_rc301.py
python tools/recipe_postgres_rc301.py --execute --profile normalized --report ~/rc301-normalized.json
python tools/recipe_postgres_rc301.py --execute --report ~/rc301-complet.json
```

Pour le ZIP privé, utiliser `python -m tools.verify_release --private`. Ne pas partager le ZIP MPI dans GitHub. Le workflow CI ajouté peut être lancé sur un dépôt autorisé contenant seulement l'archive source. Il échoue si les profils ne sont pas validés. Aucun CI distant lancé dans cette livraison. Un rapport `plan_only`, `blocked_missing_prerequisites` ou `incomplete_or_failed` ne valide rien. Même dix profils réussis ne valent pas autorisation de production.

Si le nettoyage échoue, le rapport fournit le nom du projet Docker et le port. IT vérifie les labels et n'intervient que sur ce projet, en utilisant le nom exact, `DIAVIFIN_RC301_PORT=<port>` et `DIAVIFIN_RC301_PASSWORD=cleanup-only` pour la résolution Compose, puis `docker --host unix:///var/run/docker.sock compose --project-name <nom> --project-directory . --env-file /dev/null -f compose.rc301.yaml down --volumes --remove-orphans`. Aucun nettoyage Docker global.

## Architecture hybride cible

Proposition à valider avec IT, non déployée. Utilisateurs locaux/distants -> VPN/réseau privé -> proxy TLS -> FastAPI en écoute loopback -> registre central PostgreSQL et coffre documentaire protégé. La projection normalisée reste séparée du registre canonique ; aucun port SQL public. Passerelle Sage locale -> API authentifiée, file d'échange et contrôle humain, pas de SQL direct Sage ni de relance automatique incertaine. Ne pas partager un fichier SQLite sur réseau. Séparer dev/recette/production, comptes et secrets ; chiffrer stockage/sauvegardes, conserver les clés séparément. Le profil TLS actuel `deployment/recipe.env.example` et `backend.commissioning` restent limités à SQLite de recette. Ne pas les présenter comme un profil de production PostgreSQL déjà opérationnel. Dimensionnement, RPO/RTO, certificats et pare-feu restent à définir avec l'entreprise.

## Conditions de bascule (non autorisée)

1. Recette réelle des dix profils, catalogue et plans SQL examinés.
2. Cartographie et réconciliation du pilote et du normalisé ; source canonique explicite, migration versionnée, dry run de copie avec comparaison des empreintes et soldes par société/exercice. Aucun repostage Sage historique.
3. Habilitations société/module/action/niveau, approbation indépendante, révocation, workflows configurables.
4. Restauration réelle en environnement distinct, repli testé, audit de sécurité, charge, concurrence, réseau et TLS.
5. Recette métier (balances officielles MPI, annexes et états réglementaires, connecteurs autorisés Sage/Avialux, Power BI Desktop) ; accord écrit Finance/IT/direction.

Les HTML restent autonomes, ils n'exécutent pas PostgreSQL. Le centre d'exploitation rappelle le lanceur. API et tests de version sont alignés. Voir `docs/TEST_RESULTS_RC301.json` pour la recette locale, `docs/POSTGRES_STATUS_RC301.json` pour le blocage réel. Les workflows paramétrables, la consolidation réglementaire et la clôture définitive demeurent ouverts. Le test historique navigateur RC1 interrompu en RC29.3 reste à rejouer. Prochaine priorité RC30.2 : sécurité, permissions et circuits de validation paramétrables.
