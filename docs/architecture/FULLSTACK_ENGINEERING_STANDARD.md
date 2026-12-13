# FULLSTACK ENGINEERING STANDARD

**Version :** 1.0 — proposition de référentiel  
**Date :** 13 décembre 2026  
**Périmètre :** nouveaux projets et évolution progressive des applications existantes  
**Principe directeur :** standardiser la méthode de conception, jamais imposer une stack.

## 1. Objet et niveaux du standard

Ce référentiel définit une base commune de conception, de développement, de sécurité, de test et de maintenance. Il s'applique aux applications web, API, outils internes, ERP, CRM et SaaS, avec un niveau d'exigence proportionné aux risques et à la complexité. Il s'agit d'un standard de travail proposé, et non d'une norme universelle certifiée.

| Niveau | Nature | Contenu |
|---|---|---|
| Permanent | Principes | Modularité, séparation des responsabilités, sécurité, traçabilité, tests et documentation |
| Adaptable | Organisation | Modules, couches, contrats, dossiers, workflows et contrôles |
| Variable | Technologies | Langages, frameworks, bases de données, fournisseurs, hébergement et outils CI/CD |

**Vocabulaire normatif :** DOIT = exigence de ce référentiel applicable au périmètre ; DEVRAIT = pratique recommandée, dérogation motivée ; PEUT = option. Une exigence non applicable est indiquée N/A avec justification. Toute exception significative est documentée et validée par le responsable du projet.

## 2. Sélection du niveau de complexité

| Critère | N1 — Simple | N2 — Intermédiaire | N3 — Complexe |
|---|---|---|---|
| Exemple | Portfolio, site vitrine, petit CRUD | CRM, dashboard, SaaS | ERP, système financier, plateforme sensible |
| Organisation | Composants et services | Modules fonctionnels | Monolithe modulaire et Clean Architecture ciblée |
| Métier | Règles simples | Cas d'utilisation identifiés | Invariants, transactions, DDD sélectif |
| Persistance | Directe via une couche dédiée si nécessaire | Repositories selon le besoin | Ports de persistance et transactions explicites |
| Tests | Parcours critiques | Unitaires, intégration et E2E ciblés | Tests métier, architecture, sécurité, intégration et E2E |
| Exploitation | Déploiement reproductible | CI/CD et suivi des erreurs | Préproduction, restauration vérifiée, supervision et GO formel |
| Documentation | README | README, API et ADR | Architecture, ADR, ERD, contrats, runbooks et preuves |

Le niveau est choisi avant développement selon la complexité métier, le risque, la confidentialité, la volumétrie, la disponibilité attendue, les intégrations et la capacité de maintenance. Un projet simple manipulant des données sensibles exige des contrôles de sécurité renforcés, indépendamment de son niveau. Ne pas créer de couches vides pour satisfaire une convention.

## 3. Principes permanents

- **Modularité :** chaque module a une responsabilité métier identifiable, un propriétaire logique et une interface publique explicite.
- **Separation of Concerns :** distinguer entrées/sorties, orchestration, règles métier et détails techniques.
- **SOLID :** responsabilités cohérentes, extensions maîtrisées, contrats substituables, interfaces ciblées et inversion des dépendances lorsque pertinente.
- **KISS, DRY, YAGNI :** préférer une solution simple ; éviter les duplications de règles métier et les abstractions spéculatives.
- **Clean Architecture :** isoler les décisions métier des frameworks et fournisseurs lorsque la complexité le justifie [1].
- **Modular Monolith :** point de départ pour les applications métier non triviales. Microservices uniquement lorsque des besoins documentés d'autonomie, de disponibilité ou de mise à l'échelle justifient leurs coûts.
- **DDD sélectif :** employer le vocabulaire métier et des frontières de domaine ; introduire agrégats, objets-valeurs ou événements uniquement lorsqu'ils apportent un bénéfice réel.
- **Infrastructure remplaçable :** isoler les fournisseurs derrière des contrats stables, sans prétendre qu'un changement de fournisseur est gratuit (migration, performances, fonctionnalités et coûts restent à évaluer).

## 4. Arborescences de référence

### N1 — Structure légère

```text
project/
├── src/
│   ├── features/
│   ├── shared/
│   └── config/
├── tests/
├── docs/                 # si nécessaire
├── .gitignore
├── .env.example          # si configuration externe
└── README.md
```

### N2/N3 — Structure de référence, adaptable

