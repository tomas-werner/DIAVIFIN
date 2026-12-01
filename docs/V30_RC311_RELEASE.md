# RC31.1 — Correction ciblée SQL-02 / SQL-03

## Objectif et choix techniques

La normalisation est progressive, et non une fusion implicite des bases. Les codes `local.*` restent inchangés dans le catalogue et les données du pilote afin de conserver les identifiants historiques, les permissions et la navigation. Les alias suivants désignent les cibles de projection de recette, et non des tables déjà utilisées par le backend collaboratif.

| Source pilote | Cible déclarée | Règle |
|---|---|---|
| `local.group` | `core.company_group` | Réutilisation ; lien société par ID de groupe et organisation |
| `local.sector` | `core.sector_directory` | Nouveau répertoire par société ; correspondance exacte du nom sélectionné ; pas de modification du référentiel global |
| `local.collaborator` | `core.collaborator_directory` | Nouveau répertoire par société ; `function` → `job_function` ; aucun compte utilisateur ni droit créé |
| `local.group_package` | `reporting.group_package` | Réutilisation ; société, période, code du périmètre et entité déclarés |
| `local.group_elimination` | `reporting.group_elimination` | Réutilisation ; rapprochement explicite, plafonds cumulés vérifiés |
| `workflow.task` | `workflow.task` | `collaborator_id` vers répertoire société, distinct de `assigned_to` vers `core.app_user` |

Le référentiel `reference.sector` reste inchangé. Si un secteur sélectionné n'est pas un code initial et ne correspond pas exactement à une ligne locale, la simulation refuse le dossier. Un secteur local n'est pas assimilé à un code officiel. Un même nom ambigu entre répertoires est refusé. Les codes de périmètre des liasses sont ceux déclarés dans le pilote, sans supposer qu'ils constituent des liens juridiques de groupe. Les répertoires locaux sont projetés dans le contexte d'une seule société par dossier ; la déduplication organisationnelle multisociété reste à valider.

Le diagnostic exige des références existantes non archivées, des identifiants uniques, une période cohérente, des montants exacts et l'absence de champs métiers non pris en charge non vides. Les tâches liées à une mission, un compte utilisateur serveur ou un justificatif sont bloquées dans ce périmètre (pas de suppression silencieuse de la relation). Les missions et journaux de travail restent à traiter. Les valeurs d'approbation et les métadonnées historiques ne sont pas importées comme statuts cibles ; leur source et son empreinte restent tracées. Les opérations approuvées dans le pilote ne deviennent pas des écritures officielles en cible.

## Migration 022 et projection

La migration ajoute deux répertoires avec clés composites `(company_id,id)`, `core.company.local_sector_id` et `workflow.task.collaborator_id`. Les FK intersociétés sont refusées par construction ; la recette réelle de ces contraintes et de la sécurité reste obligatoire. Les deux nouvelles tables ont RLS activée sans politique de lecture métier, et aucun droit PUBLIC. Le propriétaire de la base de recette peut y écrire ; ce n'est pas un modèle de sécurité de production. Aucun accès aux répertoires n'est ouvert au lecteur normalisé RC13/RC21.

La simulation réutilise la préparation historique de 19 tables et ajoute six types de projection. Le plan de 25 tables candidates n'est pas une migration complète : le rapport de couverture compte les actifs, les projetables, les exclus et les archivés, ainsi que les champs non vides de la base de projection non transférés. Il conserve l'empreinte et la révision d'origine. Une source invalide bloque la simulation ; les archives et types non couverts sont conservés dans le pilote. Le code `apply_synthetic` est réservé aux tests programmatiques sur une cible PostgreSQL jetable et vide ; il reconstitue le plan à partir de la source, contrôle l'identité de la base et effectue la projection d'extension dans la même transaction que le plan initial. Les identifiants et valeurs relus ainsi que les montants d'élimination sont vérifiés avant validation transactionnelle. Le mode historique refuse un plan d'extension sans extension. Aucun mode d'application de production n'est fourni.

Le diagnostic serveur vérifie la qualité de contrôleur et les droits de lecture complets, travaille sur la révision cohérente et revérifie les accès et la révision avant de retourner les compteurs. L'interface est située dans la page Projection SQL. Le HTML autonome ne peut pas exécuter ce diagnostic serveur ni accéder à PostgreSQL.

## Contrôles effectués

- Audit statique RC31.1 : 147 tables, 717 FK, 2382 colonnes, 267 index explicites, 115/115 formulaires avec cible déclarée, aucun champ de catalogue sans colonne cible après alias, 25 tables candidates ; le lecteur historique reste sur 19 tables. Les déclarations de RLS ne sont pas une preuve d'exécution ou de sécurité réelle.
- Jeu fictif : 11 actifs, 10 projetables (3 historiques et 7 enregistrements d'extension), 1 hors périmètre et 1 archivé. Rejets de références archivées, de secteur non mappé, d'ambiguïté, de liens utilisateur/mission/justificatif non projetés, de montant excessif et de champs non mappés. Simulation sur une vraie copie SQLite vérifiée et endpoint authentifié ; refus d'un éditeur et d'une session absente.
- 25/26 scripts de recette ciblée réussis : 22 contrôles serveur et statiques, dont tests privés MPI, et 3 parcours navigateur. Le dernier parcours historique `smoke_review.py` n'a pas terminé dans la limite de temps de la commande groupée. Il n'est pas compté comme réussite. Le test métier `test_review_transactions.py` et le nouveau navigateur ont réussi ; le dernier test historique avait réussi en RC30.4. Les branches PostgreSQL conditionnelles n'ont pas été exécutées.
- PostgreSQL : 12 profils préparés avec un profil `legacy` qui installe les migrations jusqu'à 022 sur une base fraîche et lance les assertions réelles de mapping, RLS déclarée, absence de droits et FK intersociétés. 0/12 exécutés ; pas de Docker, psql ni psycopg dans cet environnement.

## Critères de suite

SQL-03 progresse mais reste ouvert jusqu'à exécution PG et validation fonctionnelle des cibles. SQL-02 reste ouvert : extension des mappings transactionnels, réconciliation des projections comptables et générales, choix formel des sources maîtres, preuve de reprise et bascule/repli. Proposition : conserver le pilote comme source opérationnelle jusqu'à validation d'une migration complète, et interdire toute double écriture ; Sage comme registre officiel durant la transition reste à confirmer. Les autres écarts RC30.4 restent ouverts, notamment Sage/Avialux, états officiels MPI, sécurité indépendante et infrastructure. Aucun chiffre MPI n'est inventé, aucune écriture réelle n'est transmise. Décision NO-GO production.
