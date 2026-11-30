# DIAVIFIN RC12 — Audit SQL et architecture

**Périmètre :** audit des sources réellement livrées dans le ZIP RC11 (233 fichiers, CRC valide), comparaison avec l'arborescence RC11, correction et recette sur données exclusivement synthétiques. Aucune intervention sur une base active. Les fichiers Sage, bases, clés et identifiants réels ne font pas partie de la livraison.

## 1. Architecture réellement en place

```mermaid
flowchart TD
  A[HTML autonome / IndexedDB] -->|collecte locale / import| A
  B[Navigateur collaboratif] --> C[FastAPI : session, MFA, droits]
  C --> D[Services de validation et transactions]
  D --> E[(Base pilote : 18 tables)]
  E --> F[État JSON canonique par société]
  E --> G[Projection registre + révisions + événements]
  E --> H[Coffre, preuves, tâches et politiques]
  D --> I[Moteur financier Node.js]
  I --> D
  E -->|copie SQLite vérifiée| J[Passerelle hors ligne : 8 tables]
  J -. transfert recette uniquement .-> K[(Cible PostgreSQL normalisée : 132 tables proposées)]
  K --> L[Vue de contrôle et schéma analytique cible]
```

- Le HTML autonome utilise IndexedDB et n'est pas un client PostgreSQL.
- Le serveur collaboratif utilise SQLAlchemy. Son unité transactionnelle est le dossier société, avec un instantané JSON canonique et une projection de lignes indexées, tous deux écrits dans la même transaction. Les révisions et événements servent à la concurrence optimiste et à la traçabilité. Une écriture série par dossier utilise un verrou via UPDATE sans changement logique. Les lectures filtrées ne reçoivent pas le JSON brut.
- Le moteur financier Node.js est appelé par le serveur sur une entrée bornée; les nouveaux rapports portent les preuves sources. Les autres moteurs ne sont pas tous exécutés côté serveur.
- Les tâches nominatives, le coffre, les preuves et les politiques ont leurs propres tables pilotes. Les anciennes missions locales ne sont pas automatiquement migrées.
- Le **socle normalisé n'est pas la base utilisée en direct par les écrans**. Il a des identifiants bigint, ses propres comptes et rôles, et des états de workflow différents du registre pilote. La passerelle ne couvre que huit tables, hors approbations. `pilot_bridge.source_map` est créé lors d'un transfert de recette et n'est pas compté dans les 132 tables du schéma normalisé proposé.
- RC12 impose une séparation des bases pilote et cible normalisée dans les chemins de bootstrap/recette. Pas de double écriture ni de synchronisation silencieuse.

## 2. Inventaire vérifiable

Méthode : `tools/audit_schema.py` analyse les déclarations CREATE TABLE, les clés uniques/primaires, REFERENCES, les ALTER ADD des migrations et les CREATE INDEX/VIEW/FUNCTION/TRIGGER de ce dépôt. Il contrôle les cibles, les colonnes et la présence d'une clé candidate référencée. Il analyse aussi les tuples de configuration. **Ce n'est ni un parseur PostgreSQL complet ni un test d'exécution**. Les corps PL/pgSQL, permissions effectives, plans EXPLAIN, concurrence PostgreSQL et tous les comportements des contraintes restent à exécuter. Les chiffres incluent les tables techniques et de référence. Les fonctions sont comptées par nom et les index explicites n'incluent pas les index implicites PK/UNIQUE.

| Élément | Fondation | Cible RC11 avec migrations 0002/009/010 | Cible RC12 proposée |
|---|---:|---:|---:|
| Schémas | 18 | 18 | 18 |
| Tables | 126 | 131 | 132 |
| Colonnes | 2 197 | 2 272 | 2 275 |
| Clés étrangères déclarées | 662 | 687 | 688 |
| Clés uniques/primaires reconnues | 297 | 309 | 310 |
| Index explicites | 225 | 230 | 245 |
| Vues | 19 | 20 | 21 |
| Fonctions nommées | 16 | 17 | 22 |
| Triggers déclarés | 218 | 223 | 230 |
| Erreurs de références/clefs structurelles détectées | 0 | 0 | 0 |
| FK sans préfixe complet d'index non partiel | 511 | 529 | 514 |