```text
project/
├── apps/
│   ├── frontend/
│   │   ├── public/
│   │   └── src/
│   │       ├── presentation/       # routes, pages, layouts
│   │       ├── features/           # composants et logique par fonctionnalité
│   │       ├── shared/             # design system, utilitaires, client HTTP
│   │       ├── config/
│   │       └── assets/
│   └── backend/
│       └── src/
│           ├── modules/
│           │   └── example/
│           │       ├── domain/
│           │       ├── application/
│           │       ├── infrastructure/
│           │       └── presentation/
│           ├── shared/
│           ├── infrastructure/     # clients et adaptateurs techniques communs
│           ├── config/
│           └── bootstrap/          # assemblage et injection des dépendances
├── packages/
│   ├── contracts/                 # schémas de contrats indépendants du langage
│   └── ui/                        # facultatif : composants partagés
├── database/
│   ├── schema/
│   ├── migrations/
│   ├── seeds/                     # données fictives ou autorisées
│   └── views/
├── tests/
│   ├── unit/
│   ├── integration/
│   ├── architecture/
│   ├── security/
│   └── e2e/
├── docs/
│   ├── architecture/
│   ├── api/
│   ├── decisions/
│   └── runbooks/
├── infrastructure/                # déploiement, IaC, conteneurs si utiles
├── scripts/
├── .github/workflows/             # si GitHub Actions retenu
├── .env.example
├── .gitignore
└── README.md
```

Un monorepo est un choix de gestion des sources, pas une obligation architecturale. Les conventions natives du framework priment sur les noms de dossiers lorsque les responsabilités restent distinctes. Dans un projet sans backend autonome, les couches peuvent être colocalisées. Le dossier `infrastructure/` racine concerne le déploiement ; celui du backend contient les adaptateurs exécutés par l'application.

## 5. Règles de dépendance

| Couche | Responsabilité | Peut dépendre de |
|---|---|---|
| Domain | Entités, objets-valeurs, invariants, politiques | Domaine, primitives et noyau métier explicitement partagé |
| Application | Cas d'utilisation, ports, orchestration, transactions | Domaine et contrats nécessaires |
| Infrastructure | Repositories, drivers, SDK, stockage, adaptateurs | Ports application/domaine et bibliothèques techniques |
| Presentation | Routes, contrôleurs, validation de transport, réponses | Cas d'utilisation et contrats de transport |
| Bootstrap | Configuration, assemblage des implémentations | Toutes les couches nécessaires à l'assemblage |

```mermaid
flowchart LR
    P[Presentation] --> A[Application]
    A --> D[Domain]
    I[Infrastructure] --> A
    I --> D
    B[Bootstrap] --> P
    B --> A
    B --> I
```

Les flèches représentent les dépendances du code, pas l'ordre des appels d'exécution. En exécution, un cas d'utilisation appelle un port de persistance, dont l'implémentation est injectée au démarrage.

- Le domaine ne DOIT pas importer un contrôleur HTTP, un SDK cloud ou un ORM lorsque Clean Architecture est retenue.
- Les règles métier faisant autorité sont exécutées côté serveur, indépendamment des validations d'ergonomie côté client.
- Les modules échangent via leurs interfaces publiques (services, contrats ou événements), jamais par import de détails privés. Les écritures dans les données d'un autre module passent par son interface ou une orchestration explicitement définie.
- Les dépendances circulaires DOIVENT être évitées ; un graphe de dépendances et des tests d'architecture sont recommandés en N3.
- Le partage de données pour le reporting PEUT utiliser des projections ou vues en lecture seule ; il ne crée pas une seconde source transactionnelle.

### Contrats en pseudo-code (indépendants du langage)

```text
PORT EntityRepository
    findById(context, id) -> Entity | NotFound
    save(context, entity, expectedVersion) -> Entity

PORT UnitOfWork
    execute(operation) -> Result

PORT DocumentStorage
    store(context, stream, metadata) -> StorageReference
    read(context, reference) -> Stream
    delete(context, reference) -> Result
```

Les ports expriment les besoins des cas d'utilisation ; pas de types SDK ni de modèle ORM dans ces contrats. `context` porte les identités et périmètres autorisés. Les références de stockage sont opaques pour le domaine. Les opérations distribuées (base + stockage) ne sont pas supposées atomiques : prévoir idempotence, états intermédiaires, compensation ou outbox selon le besoin.

## 6. Conventions de nommage et de configuration

