# DIAVIFIN V5.0 RC07.2 — bilan de référence, 13 décembre 2026

## 1. Décision de réception

**Réception technique du candidat réussie, NO-GO exploitation réelle.** Le commit applicatif exact est [0e0f51b7fe93a93a701e182635a465d24989cce5](https://github.com/tomas-werner/DIAVIFIN/commit/0e0f51b7fe93a93a701e182635a465d24989cce5), build HTTP historique 4.0-rc22 / contrat de recette 3.0 RC32.5A. Les 6 workflows sont terminés en succès sur ce SHA. Cette documentation est ajoutée après réception ; tout nouveau SHA a sa propre campagne. Les preuves du candidat précédent ne sont pas réattribuées au nouveau commit.

| Preuve | Résultat |
|---|---|
| [Réception consolidée](https://github.com/tomas-werner/DIAVIFIN/actions/runs/49151713314) | 242 contrôles locaux, 109 navigateur, 57 profils PG16 ; rapports complets |
| [PG16](https://github.com/tomas-werner/DIAVIFIN/actions/runs/49151713341) | Succès |
| [PG18](https://github.com/tomas-werner/DIAVIFIN/actions/runs/49151713356) | Succès, récupération chiffrée isolée |
| [HTTPS / PG](https://github.com/tomas-werner/DIAVIFIN/actions/runs/49151713316) | Succès |
| [Infrastructure](https://github.com/tomas-werner/DIAVIFIN/actions/runs/49151713382) | Succès |
| [Recette synthétique](https://github.com/tomas-werner/DIAVIFIN/actions/runs/49151713315) | Succès |

[ZIP public de recette](https://github.com/tomas-werner/DIAVIFIN/actions/runs/49151713314/artifacts/16692520205) · [Rapport CI](https://github.com/tomas-werner/DIAVIFIN/actions/runs/49151713314/artifacts/16693065045).

Inventaire Git du SHA de référence : 1 776 fichiers versionnés, 233 modules Python de premier niveau backend, 68 pages HTML frontend, 362 fichiers Python de premier niveau tests, 148 fichiers SQL (y compris les scripts de recette et les copies documentaires). Catalogue : 20 modules, 20 familles, 115 formulaires, 1 645 champs. Normalisé : 162 tables, 2 507 colonnes, 778 FK. Le package privé et ses sources comptables restent hors dépôt ; la reconstruction privée et les contrôles d'intégrité ne constituent pas une certification des écritures réelles. Le nombre de fichiers Git et celui du ZIP diffèrent par leurs périmètres et règles d'inclusion.

## 2. Évolution du produit

| Étape | Patrimoine et réalisations | Sources |
|---|---|---|
| Origine Atlas Finance / premières versions | Outil d'analyse financière, collecte et calculs, progressivement transformé en ERP financier collaboratif. Rétrospective fonctionnelle ; le dépôt courant ne prouve pas chaque date ni chaque compte de fichiers des toutes premières versions. | [Historique](../../README.md) |
| V1–V2 | Socle multi-société, gouvernance, droits, dossiers collaboratifs, modules finance, workflow, archive et contrôles. | [Historique](../../README.md) |
| V3 / RC12–RC32.5A | Couche relationnelle, plan comptable et échanges Sage, écritures et propositions, projection, immobilisations, clôtures, fiscalité, trésorerie, engagements, analyse, budget, scoring, contrôles et BI. | [README](../../README.md) |
| Cloud2–10 / V4 RC01–RC22 | PostgreSQL, Cloudinary miroir chiffré, migrations et diagnostics, imports, administration et sécurité, rapprochement, performance, interfaces historiques, contrats de saisie et catalogues. Base RC22 : 150 tables, 2 402 colonnes, 727 FK. | [Audit RC01](../patrimoine/AUDIT_RC01.json), [README](../../README.md) |
| V5 Alpha | Référentiels transactionnels, plan, calendrier, numérotation, grand livre, balance, contrepassation, lettrage, rapprochement bancaire, clôtures, à-nouveaux, continuité bancaire, états de synthèse, résultat, CAF, financement et ETIC. | [Socle](../../LISEZ_MOI_V5_ALPHA_SOCLE_COMPTABLE.md), [États](../../LISEZ_MOI_V5_ALPHA_ETATS_SYNTHESE.md), [ETIC](../../LISEZ_MOI_V5_ALPHA_ETIC.md) |
| V5 RC01 | Conservation du registre historique et manifeste Alpha, cartographie et dossier annuel. 20 modules, 115 formulaires, 1 645 champs. | [RC01](../../LISEZ_MOI_V5_RC01.md) |
| V5 RC02.x–RC03.4 | Budgets normalisés, rapprochement réalisé, coût projet, ventilation analytique, coût à terminaison, stocks/marges, FP&A. Services de recette et visualisations. | [RC03](../../LISEZ_MOI_V5_RC03.md), [RC03.4](../../LISEZ_MOI_V5_RC034.md) |
| V5 RC04–RC04.5 | Centre des formulaires, postes comptable, commercial/trésorerie, contrôle de gestion, analyse/FP&A, espace personnel. | [RC04](../../LISEZ_MOI_V5_RC04.md), [RC04.3](../../LISEZ_MOI_V5_RC04_3.md) |
| V5 RC05.1–RC05.5 | Interconnexions projets, opérations commerciales, comptabilité, banque, finance, adaptateur PG et centre transversal historique. | [RC05.5](../../LISEZ_MOI_V5_RC05_5.md) |
| V5 RC06.1–RC06.5 | Cartographie des 115 formulaires, identités/transformations, 9 parcours spécifiques, réconciliation transactionnelle, sauvegarde et restauration ; cible normalisée 162 tables. | [RC06.1](../../LISEZ_MOI_V5_RC06_1.md), [RC06.5](../../LISEZ_MOI_V5_RC06_5.md) |
| V5 RC07.1–RC07.2 | Consolidation main, correctifs de dépendances, PG18, garde de schéma/transport/roles, recette budget et allocation, import Excel/HTTP de recette, package intégral, réception consolidée, kit Linux/Docker. | [Plan RC07](../v5_rc07_1/PLAN_STABILISATION_MAIN.md), [réception](https://github.com/tomas-werner/DIAVIFIN/actions/runs/49151713314) |

## 3. Architecture

```mermaid
flowchart TD
  U[Utilisateur habilité] --> HTTPS[HTTPS / proxy Nginx privé]
  HTTPS --> API[FastAPI Python / interface HTML CSS JS]
  API --> H[Registre historique 19 tables]
  H -. candidat distinct .-> HB[Historique budget groupe 20 tables]
  H -. migration contrôlée et rapprochement .-> N[Neon PostgreSQL normalisé 162 tables]
  API --> E[Moteurs métier Python / Node]
  E -. services et projections de recette .-> N
  API --> V[Coffre AES-GCM]
  V -. miroir optionnel .-> C[Cloudinary]
  S[Sage i7 / Excel / CSV] --> I[Centre imports / contrôles]
  I --> H
  N -. projections et exports contrôlés .-> BI[Power BI / Excel]
  H --> B[Sauvegarde chiffrée et restauration isolée]
  G[GitHub Actions] -. recette .-> API
```

Les liens pointillés représentent des candidats, projections ou intégrations à confirmer en exploitation. SQLite reste disponible pour la recette historique ; la base PostgreSQL de recette à 19 tables est distincte de la cible normalisée. L'API normalisée d'approbation budget est opt-in, non montée dans le serveur principal. Le profil de déploiement privé Neon sur Linux/Docker a été préparé, pas exécuté sur un hôte réel ; l'exposition publique est refusée par le profil de recette. [Kit](../../deployment/DEPLOIEMENT_V5.md).

## 4. Périmètre des fonctions

- Gouvernance : sociétés, groupes, utilisateurs, organisation, rôles, accès par société, MFA, audit, workflows, missions et tâches, configuration des formulaires.
- Comptabilité : plan, tiers, journaux, pièces, imports contrôlés, grand livre, balance, lettrage, contrepassations, rapprochement, clôtures, à-nouveaux, états, règles de mapping CGNC et preuves. Les services historiques et normalisés restent distincts.
- Gestion : achats, fournisseurs, factures, règlements, stocks, clients, recouvrement, trésorerie, financements, actifs, RH, marchés et contrats, projets et immobilier. Les données réelles et règles spécifiques de décomptes restent à recetter.
- Pilotage : budgets et forecasts, grain compte/projet/centre, coûts, engagements, cash-flow, simulations, coût à terminaison, marge, rapports groupe, KPI, fiscalité, risque et valorisation. Comparaisons exactes, montants absents distincts du zéro, approbation par trois acteurs, empreintes et export dans les recettes disponibles.
- Infrastructure : SQLite de recette, PostgreSQL 16/18, modèle normalisé et RLS, Cloudinary miroir de contenu chiffré, sauvegarde/restauration, GitHub CI, configuration Linux/Docker. Sage et Power BI prévus avec échanges contrôlés ; pas de synchronisation réelle certifiée.

[Catalogue SQL exhaustif](INVENTAIRE_SQL.md) · [Formulaires](../../frontend/catalog.json) · [Cartographie](../v5_rc06_1/CARTOGRAPHIE.json).

## 5. Reste à faire et critères de clôture

| Porte | État au 13/12 | Preuve attendue |
|---|---|---|
| T1 | Réussie sur le SHA applicatif de référence | 6 workflows et rapport exacts, réexécuter si code change |
| T2 | Avancée — inventaire complet | 1 306 chemins Alpha conservés ; 1 200 identiques, 106 modifiés à justifier individuellement, 0 absent ; 411 ajouts dans le package source. Registre original vérifié. Voir [rapprochement Alpha](RAPPROCHEMENT_ALPHA.md). |
| T3 | Recette isolée | Activation contrôlée du candidat 20 tables et conservation de l'historique, API et restaurations |
| T4 | Ouverte | Source unique, migration des 115 formulaires/historiques/identités et rapprochement complet ; ne pas remplacer le registre par une projection partielle |
| T5 | Partielle | Base Neon de recette, schéma et rôle technique contrôlés ; comptes/dossiers, exécution réelle du backend, RLS et restauration sur cible métier à valider |
| T6 | Ouverte | Miroir Cloudinary chiffré, récupération, rapprochement de coffre, restauration combinée, RPO/RTO |
| T7 | Ouverte | Plan général et tiers texte dix chiffres, rapprochement avec balance Sage indépendante, pièces et axes, aller-retour Sage, actualisation Power BI et confidentialité |
| T8 | Ouverte | Budget réel approuvé, trois acteurs, recette B01–B18, PV métier et écarts résolus |
| T9 | Ouverte | Recette générale CGNC/fiscale/opérations, sécurité indépendante et charge sur la cible |
| T10 | Préparée mais ouverte | Choix serveur par l'utilisateur, profil explicite de production, réseau, TLS, clés, exploitation, sauvegarde et retour arrière |
| T11 | NO-GO | PV signé, autorisation formelle, cutover contrôlé, rapprochements post-ouverture |

Priorité : 1) réunir les preuves comptables et le budget réels, 2) unifier les sources et valider la migration, 3) sécuriser les intégrations et restaurations, 4) effectuer la recette budgétaire B01–B18 puis réception générale, 5) préparer la production et attendre le choix du serveur et le GO. Les [47 critères](../V5.0_CHECKLIST.md) restent applicables. L'audit technique réussi n'est pas un PV de validation métier. Aucun secret, fichier comptable privé, identifiant nominatif ni rapport financier réel n'est publié.