Aucune FK simple entre deux tables toutes deux dotées d'un `company_id` n'a été signalée par l'heuristique comme dépourvue du contexte société. Ce n'est pas un audit d'autorisation : les références à `core.company`, `core.app_user`, les relations d'organisation et les droits sont des sujets distincts. La liste exhaustive des candidats d'index est dans `SQL_INVENTORY_RC12.json`. Un index sur chaque FK n'est pas systématiquement utile : sélectionner sur la charge, les jointures, les suppressions et les coûts d'écriture. Les 15 index proposés sont ciblés sur les chemins comptables, documentaires et opérationnels.

### Dictionnaire et passage des formulaires aux tables

- Fondation : 107 définitions de formulaire et 1 593 champs SQL, tous associés à une table/colonne reconnue statiquement.
- Catalogue navigateur : 115 formulaires, 1 645 champs. 110 formulaires ont une table de même code dans la cible avec migrations; cinq sont des extensions `local.*`. Pour les 110, seul `workflow.task.collaborator_id` n'a pas de colonne homonyme. Le champ pilote pointe sur un collaborateur local, alors que `workflow.task.assigned_to` référence `core.app_user`. La liaison n'est pas automatique : une correspondance explicite avec un compte authentifié est indispensable.
- Les formulaires locaux `local.group_package` et `local.group_elimination` ont des modèles normalisés proposés dans `reporting`, mais leurs noms et champs ne sont pas des mappings SQL automatiques. Voir le JSON. La correspondance de noms ne garantit ni la compatibilité sémantique ni la présence d'une route SQL.

## 3. Anomalies et corrections

| Constat | Correction RC12 | Validation réelle |
|---|---|---|
| ZIP RC11 omettait `backend/financial_runner.cjs` (présent dans les sources) | Restauration, liste de ressources obligatoires, manifeste SHA-256, test de contenu/CRC du ZIP, préflight moteur | Fichier retrouvé; trois tests auparavant en échec réussissent après correction |
| `create_all()` ne répare pas une colonne ou contrainte existante | Contrôle physique avant/après bootstrap : colonnes, types, nullabilité nécessaire, PK, FK et unicités, index attendus | SQLite réellement créé et schémas altérés rejetés |
| Deux modèles de base risquaient d'être confondus | Bootstrap PostgreSQL refuse le mélange avec schémas core/accounting; passerelle et recettes refusent la cible mixte | Code et tests de préparation; exécution PostgreSQL non réalisée |
| Identifiants SQL dynamiques de la passerelle dépendaient du constructeur interne | Contrat explicite table/colonnes/références, ordre de transfert, vérification du statut brouillon | Tests d'entrées altérées et préparation réelle SQLite |
| Date de période contrôlée uniquement lors des écritures de période | Protection de la modification de l'exercice parent; verrous et contrôle des périodes liées aux écritures/approbations | Migration SQL proposée + test PostgreSQL rédigé, non exécuté |
| Suppression d'écriture comptabilisée non explicitement bloquée au niveau en-tête | Protection DELETE, date comptable et période/exercice ouverts au posting, état reversed direct interdit | Migration + tests SQL rédigés, non exécutés |
| Types numériques PostgreSQL peuvent accepter NaN | Contraintes finitude sur six domaines | Migration + test SQL rédigés, non exécutés |
| Version de mapping utilisée par une base officielle pouvait être modifiée | Registre `accounting.mapping_release`, versions figées après sélection, sans modification destructive des anciens enregistrements | Migration + tests SQL rédigés, non exécutés |
| Contrôle de mapping global non daté, compte CPC à clôture zéro pouvant disparaître | Vue `accounting.v_mapping_basis_control` par base/date/compte/type; classification déclarée, `other` en revue manuelle | Migration + tests SQL rédigés, non exécutés |
| Performance FK et jointures | 15 index candidats prioritaires, autres candidats recensés | Inventaire statique, aucun EXPLAIN PostgreSQL ni mesure de gain |