| Élément | Convention proposée |
|---|---|
| Dossier métier | Nom stable et explicite : `accounting`, `orders`, `billing` |
| Cas d'utilisation | Verbe + objet : `approve_budget`, `CreateOrder` selon le langage |
| Entité | Nom métier singulier |
| Port | Nom de capacité ou contrat : `DocumentStorage`, `OrderRepository` |
| Adaptateur | Fournisseur + rôle : `CloudinaryStorage`, `PostgresOrderRepository` |
| API HTTP | Ressources explicites, versionnement si nécessaire : `/api/v1/orders` |
| Tables SQL | Convention cohérente, recommandation `snake_case` |
| Migration | Identifiant ordonné unique + description, selon l'outil retenu |
| Tests | Fonctionnalité et comportement vérifié, convention native du framework |
| ADR | `NNNN-short-title.md` |
| Variables d'environnement | `UPPER_SNAKE_CASE` |
| Commits | `feat:`, `fix:`, `refactor:`, `test:`, `docs:`, `chore:` ou convention équivalente |

Le code DOIT respecter le style idiomatique du langage, avec formatage automatique lorsque disponible. Les termes métier restent cohérents avec le glossaire. Les environnements `local`, `test`, `staging`, `production` ont des configurations isolées ; le programme valide les paramètres requis au démarrage et échoue de façon sûre si un paramètre critique manque.

Le fichier `.env.example` ne contient que des valeurs fictives ou des placeholders. Les secrets réels sont injectés côté serveur ou via un gestionnaire de secrets, exclus de Git, des logs, des artefacts et du frontend. Un secret divulgué doit être révoqué et remplacé ; sa suppression du dernier commit ne suffit pas.

## 7. Données et services externes

### 7.1 Persistance et intégrité

- Identifier la source faisant autorité pour chaque domaine, les relations, les contraintes d'intégrité et les frontières de transaction.
- Versionner les modifications de schéma ; tester l'installation à neuf et l'évolution depuis une version représentative. Ne pas réécrire les migrations déjà appliquées en production.
- Prévoir les droits minimaux, la séparation des comptes applicatifs et de migration, la protection des données, la rétention et la restauration.
- Pour une migration risquée : sauvegarde vérifiée, étapes compatibles, reprise idempotente et rapprochement avant bascule. Préciser le plan de retour arrière ou de correction en avant.
- Les données de test sont fictives ou anonymisées/masquées suivant une procédure autorisée. Une copie de base de production demeure sensible.

### 7.2 Neon — fournisseur PostgreSQL facultatif

Neon se situe dans l'infrastructure ; l'application dépend de ports ou d'une couche de persistance, pas de l'identité du fournisseur. Utiliser une connexion poolée pour les charges compatibles et une connexion directe pour les migrations ou fonctionnalités exigeant une session dédiée ; valider avec le driver et l'ORM [2]. Le choix des branches et projets Neon doit préserver l'isolation des accès et des données [3]. Une branche de test n'est pas nécessairement anonymisée.

Variables indicatives : `DATABASE_URL`, `DATABASE_DIRECT_URL`. N'exposer aucune URL avec identifiants au navigateur. Les comptes de migration et de service doivent être distincts lorsque le risque le justifie. Pour les applications multi-tenant, tester l'isolation intersociétés et les règles RLS si utilisées, notamment avec le pooling et le contexte transactionnel.

### 7.3 Cloudinary — fournisseur média facultatif

Les métadonnées métier (identifiant interne, propriétaire, organisation, type, taille, empreinte, état, référence externe) sont persistées dans la base. Le fournisseur reçoit les objets binaires. L'identifiant fournisseur et le type de livraison restent des détails de l'adaptateur.

- Ne jamais exposer `CLOUDINARY_API_SECRET` au client ; les signatures d'upload authentifiées sont générées côté serveur [4].
- Un upload signé ne garantit pas la confidentialité du fichier livré. Définir un mode d'accès protégé, autoriser chaque lecture, puis émettre un lien adapté et limité dans le temps ou servir le fichier via une passerelle autorisée [5].
- Pour les fichiers sensibles : classification, contrôle de taille/type réel, analyse de contenu selon risque, chiffrement approprié, journalisation et suppression contrôlée. Un objet chiffré opaque peut empêcher certaines transformations média ; documenter le compromis.
- Gérer les échecs entre stockage et base : état `pending`/`ready`/`failed`, nouvelle tentative sûre, vérification des empreintes et nettoyage des objets orphelins après délai contrôlé.

### 7.4 Autres intégrations facultatives

| Capacité | Exemples de fournisseurs | Contrat métier/technique |
|---|---|---|
| Stockage objet | Backblaze B2, S3-compatible | `ObjectStorage`, `BackupStore` |
| Messagerie | SMTP, API email | `NotificationSender` |
| Cache | Redis ou autre | `CacheStore` |
| Comptabilité | Sage ou autre ERP | `AccountingExchange` |
| BI | Power BI ou autre | Projections et exports gouvernés |
| Identité | OIDC, fournisseur local | `IdentityProvider` |

Pour tout fournisseur : authentification minimale, délais d'attente, tentatives bornées pour opérations idempotentes, erreurs normalisées, logs sans secrets, tests de contrat, coûts/quotas, réversibilité et responsabilité de support. Le choix du fournisseur est un ADR, pas une règle universelle.

## 8. API et interface utilisateur

Les API doivent valider les entrées, contrôler l'identité et les droits sur chaque ressource, retourner des erreurs stables sans détails sensibles et exposer leurs contrats (OpenAPI pour HTTP si pertinent [6]). Prévoir pagination, filtres, versionnement compatible, identifiants de corrélation et idempotence pour les opérations à risque de duplication. Tester l'absence de fuite de données entre utilisateurs et sociétés.

Le frontend est organisé par fonctionnalités ; les routes assemblent les écrans, `shared` contient uniquement des composants réellement réutilisables. Les états chargement, erreur, vide, succès et accès refusé doivent être traités. Vérifier navigation clavier, accessibilité et adaptation mobile selon le périmètre. Aucun contrôle d'accès uniquement côté client ne remplace le serveur.

## 9. Qualité, sécurité et industrialisation

| Contrôle | Critère de réalisation |
|---|---|
| Tests unitaires | Invariants métier et cas limites, sans dépendance externe inutile |
| Tests d'intégration | Base, migrations, API et contrats des adaptateurs |
| E2E | Parcours critiques et erreurs, avec données synthétiques |
| Architecture | Frontières des modules et dépendances autorisées, selon niveau |
| Sécurité | Authentification, autorisation, entrées, secrets, dépendances, isolation |
| CI | Formatage/lint, compilation si applicable, tests, contrôle de secrets et dépendances |
| Livraison | Artefact identifié, version, commit, configuration et preuves des tests |
| Exploitation | Logs structurés, métriques utiles, alertes et procédures de reprise |

Sécurité : appliquer une sélection documentée d'exigences OWASP ASVS [7] pour les applications web. Prévoir TLS, droits minimaux, gestion de session, MFA lorsque justifiée, protections contre injections et CSRF selon architecture, rotation des secrets et traçabilité des opérations sensibles. Aucun niveau de sécurité n'est déclaré atteint sans preuves de contrôle.

Git : branche courte et revue avant intégration recommandées pour les changements significatifs ; protéger la branche de référence et rendre les contrôles CI requis lorsque possible. Les petites corrections en solo peuvent suivre un processus allégé et traçable. Les environnements sensibles ne sont pas modifiés automatiquement sur le seul succès de CI : l'autorisation de déploiement est définie par le projet.

Sauvegardes : fixer RPO (perte de données maximale acceptable) et RTO (durée cible de reprise), rétention, chiffrement et séparation des droits. Tester la restauration dans un environnement isolé. Ne jamais confondre présence d'une sauvegarde et capacité démontrée de restauration.

## 10. Checklist d'adaptation et de démarrage

### A — Cadrage
- [ ] Objectif métier, utilisateurs et périmètre définis.
- [ ] Niveau N1/N2/N3 sélectionné et justifié.
- [ ] Exigences de sécurité, performance, disponibilité et conformité identifiées.
- [ ] Choix technologiques comparés : compétences, coût, maintenance, portabilité et risques.
- [ ] ADR des décisions significatives rédigés.

### B — Conception
- [ ] Modules, responsabilités, interfaces et flux métier cartographiés.
- [ ] Modèle de données et sources faisant autorité définis, si nécessaires.
- [ ] Contrats API/ports et erreurs documentés.
- [ ] Environnements isolés et secrets protégés.
- [ ] Fournisseurs externes sélectionnés uniquement si nécessaires ; stratégie de remplacement prévue.

### C — Développement
- [ ] Arborescence adaptée et README permettant de lancer le projet.
- [ ] Cas d'utilisation critiques testés et code formaté.
- [ ] Migrations versionnées et données de démonstration non sensibles.
- [ ] Authentification/autorisation et contrôles des ressources vérifiés.
- [ ] CI exécutable et reproductible sur le commit candidat.

### D — Réception et exploitation
- [ ] Tests requis réussis, anomalies résiduelles évaluées et acceptées.
- [ ] Tests de restauration et procédures d'exploitation validés, si applicables.
- [ ] Documentation utilisateur et technique adaptée au périmètre.
- [ ] Artefact et commit de livraison identifiés ; plan de retour arrière défini.
- [ ] Autorisation de mise en service obtenue selon les responsabilités du projet.