La nouvelle vue de mapping est un **diagnostic**, pas un bilan automatique ni une certification CGNC. Une version de mapping déjà utilisée mais incomplète doit être corrigée en nouvelle version. Le registre de gel évite les changements ultérieurs des règles; il ne rend pas immuables toutes les données de référence ni les changements de sélection de source. Les agrégats historiques doivent rester des instantanés figés. Les contraintes SQL de posting/validation du modèle normalisé ne se substituent pas aux contrôles et droits du pilote. La recette SQL est à effectuer en isolation READ COMMITTED et avec essais concurrents; la migration n'est pas autorisée en production.

## 4. Architecture cible recommandée (choix de conception, à valider)

1. Conserver une seule source de vérité par périmètre. Pendant la transition, le pilote reste canonique et les exports normalisés sont des copies de recette. Aucun dual-write.
2. Exécuter deux recettes PostgreSQL sur bases distinctes, verrouiller les versions et configurer rôles SQL minimaux. Le compte de migration est distinct du compte runtime. Mettre en place RLS ou API garantissant l'isolation, tests négatifs inter-sociétés, et protection des vues/fonctions; ne pas exposer `core.has_company_access` comme une sécurité suffisante. Aucune politique RLS de production n'est fournie par cette migration. Ne pas confier au client `app.user_id` comme preuve d'identité.
3. Créer une correspondance persistante d'identifiants, états, devises, dates et références. Valider par compte et par exercice avec balance officielle; conserver preuves, rejets, champs exclus. Le pilote autorise des rubriques ayant même code mais côtés/unités distincts, tandis que la clé normalisée est (société, snapshot, type, code) : décider du contrat métier avant migration, ne pas fusionner silencieusement.
4. Porter d'abord les agrégats comptables et les états (huit tables déjà couvertes en préparation), puis clients/fournisseurs, trésorerie, actifs, fiscalité, prévisions, risques, équipes et reporting. Chaque domaine reçoit API transactionnelle, validations, audit, tests et procédure de reprise. Les 124 autres tables de la cible RC12 ne sont pas prises en charge par la passerelle existante.
5. Recette du mapping CGNC et des calculs sur états financiers signés. Les extractions Sage déjà analysées ne suffisent pas. Contrôler les mouvements, les reports à nouveau, les rapprochements et la couverture avant toute approbation.
6. Basculer seulement après réconciliation complète et validation conjointe finance/IT. Export de sauvegarde vérifié, gel des écritures, reprise testée, audit et décision Go/No-Go. Pour BI, exposer des vues ou datasets en lecture seule et à périmètre autorisé, pas d'accès direct aux tables sensibles.

## 5. Exécution reproductible

Depuis le dossier décompressé, sans connecter une base réelle :

```sh
python tools/package_release.py --check-only
python tools/audit_schema.py --output docs/SQL_INVENTORY_RC12.json
python tests/test_schema_rc12.py
python run_recipe.py
```

Pour PostgreSQL, créer deux bases **jetables** `diavifin_test_pilot` et `diavifin_test_normalized` sur une instance PostgreSQL 16 isolée. Définir les variables PGHOST/PGPORT/PGUSER/PGPASSWORD/PGDATABASE adaptées à chacune. Les scripts exigent `diavifin_test_*` et vérifient le périmètre vide. Ne jamais utiliser les noms/identifiants de production.

```sh
# Première base : DDL canonique du pilote, puis tests API (URL de test explicite)
bash database/recipe_pilot_rc12.sh
# Deuxième base : fondation, migrations métier, tests SQL (ROLLBACK des fixtures)
bash database/recipe_normalized.sh
```

`tests/test_records.py` teste le pilote PostgreSQL si `DIAVIFIN_TEST_DATABASE_URL` pointe explicitement vers la première base et `DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST=1`. `tests/test_normalized_bridge.py` teste le transfert sur la seconde, après la recette SQL, avec les mêmes gardes. Le workflow GitHub fourni orchestre ces environnements séparés mais n'a pas été exécuté sur GitHub dans cette livraison. PostgreSQL et son driver sont absents ici; l'installation via pip est bloquée par la résolution réseau. Ne pas interpréter le DDL compilé comme un SQL exécuté.