**Definition of Done (fonctionnalité) :** critères métier satisfaits ; contrôles d'accès vérifiés ; tests pertinents réussis ; contrats/migrations/documentation mis à jour ; changements traçables ; risques résiduels explicités. Une fonctionnalité terminée ne signifie pas que le système entier est prêt pour la production.

## 11. Fiche projet à compléter

| Champ | Décision du projet |
|---|---|
| Nom et objectif | À renseigner |
| Niveau / justification | À renseigner |
| Modules principaux | À renseigner |
| Frontend / backend | À choisir selon le besoin |
| Persistance / ORM | À choisir ou N/A |
| Documents / stockage / sauvegarde | À choisir ou N/A |
| Authentification et droits | À renseigner |
| Hébergement / CI / observabilité | À renseigner |
| Classification et résidence des données | À renseigner |
| RPO / RTO / performance | À renseigner ou N/A justifié |
| Tests et critères de réception | À renseigner |
| Responsable technique / métier | À renseigner |
| Dérogations au standard | ADR référencés |

### Modèle d'ADR [8]

```markdown
# ADR-0001 — Titre de la décision

- Date : AAAA-MM-JJ
- Statut : proposé / accepté / remplacé
- Responsable :
- Contexte et contraintes :
- Options étudiées :
- Décision et justification :
- Conséquences positives et négatives :
- Risques et mesures de mitigation :
- Conditions de réexamen :
- Références et preuves :
```

## 12. Application illustrative : DIAVIFIN

**Profil N3 — ERP financier collaboratif.** La V5.0 RC07.2 constitue un patrimoine existant, non une nouvelle application à générer. Le standard ne prescrit ni migration React/NestJS, ni changement obligatoire de langage ou de fournisseur.

| Sujet | Adaptation proposée |
|---|---|
| Stack actuelle | Préserver le backend Python/FastAPI et le frontend HTML/CSS/JS tant que les besoins le permettent |
| Modules | Comptabilité, budget, contrôle de gestion, trésorerie, fiscalité, immobilier, reporting et autres domaines du catalogue existant |
| Données | Conserver les sources historiques et organiser la migration vérifiée vers la cible relationnelle normalisée ; aucune suppression prématurée |
| Intégrations | Neon, Cloudinary, Backblaze, Sage et Power BI derrière les contrats pertinents |
| Règles métier | Montants décimaux exacts ; comptes et tiers sur dix chiffres textuels selon la convention du projet ; isolation intersociétés ; périodes et opérations traçables |
| Budget | Verrouiller la version approuvée sans bloquer les réalisations autorisées ; conserver les versions, justificatifs et contrôles |
| Refactoring | Tests de caractérisation, module pilote, adaptateurs compatibles, migration progressive ; chaque changement est testé sur son propre commit |
| Confidentialité | Aucun export MPI, secret ou donnée réelle dans les dépôts publics ou jeux de test publics |
| Production | Maintenir les critères de recette et GO métier/IT ; un changement de structure seul ne constitue pas une mise en production |

Le bilan du candidat décrit un registre historique distinct de la cible SQL normalisée et des intégrations à valider [9]. Cette illustration ne certifie pas la conformité actuelle du dépôt au standard. Aucun refactoring, push, transfert de données ni changement d'infrastructure n'est réalisé par ce document.

## 13. Références et maintenance

Les choix d'arborescence, niveaux, conventions et checklists sont des propositions propres au présent référentiel ; les références ci-dessous éclairent leurs principes et les contraintes des fournisseurs.

1. Microsoft Learn — [Common web application architectures](https://learn.microsoft.com/en-us/dotnet/architecture/modern-web-apps-azure/common-web-application-architectures).
2. Neon — [Connection pooling](https://neon.com/docs/connect/connection-pooling).
3. Neon — [Branching](https://neon.com/docs/introduction/branching).
4. Cloudinary — [Generating authentication signatures](https://cloudinary.com/documentation/authentication_signatures).
5. Cloudinary — [Media access control](https://cloudinary.com/documentation/control_access_to_media).
6. OpenAPI Initiative — [Specifications](https://spec.openapis.org/).
7. OWASP — [Application Security Verification Standard](https://owasp.org/projects/ASVS).
8. ADR community — [Architectural Decision Records](https://adr.github.io/).
9. DIAVIFIN — [Bilan V5, référence 287df0a](https://github.com/tomas-werner/DIAVIFIN/blob/287df0a/docs/reception_2026-12-13/BILAN_V5.md).

Le document doit être versionné, revu lorsqu'un nouveau besoin significatif apparaît, et adapté par ADR. Les documentations fournisseurs doivent être revérifiées lors de chaque intégration. Toute adoption du référentiel est soumise à validation du responsable du projet.
