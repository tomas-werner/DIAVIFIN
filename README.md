# DIAVIFIN V5.1 — Application locale de recette

Les [contrôles mensuels](docs/architecture/CONTROLES_MENSUELS_V51.md) couvrent le calendrier du budget, le justificatif historique Excel, la comparaison d’une balance CSV indépendante, l’export des anomalies de pièces Sage et la vérification des privilèges PostgreSQL en recette isolée.

Le registre pilote conserve les décisions budgétaires. Les données de démonstration sont fictives. Les [conditions de mise en service](docs/V5.0_PRODUCTION_HANDOFF.md) et la [recette métier du budget](docs/RECETTE_BUDGET_MPI_V5.md) restent à valider sur la cible autorisée. Les références internes historiques de build sont conservées.

# DIAVIFIN V5.0 RC07.2 — Stabilisation de main

**Candidat de recette, NO-GO production.** La branche principale contient l'ensemble du code et les correctifs RC07.2. L'identifiant de build historique reste `4.0-rc22` jusqu'a une recette complete. Les versions et documents anterieurs sont conserves ci-dessous.

- Demarrage local de recette : `INSTALL_WINDOWS.bat` puis `CONFIGURE_WINDOWS.bat`, `INIT_ADMIN_WINDOWS.bat` (premiere initialisation seulement) et `START_WINDOWS.bat`. Sous Linux, utiliser les scripts correspondants et les instructions de configuration. L'interface est servie par le backend sur la boucle locale selon sa configuration. Ne jamais exposer le pilote au reseau.
- Fichiers de configuration : les exemples `.env.example` et `.env.neon.example` sont publics ; les identifiants reels, cles et donnees restent hors Git. Ne pas utiliser une base reelle pour les recettes.
- V5.1 : l ancien amorcage Node/Neon (hello.ts, neon.ts, .neon et les deux fichiers npm) est retire. Les moteurs JavaScript natifs utilisent Node sans dependance npm. Les exemples d environnement et la configuration Python sont conserves. Voir [structure V5.1](docs/architecture/STRUCTURE_V51.md).
- Le package public de recette se construit avec `python -m tools.prepare_public_recipe`, puis `python tools/package_release.py --public-recipe --output diavifin-public.zip`. Le package complet strict exige le registre historique prive original.
- [Plan de stabilisation](docs/v5_rc07_1/PLAN_STABILISATION_MAIN.md) · [Recette publique](docs/v5_rc07_1/RECETTE_PUBLIQUE.md) · [Checklist finale V5.0](docs/V5.0_CHECKLIST.md) · [Dossier de mise en service V5](docs/V5.0_PRODUCTION_HANDOFF.md).

- V5.1 hybride : [client Windows et installateur](docs/architecture/ADR-002-WINDOWS-SERVER.md) complementaires du mode serveur, recette CI Windows sans deploiement ni signature. Le meme backend HTTPS et ses autorisations restent obligatoires.

- [Premier essai Web privé V5.1](deployment/ESSAI_WEB_PRIVE_V51.md) : Docker HTTPS, données fictives générées et accès par tunnel SSH ; pas d'hébergement statique ou de port public.

**Aucun passage en production automatique.** Les tests locaux, les recettes PostgreSQL physiques, les controles de securite des dependances et la validation metier restent distincts.

---

# DIAVIFIN V5.0 RC01 — Consolidation du patrimoine et dossier annuel de revue

**Candidat de recette — NO-GO production.** Le build applicatif historique reste 4.0-rc22. Le patrimoine est integre dans [docs/patrimoine](docs/patrimoine/README.md), avec le registre Excel, le manifeste Alpha, une matrice des 115 formulaires et les controles RC01. Le dossier annuel versionne de recette reunit les moteurs analytiques existants sans autoriser la publication. Voir [LISEZ_MOI_V5_RC01.md](LISEZ_MOI_V5_RC01.md).

# DIAVIFIN V4.0 RC22 - Catalogue SQL et identites

**NO-GO production.** Catalogue SQL : correctif de metadonnees optionnel (8 definitions desactivees, 52 champs en lecture seule, 8 liens familles); precontrole de correspondances explicites en lecture seule. Voir [LISEZ_MOI_RC22_CATALOGUE_IDENTITES.md](LISEZ_MOI_RC22_CATALOGUE_IDENTITES.md). Aucune migration automatique, aucune activation de persistance ni bascule.

# DIAVIFIN V4.0 RC22 - Vues portables et preparation du stockage SQL

**NO-GO production.** Import/export de dispositions personnelles JSON validees sur le catalogue standard. Recette SQL normalisee de preferences avec rollback, a executer sur base synthetique. Aucun changement de DDL; la persistance serveur et le remappage des identites restent a valider. Voir [LISEZ_MOI_RC22_PREFERENCES.md](LISEZ_MOI_RC22_PREFERENCES.md).

# DIAVIFIN V4.0 RC22 - Saisie distante typee

**Candidat de recette, NO-GO production.** Six referentiels en brouillons, selection de references paginee, dates et budgets projet controles. Aucun changement de DDL ni de secrets. Voir [LISEZ_MOI_RC22_SAISIE_TYPEE.md](LISEZ_MOI_RC22_SAISIE_TYPEE.md). Les livraisons precedentes restent cumulatives.

# DIAVIFIN V4.0 RC22 - Saisie distante

Catalogue et pages distantes, saisie atomique de brouillons sur quatre referentiels, revision et droits, sans migration SQL. Voir [LISEZ_MOI_RC22_SAISIE_DISTANTE.md](LISEZ_MOI_RC22_SAISIE_DISTANTE.md). NO-GO production.

# DIAVIFIN V4.0 RC22 - Rapprochement structurel

Comparaison documentaire en lecture seule de deux formulaires du meme dossier, cles exactes composees, doublons, manquants, mesures decimales et export JSON de page. Voir [LISEZ_MOI_RC22_RAPPROCHEMENT.md](LISEZ_MOI_RC22_RAPPROCHEMENT.md). NO-GO production.

# DIAVIFIN V4.0 RC22 — Ergonomie et exports du registre

Voir [LISEZ_MOI_RC22_ERGONOMIE.md](LISEZ_MOI_RC22_ERGONOMIE.md). Largeurs, fixation, alertes de qualité, exports CSV/JSON après revérification. Aucune migration SQL. NO-GO production.

# DIAVIFIN V4.0 RC22 — Analyse des tableaux et relations

Voir [LISEZ_MOI_RC22_ANALYSE_TABLEAUX.md](LISEZ_MOI_RC22_ANALYSE_TABLEAUX.md). Filtres combinés, pivot documentaire exact, navigation maître-détail et vues personnelles locales. Aucune migration SQL nouvelle. NO-GO production.

# DIAVIFIN V4.0 RC22 — Consolidation structurelle des tableaux

**NO-GO production.** Registre SQL paginé avec filtres typés, ordre des colonnes, dictionnaire paginé. Aucun DDL ni changement `.env`. Voir [LISEZ_MOI_RC22_STRUCTURE.md](LISEZ_MOI_RC22_STRUCTURE.md). Le pilote reste la source opérationnelle.

# DIAVIFIN V4.0 RC22 — Candidat de préproduction

Voir [LISEZ_MOI_V4_RC22.md](LISEZ_MOI_V4_RC22.md). Périmètre gelé ; assistance OCR, transcription bancaire contrôlée et consolidation de la projection de trésorerie (six formulaires), juridique, stratégie et risques (seize formulaires), fiscalité, FP&A, valorisation et notes (dix-huit formulaires). La réception finale reste obligatoire. Production interdite tant que les conditions de réception demeurent ouvertes.

# DIAVIFIN V4.0 RC20 — Réception finale

Voir [LISEZ_MOI_V4_RC20.md](LISEZ_MOI_V4_RC20.md). Périmètre gelé. Chaîne de réception commune sur un paquet unique : 53 profils PostgreSQL, suites locales et navigateur, audit et rapport consolidé. NO-GO production tant que les conditions de réception ne sont pas remplies. Les sections suivantes sont historiques.

# DIAVIFIN V4.0 RC19 — Sécurité et administration

Voir [LISEZ_MOI_V4_RC19.md](LISEZ_MOI_V4_RC19.md). Révocation globale des sessions, journal administratif, mutations sensibles revérifiées sous verrou et créations atomiques. NO-GO production.

# DIAVIFIN V4.0 RC18 - Imports PDF multipages et lettrage partiel

Voir [LISEZ_MOI_V4_RC18.md](LISEZ_MOI_V4_RC18.md). Plages de pages explicites, suggestions de mapping bancaire et affectations partielles/groupees sur facture unique. NO-GO production.

# DIAVIFIN V4.0 RC17 - Integrations externes

Voir [LISEZ_MOI_V4_RC17.md](LISEZ_MOI_V4_RC17.md). Diagnostics cloud explicites, canari Cloudinary synthetique et verification des exports BI. NO-GO production.

# DIAVIFIN V4.0 RC16 - Suivi des alimentations

Voir [LISEZ_MOI_V4_RC16.md](LISEZ_MOI_V4_RC16.md). Inventaire des 115 formulaires, provenance des imports et preuves de création, navigation directe. NO-GO production.

# DIAVIFIN V4.0 RC15 - Conservation globale avant migration

Voir [LISEZ_MOI_V4_RC15.md](LISEZ_MOI_V4_RC15.md). Sauvegarde chiffrée, restauration et inventaire de tous les dossiers ; le registre pilote reste l'unique source opérationnelle. Aucune bascule ni autorisation de production.

# DIAVIFIN V4.0 RC14 — Réception technique générale

Voir [LISEZ_MOI_V4_RC14.md](LISEZ_MOI_V4_RC14.md). Recettes locales, navigateur et PostgreSQL séparées ; aucune autorisation de production. Les rapports d'exécution sont conservés hors du ZIP pour pouvoir les rattacher à son manifeste exact.

# DIAVIFIN V4.0 RC13 — Hébergement privé de recette

Voir [LISEZ_MOI_V4_RC13.md](LISEZ_MOI_V4_RC13.md) pour le lanceur HTTPS privé, le tunnel SSH, les services systemd et les diagnostics cloud séparés. Profil synthétique SQLite seulement pour l’hébergement privé, aucune mise en production.

# DIAVIFIN V4.0 RC12 — Échanges Sage contrôlés

Voir [LISEZ_MOI_V4_RC12.md](LISEZ_MOI_V4_RC12.md) pour le retour CSV neutre, les conflits d’identité et les compteurs d’export. Aucun connecteur Sage natif ni autorisation de production.

# DIAVIFIN V4.0 RC11 — Préparation de migration relationnelle

Voir [LISEZ_MOI_V4_RC11.md](LISEZ_MOI_V4_RC11.md) pour le contrôle indépendant des données mappées, la projection des actifs et des mouvements et les exclusions. La source opérationnelle reste le pilote. Aucun changement de `.env`, aucune autorisation de production.

# DIAVIFIN V4.0 RC10 — Performance et concurrence

Voir [LISEZ_MOI_V4_RC10.md](LISEZ_MOI_V4_RC10.md) pour les limites du pool SQL, les mesures locales et le circuit de recette. Les profils RC9 restent compatibles et aucune autorisation de production n'est accordee.

# DIAVIFIN V4.0 RC9 — Configuration unifiee

Voir [LISEZ_MOI_V4_RC9.md](LISEZ_MOI_V4_RC9.md) pour les profils `.env`, le contrat public frontend et le diagnostic hors connexion. Ne pas ecraser un `.env` existant ni les cles. Recette uniquement.

# DIAVIFIN V4.0 RC8 — données BI opérationnelles

**Build `4.0-rc8` — NO-GO production.** Extraction cohérente de 13 tables par dossier et exercice, contrôles des clés et révisions, export CSV/ZIP, requête Power Query. Voir [LISEZ_MOI_V4_RC8.md](LISEZ_MOI_V4_RC8.md). Aucun changement DDL ni paramètre `.env`. Power BI Desktop et PostgreSQL réel restent à recetter.

# DIAVIFIN V4.0 RC7 — Imports XLSX et PDF structurés

**Build `4.0-rc7` — NO-GO production.** Conversion XLSX pour les six lots du centre d'importation et PDF bancaire structuré sur une page/un tableau. Mapping explicite, contrôle du fichier à la confirmation et archivage chiffré optionnel lié au reçu. Voir [LISEZ_MOI_V4_RC7.md](LISEZ_MOI_V4_RC7.md). 14 contrôles locaux ciblés réussis. Aucune migration ni variable `.env` nouvelle. Les sections suivantes sont historiques.

# DIAVIFIN V4.0 RC6 — Registre documentaire TVA

**Build `4.0-rc6` — NO-GO production.** Les factures enregistrées alimentent directement un registre TVA par date de pièce, séparant les brouillons des pièces approuvées. Le rapprochement comptable, les règles documentées et la simulation d'exigibilité existants restent des contrôles distincts. Aucun montant fiscal légal ni dépôt automatique. Voir [LISEZ_MOI_V4_RC6.md](LISEZ_MOI_V4_RC6.md). Aucune migration ou variable d'environnement nouvelle. Historique des versions ci-dessous.

# DIAVIFIN V4.0 RC5 — Immobilisations et mouvements

**Build `4.0-rc5` — NO-GO production.** Le centre d’import intègre les fiches permanentes d’immobilisations amortissables et les mouvements documentaires en brouillon. Les échéanciers et propositions de dotation restent contrôlés par le registre existant. Voir [LISEZ_MOI_V4_RC5.md](LISEZ_MOI_V4_RC5.md). Aucune migration ni variable `.env` supplémentaire. Les sections suivantes sont historiques.

# DIAVIFIN V4.0 RC3 — Import commercial

**Build `4.0-rc3` — NO-GO production.** Import CSV des factures ordinaires, lignes, échéances uniques et règlements en attente. Contrôles des relations, montants, références et périodes. Voir [LISEZ_MOI_V4_RC3.md](LISEZ_MOI_V4_RC3.md). Onze scripts ciblés réussis ; aucune migration ni variable `.env` supplémentaire. Les sections suivantes sont historiques.

# DIAVIFIN V4.0 RC2 — Centre des importations multisource

**Build `4.0-rc2` — NO-GO production.** Import CSV des tiers et des relevés/mouvements bancaires, aperçu contrôlé, transaction unique, reçus immuables et liens vers les formulaires réellement alimentés. Import Sage RC1 conservé. Voir [LISEZ_MOI_V4_RC2.md](LISEZ_MOI_V4_RC2.md). 14 scripts ciblés réussis ; aucune migration ni variable `.env` supplémentaire. Les sections suivantes sont historiques.

# DIAVIFIN V4.0 RC1 — Import Sage et distribution automatique

**Build `4.0-rc1` — NO-GO production.** Le nouveau flux distribue les lignes Sage vers la balance et les écritures brouillons, et produit les états analytiques si le mapping est approuvé. Voir [LISEZ_MOI_V4.md](LISEZ_MOI_V4.md). Les versions précédentes ci-dessous sont historiques.

# Cloud10 - circuits de validation par dossier et operation

**Build : 3.0-rc32.5a-cloud10 - NO-GO production.** Voir [LISEZ_MOI_CLOUD10.md](LISEZ_MOI_CLOUD10.md). Protection des lignes et echeances de facture sous circuit actif, controle des contributeurs, diagnostic des habilitations, 50 profils PostgreSQL prevus. Aucun nouveau parametre `.env` ni migration. Les sections suivantes sont historiques.

# Cloud8 - recette globale et consolidation PostgreSQL

**Build : 3.0-rc32.5a-cloud9 - NO-GO production.** Voir [LISEZ_MOI_CLOUD9.md](LISEZ_MOI_CLOUD9.md). Rapprochement du journal projete ligne par ligne, pagination fixee a une revision, refus de divergence et lecture SQL en recette uniquement. Aucune nouvelle migration ni variable `.env`. Les sections suivantes sont historiques.

**Build : 3.0-rc32.5a-cloud8 - NO-GO production.** Voir [LISEZ_MOI_CLOUD8.md](LISEZ_MOI_CLOUD8.md). Corrections de version et de reception, recette locale actualisee, isolation des secrets et 49 profils PostgreSQL repartis en sept lots CI. Les tests reels restent a executer. Aucun nouveau parametre `.env`. Les sections suivantes sont historiques.

# Cloud7 - audit architecture, relations SQL et nettoyage cible

**Build : 3.0-rc32.5a-cloud7 · NO-GO production.** Voir [LISEZ_MOI_CLOUD7.md](LISEZ_MOI_CLOUD7.md) pour le bilan, les 36 index de recette, les controles de schema et les ecarts restants. Aucun changement obligatoire dans `.env`. Les sections suivantes sont historiques.

# Cloud6 — préparation de l'hébergement privé (recette)

**Build : 3.0-rc32.5a-cloud6 · NO-GO production.** Le guide [LISEZ_MOI_CLOUD6.md](LISEZ_MOI_CLOUD6.md) décrit le nouveau conteneur HTTPS de recette SQLite (port hôte limité à localhost, MFA et droits explicites), le diagnostic Neon en lecture seule, et la recette GitHub Actions. Aucune autorisation distante PostgreSQL n'est accordée. Les paramètres existants restent valables.

# Correctif infrastructure RC32.5A-cloud5 (recette locale)

Supervision des lots Sage neutres, diagnostics de retour sans ecriture, mapping historique et rapprochement exact de balances cumulatives MAD. Interface integree au centre Sage. Voir [LISEZ_MOI_CLOUD5.md](LISEZ_MOI_CLOUD5.md). Aucun connecteur natif, aucun envoi ni comptabilisation automatique. NO-GO production.

# Correctif infrastructure RC32.5A-cloud4 (recette locale)

Circuit transactionnel normalise sur les tables comptables existantes, identites SQL individuelles, double validation, idempotence et cloture de periode. Voir [LISEZ_MOI_CLOUD4.md](LISEZ_MOI_CLOUD4.md). Recette PostgreSQL dediee ajoutee; pas de bascule, NO-GO production.

# Correctif infrastructure RC32.5A-cloud3 (recette locale)

Projection comptable depuis une sauvegarde chiffree cloud2, controle exact des lots et attestations Sage, inventaire des donnees non projetees, option de projection sur cible normalisee synthetique distincte. Voir [LISEZ_MOI_CLOUD3.md](LISEZ_MOI_CLOUD3.md). Neuf scripts locaux reussis; nouveau profil PostgreSQL reel non execute. **NO-GO production.**

# Correctif infrastructure RC32.5A-cloud2 (recette locale)

Chargement explicite de `.env`, connexion Neon PostgreSQL de recette, copie Cloudinary chiffree facultative, diagnostic distant, sauvegarde logique chiffree des 19 tables et restauration sur une base distincte. Voir [LISEZ_MOI_CLOUD.md](LISEZ_MOI_CLOUD.md) et [LISEZ_MOI_CLOUD2.md](LISEZ_MOI_CLOUD2.md). Tests locaux cibles passes ; recette PostgreSQL reelle via CI ajoutee mais non executee dans cet environnement. Aucun passage en production autorise.

# Version actuelle : DIAVIFIN V3.0 RC32.5A

Matrice unifiée des habilitations : lecture filtrée par exercice, écriture explicite, sauvegarde atomique et refus des configurations obsolètes. Voir [LISEZ_MOI_RC325A.md](LISEZ_MOI_RC325A.md). 19 scripts ciblés et audit complet réussis ; 0/47 profils PostgreSQL réels. **NO-GO production.** Les sections suivantes sont historiques.

# Version actuelle : DIAVIFIN V3.0 RC32.4F

Cockpit de direction multisociété, KPI RC15, budget approuvé/journal contrôlé, échéances fiscales documentaires et export BI de cinq tables. Voir [LISEZ_MOI_RC324F.md](LISEZ_MOI_RC324F.md). 18/18 contrôles ciblés (17 scripts, audit public inclus, et audit complet séparé), 0/46 profils PostgreSQL réels. **NO-GO production.** Les sections suivantes sont historiques.

# Version actuelle : DIAVIFIN V3.0 RC32.4E

Contrôle documentaire du périmètre de groupe, arbre de participations, intérêts directs et indirects, méthodes et dates déclarées, contrôle du papier à 100 %, exports avec empreinte. Voir [LISEZ_MOI_RC324E.md](LISEZ_MOI_RC324E.md). 17/17 contrôles ciblés (16 scripts, audit public inclus, et audit complet séparé), 0/45 profils PostgreSQL réels. **NO-GO production.** Les sections suivantes sont historiques.

# Version actuelle : DIAVIFIN V3.0 RC32.4D

Contrôle DCF serveur sur modèles enregistrés, WACC ou taux explicite, flux ACT/365, valeur terminale, pont VE/fonds propres et sensibilité. Voir [LISEZ_MOI_RC324D.md](LISEZ_MOI_RC324D.md). 20/20 contrôles locaux ciblés (19 scripts, audit public inclus, et audit complet séparé), 0/44 profils PostgreSQL réels. **NO-GO production.** Les sections suivantes sont historiques.

# Version actuelle : DIAVIFIN V3.0 RC32.4C

Scoring financier interne sur 14 indicateurs RC15, seuils et poids documentés, couverture complète obligatoire, score indicatif et exports vérifiés. Voir [LISEZ_MOI_RC324C.md](LISEZ_MOI_RC324C.md). 20/20 contrôles locaux ciblés (19 scripts, audit public inclus, et audit complet séparé), 0/43 profils PostgreSQL réels. **NO-GO production.** Les sections suivantes sont historiques.

# Version actuelle : DIAVIFIN V3.0 RC32.4B

Diagnostic financier pluriannuel sur 2 à 5 exercices, 73 séries, comparabilité, tendances et ponts RN/TN, exports avec empreinte. Voir [LISEZ_MOI_RC324B.md](LISEZ_MOI_RC324B.md). 18/18 contrôles locaux ciblés (17 scripts, dont audit public, et audit statique complet séparé), 0/42 profils PostgreSQL réels. **NO-GO production.** Les sections suivantes sont historiques.

# Version actuelle : DIAVIFIN V3.0 RC32.4A

Fiabilité des indicateurs financiers : rapprochement des 31 rubriques RC15, 73 lignes tracées, numérateurs et dénominateurs, variations avant arrondi, couverture et export enrichi. Voir [LISEZ_MOI_RC324A.md](LISEZ_MOI_RC324A.md). 16/16 contrôles locaux ciblés (15 scripts, audit statique inclus), 0/41 profils PostgreSQL réels. **NO-GO production.** Les sections suivantes sont historiques.

# Version actuelle : DIAVIFIN V3.0 RC32.3F

Supervision fiscale documentaire : calendrier et papiers TVA, IS, RAS recalculés, couverture et anomalies, priorités et exports. Voir [LISEZ_MOI_RC323F.md](LISEZ_MOI_RC323F.md). 17/17 contrôles ciblés (audit inclus), 0/40 profils PostgreSQL exécutés. **NO-GO production.** Les sections suivantes sont historiques.

# Version actuelle : DIAVIFIN V3.0 RC32.3E

Calendrier fiscal documentaire sur obligations, déclarations et paiements enregistrés, échéances et anomalies, filtres et exports. Voir [LISEZ_MOI_RC323E.md](LISEZ_MOI_RC323E.md). 17/17 contrôles ciblés (audit inclus), 0/36 profils PostgreSQL réels. **NO-GO production.** Les sections suivantes sont historiques.

# Version actuelle : DIAVIFIN V3.0 RC32.3D

Retenues à la source documentaires sur factures fournisseurs et virements approuvés, comparaison des montants déclarés, règles versionnées et exports. Voir [LISEZ_MOI_RC323D.md](LISEZ_MOI_RC323D.md). 15/15 contrôles ciblés (audit inclus), 0/35 profils PostgreSQL réels. **NO-GO production.** Les sections suivantes sont historiques.

# Version actuelle : DIAVIFIN V3.0 RC32.3C

Passage fiscal IS documentaire depuis le CPC RC15 et les règles versionnées, réintégrations, déductions, déficits imputés, scénario à taux unique et rapprochements. Voir [LISEZ_MOI_RC323C.md](LISEZ_MOI_RC323C.md). 15/15 contrôles ciblés (audit inclus), 0/34 profils PostgreSQL réels. **NO-GO production.** Les sections suivantes sont historiques.

# Version actuelle : DIAVIFIN V3.0 RC32.3B

Rapprochement documentaire des brouillons TVA, contrôles des crédits et régularisations, exports vérifiés. Voir [LISEZ_MOI_RC323B.md](LISEZ_MOI_RC323B.md). 14/14 contrôles locaux ciblés (audit inclus), 0/33 profils PostgreSQL réels. **NO-GO production.** Les sections suivantes sont historiques.

# Version actuelle : DIAVIFIN V3.0 RC32.3A

Référentiel fiscal documentaire versionné, recherche datée sans repli automatique et contrôle des accès. Voir [LISEZ_MOI_RC323A.md](LISEZ_MOI_RC323A.md). 14/14 contrôles locaux ciblés, 0/32 profils PostgreSQL réels. **NO-GO production.** Les sections suivantes sont historiques.

# Version actuelle : DIAVIFIN V3.0 RC32.2F

Couverture des referentiels, continuite multisectorielle et reprise documentaire des mappings. Voir [LISEZ_MOI_RC322F.md](LISEZ_MOI_RC322F.md). 14/14 controles locaux cibles, 0/31 profils PostgreSQL reels. **NO-GO production.** Les sections suivantes sont historiques.

# Version actuelle : DIAVIFIN V3.0 RC32.2E

Rapprochement des regularisations RC27.5 et protection du verrou annuel. Voir [LISEZ_MOI_RC322E.md](LISEZ_MOI_RC322E.md). 11/11 controles locaux cibles, 0/30 profils PostgreSQL reels. **NO-GO production.** Les sections suivantes sont historiques.

# Version actuelle : DIAVIFIN V3.0 RC32.2D

Première cession partielle documentée, VNC sortie et restante, brouillon contrôlé et historique au registre. Voir [LISEZ_MOI_RC322D.md](LISEZ_MOI_RC322D.md). 12/12 contrôles locaux ciblés réussis, 0/28 profils PostgreSQL réels. **NO-GO production.** Les sections suivantes sont historiques.

# Version actuelle : DIAVIFIN V3.0 RC32.2C

ETIC partiel et rapprochement des annexes sur reçu RC15 vérifié. Voir [LISEZ_MOI_RC322C.md](LISEZ_MOI_RC322C.md). 11/11 contrôles ciblés réussis, 0/27 profils PostgreSQL réels. **NO-GO production.** Les sections suivantes sont historiques.

# Version actuelle : DIAVIFIN V3.0 RC32.2B

Tableau de financement analytique, variations des masses du bilan et rapprochement des flux stables documentés. Voir [LISEZ_MOI_RC322B.md](LISEZ_MOI_RC322B.md). 11/11 contrôles ciblés réussis, 0/26 profils PostgreSQL réels. **NO-GO production.** Les sections suivantes sont historiques.

# Version actuelle : DIAVIFIN V3.0 RC32.2A

Contrôle de continuité des exercices, rapprochement de la balance annuelle scellée avec les à-nouveaux approuvés. Voir [LISEZ_MOI_RC322A.md](LISEZ_MOI_RC322A.md). 19/19 scripts ciblés réussis, 0/25 profils PostgreSQL réels. **NO-GO production.** Les sections suivantes sont historiques.

# Version actuelle : DIAVIFIN V3.0 RC32.1H

Pré-bascule et exercice de repli isolé, inventaire des exclusions, preuves liées à la révision. Voir [LISEZ_MOI_RC321H.md](LISEZ_MOI_RC321H.md) et [runbook de pré-bascule](docs/RC321H_CUTOVER_RUNBOOK.md). 20/20 scripts ciblés réussis, 0/24 profils PostgreSQL réels. **NO-GO production.** Les sections suivantes sont historiques.

# Version actuelle : DIAVIFIN V3.0 RC32.1G

Lecteur commun de recette après publication : journal analytique, budget/réalisé et réconciliation SQL en lecture seule hors HTTP. Voir [LISEZ_MOI_RC321G.md](LISEZ_MOI_RC321G.md). 17/17 scripts ciblés réussis, 0/24 profils PostgreSQL réels. **NO-GO production.** Les sections suivantes sont historiques.

# Version actuelle : DIAVIFIN V3.0 RC32.1F

Projection budgétaire relationnelle de recette, rapprochement indépendant et rollback. Voir [LISEZ_MOI_RC321F.md](LISEZ_MOI_RC321F.md). 15/15 scripts ciblés réussis, 0/24 profils PostgreSQL réels. **NO-GO production.** Les sections suivantes sont historiques.

# DIAVIFIN V3.0 RC32.1E

Budget analytique / réalisé, protection SQL du grain budgétaire et export BI. Voir [LISEZ_MOI_RC321E.md](LISEZ_MOI_RC321E.md). 17/17 scripts ciblés réussis, 0/23 profils PostgreSQL réels. **NO-GO production.** Les versions suivantes sont historiques.

# DIAVIFIN V3.0 RC32.1D

Journal comptable analytique et projection SQL de recette. Voir [LISEZ_MOI_RC321D.md](LISEZ_MOI_RC321D.md).

# DIAVIFIN V3.0 RC32.1C

Lot integration relationnelle analytique. Voir [LISEZ_MOI_RC321C.md](LISEZ_MOI_RC321C.md). Registre pilote maitre; NO-GO production.

# DIAVIFIN V3.0 — Candidat de réception RC32.1B

Commencer par [le guide RC32.1B](LISEZ_MOI_RC321B.md). Lot 2 : contrôles transactionnels du pilote, pagination par révision, restauration, 22 scripts ciblés réussis. 0/23 profils PostgreSQL réels. **NO-GO production.** Les sections suivantes sont historiques.

# DIAVIFIN V3.0 — Candidat de réception RC32.1

Commencer par [le guide](LISEZ_MOI_RC321.md) et [la note technique](docs/V30_RC321_RELEASE.md). Fiabilisation de la projection SQL (lot 1), relecture exacte, blocage explicite de la bascule. 19 scripts ciblés réussis, 0/22 profils PostgreSQL réels. **NO-GO production.** Les sections ci-dessous sont historiques.

---

# DIAVIFIN V3.0 — Candidat de réception RC32.0

Commencer par [le guide unique](LISEZ_MOI_RC320.md), [le dossier de réception](docs/RC320_FINALISATION.md) et [la note technique](docs/V30_RC320_RELEASE.md). CAF, DSCR et ROIC documentés en lecture analytique ; correction de la recette sans MPI. **NO-GO production.**

---

# DIAVIFIN V3.0 — Candidat de reception RC31.9

Commencer par [le guide unique](LISEZ_MOI_RC319.md), [le dossier de reception](docs/RC319_FINALISATION.md) et [la note technique](docs/V30_RC319_RELEASE.md). Simulation fiscale partielle et lanceur de recette isolee. 91 scripts acheves et reussis, 1 interrompu, 38 non rejoues ; 0/21 profils PostgreSQL. **NO-GO production.** Les sections ci-dessous sont historiques.

# RC31.8 — Affectation du résultat et sorties d’actifs

Consulter [le guide](LISEZ_MOI_RC318.md), [le dossier de finalisation](docs/RC318_FINALISATION.md) et [la note technique](docs/V30_RC318_RELEASE.md). NO-GO production.

# RC31.7 — Rapprochement TVA documentaire

Commencer par [LISEZ_MOI_RC317.md](LISEZ_MOI_RC317.md), [note de version](docs/V30_RC317_RELEASE.md) et [dossier de finalisation](docs/RC317_FINALISATION.md). Rapprochement factures/avoirs avec journal contrôlé, choix des comptes et règles datées, exports réévalués. Pas de TVA exigible, déductibilité ou déclaration. Recette ciblée 26/26, PostgreSQL 0/18. CGNC général, MPI uniquement essai privé. **NO-GO production.** Les sections suivantes sont historiques.

# RC31.6 — Livraison consolidée de recette

Commencer par [LISEZ_MOI_RC316.md](LISEZ_MOI_RC316.md), [note de version](docs/V30_RC316_RELEASE.md) et [dossier de finalisation](docs/RC316_FINALISATION.md). Vérification post-transfert des 19 tables, recette locale 84/84, recette PostgreSQL réelle 0/17. CGNC général par défaut, MPI uniquement fixture privée. **NO-GO production.** Les sections suivantes sont historiques.

# RC31.5 — Import externe contrôlé

Voir [LISEZ_MOI_RC315.md](LISEZ_MOI_RC315.md), [note de version](docs/V30_RC315_RELEASE.md) et [benchmark GitHub](docs/RC315_BENCHMARK_GITHUB.md). Candidat de recette, production non autorisée.

# RC31.4 — Délégations temporaires et contrôle des habilitations

Voir [LISEZ_MOI_RC314.md](LISEZ_MOI_RC314.md), [note technique](docs/V30_RC314_RELEASE.md) et [dossier de finalisation](docs/RC314_FINALISATION.md). Délégations testées localement dans les trois circuits du pilote. CGNC général par défaut, MPI uniquement dossier de test. **NO-GO production.** Les sections suivantes sont historiques.

# RC31.3 — Candidat de finalisation, socle CGNC général

Voir [LISEZ_MOI_RC313.md](LISEZ_MOI_RC313.md), [note technique](docs/V30_RC313_RELEASE.md) et [dossier de finalisation](docs/RC313_FINALISATION.md). MPI est un exemple privé, les référentiels sectoriels sont optionnels. Import de plan documenté et verrou annuel testés localement. **NO-GO production.** Les sections suivantes sont historiques.

# RC31.2 — Cohérence SQL, frontend et backend

Voir [LISEZ_MOI_RC312.md](LISEZ_MOI_RC312.md) et [note d’architecture](docs/V30_RC312_RELEASE.md). Publication commune préparée, diagnostic en lecture seule et audit inter-couches. Candidat de recette, NO-GO production.

# RC31.1 — Normalisation SQL et diagnostic de migration

**NO-GO production.** Voir [LISEZ_MOI_RC311.md](LISEZ_MOI_RC311.md) et [guide technique](docs/V30_RC311_RELEASE.md). Migration 022 proposée et projection de recette : 25 tables candidates, aucun transfert réel ni bascule. Les sections suivantes sont historiques.

# RC30.4 — Recette générale et réception V3.0

**NO-GO production.** Voir [LISEZ_MOI_RC304.md](LISEZ_MOI_RC304.md) et [Dossier de réception](docs/RC304_RECEPTION.md). Audit statique SQL/API et registre des écarts ; recette locale élargie, dont parcours historiques et tests MPI privés. Aucun changement de DDL ni de données Sage, aucune mise en production. Les références ci-dessous sont historiques.

# RC30.3 — Performance & Disaster Recovery

Voir [LISEZ_MOI_RC303.md](LISEZ_MOI_RC303.md). Nouveau lanceur Linux de recette des sauvegardes SQLite chiffrées, publication après restauration, micro-recette de concurrence et audit PostgreSQL en lecture seule. Pas de service activé, pas de recette PostgreSQL réelle, NO-GO production.

# RC30.2 — Circuits de validation

Voir [LISEZ_MOI_RC302.md](LISEZ_MOI_RC302.md). Candidat de recette, aucune autorisation de production. Nouveau pilote à 19 tables, DDL de recette `database/pilot_schema_RC302.sql`. Le modèle normalisé reste séparé.

# Historique DIAVIFIN V3.0 RC30.1

Version précédente : RC30.1. Lanceur PostgreSQL 16 isolé (`tools/recipe_postgres_rc301.py`), 10 profils, audit de catalogue et workflow CI. Consulter `LISEZ_MOI_RC301.md` et `docs/V30_RC301_RELEASE.md`. PostgreSQL réel non exécuté dans cet environnement ; aucun déploiement ni bascule, NO-GO production.

# Actualisation DIAVIFIN V3.0 RC29.4

Dernière version candidate : RC29.4. Consulter `LISEZ_MOI_RC294.md` et `docs/V30_RC294_RELEASE.md`. Reporting de direction multisociété sur reçus RC15, six tables CSV/Excel et traçabilité. Power BI Desktop et PostgreSQL à recetter, NO-GO production.

# Actualisation DIAVIFIN V3.0 RC29.3

Dernière version candidate : RC29.3. Consulter `LISEZ_MOI_RC293.md` et `docs/V30_RC293_RELEASE.md`. Revue multisociété sur reçus RC15 vérifiés, éliminations symétriques documentées, quatre CSV ; pas de consolidation réglementaire, NO-GO production.

# Actualisation DIAVIFIN V3.0 RC29.2

Dernière version candidate : RC29.2. Consulter `LISEZ_MOI_RC292.md` et `docs/V30_RC292_RELEASE.md`. Revue FP&A serveur sur hypothèses natives, scénarios de sensibilité, trésorerie, écarts par compte, exports CSV ; pas de nouveau chiffre officiel MPI, NO-GO production.

# Actualisation DIAVIFIN V3.0 RC29.1

Dernière version candidate : RC29.1. Consulter `LISEZ_MOI_RC291.md` et `docs/V30_RC291_RELEASE.md`. Analyse financière vérifiée RC15 : 30 indicateurs, 43 rubriques verticales, comparatifs homologues, traçabilité et exports CSV. Pas de chiffres officiels, pas de connexion native Sage ou Avialux ; NO-GO production.

# Actualisation DIAVIFIN V3.0 RC28.3

Dernière version candidate : RC28.3. Consulter `LISEZ_MOI_RC283.md` et `docs/V30_RC283_RELEASE.md`. Registre des événements externes neutres, comparaison, contrôle indépendant, protection des versions. Pas de connexion native Sage ou Avialux ; NO-GO production.

# Actualisation DIAVIFIN V3.0 RC28.2

Dernière version candidate : RC28.2. Consulter `LISEZ_MOI_RC282.md` et `docs/V30_RC282_RELEASE.md`. Revue transversale des cycles métiers, pièces, relations explicites et anomalies, avec export CSV et accès authentifié. Aucune comptabilisation ou connexion Sage réelle ; NO-GO production.

# Actualisation DIAVIFIN V3.0 RC28.1

Dernière version candidate : RC28.1. Consulter `LISEZ_MOI_RC281.md` et `docs/V30_RC281_RELEASE.md` avant tout essai. Centre d’intégration Sage : préparation de lots neutres et rapprochement attesté dans le pilote local ; aucun connecteur Sage natif ni autorisation de production. Les guides historiques ci-dessous restent utiles à la compréhension des versions précédentes.

# DIAVIFIN V3.0 RC27.5 — Régularisations & RAN

Nouveau : [Guide RC27.5](docs/V30_RC275_RELEASE.md). Voir Comptabilité générale > Régularisations & RAN. Propositions contrôlées, balance postclôture, variations patrimoniales. Aucun posting Sage, clôture automatique ou état réglementaire nouveau. Candidat de recette, NO-GO production.



Nouveau : [Guide RC27.3](docs/V30_RC273_RELEASE.md). Voir Comptabilité générale > Immobilisations. Registre, échéancier théorique, propositions de dotations, revue documentaire des mouvements. Candidat de recette, NO-GO production.

---

# DIAVIFIN V3.0 RC27.2 — Référentiel comptable et TVA

Nouveau : [Guide RC27.2](docs/V30_RC272_RELEASE.md). Voir Comptabilité générale > Référentiel & TVA. Profils documentés, contrôle TVA, mapping RC15. Candidat de recette, NO-GO production.

---

# DIAVIFIN V3.0 RC27.1 — Propositions comptables

Nouveau : [Guide RC27.1](docs/V30_RC271_RELEASE.md). Voir Comptabilité générale > Propositions comptables. Version de recette, pas de déploiement.

---

# DIAVIFIN V3.0 RC26.2 — relations métiers SQL

**Candidat de recette, NO-GO production.** [Guide RC26.2](docs/V30_RC262_RELEASE.md) · [Décisions V3.0](docs/V30_DECISIONS_ARCHITECTURE.md). Migration 021 préparée ; contrôles PostgreSQL réels à exécuter. Les sections antérieures sont historiques.

# DIAVIFIN V3.0 RC26.1 — intégrité SQL

**Candidat de recette, NO-GO production.** [Guide RC26.1](docs/V30_RC261_RELEASE.md) · [Décisions V3.0](docs/V30_DECISIONS_ARCHITECTURE.md). Migration 020 préparée ; recette PostgreSQL réelle à exécuter. Les sections antérieures sont conservées à titre historique.

# DIAVIFIN V3.0 RC26 — candidat de recette

**Pas de mise en production.** La version définitive est nommée **DIAVIFIN V3.0**. [Guide RC26 : projection comptable, publication opérateur et feuille de route](docs/V30_RC26_RELEASE.md). Voir Comptabilité générale > Recette V3.0. Les contrôles PostgreSQL 15+ sont préparés, non exécutés dans cette livraison. Les sections antérieures sont conservées comme historique.

# DIAVIFIN V2.0 RC24 — Relations SQL comptables

**Recette, pas de bascule en production.** [Migration, tests, relations et feuille de route RC24](docs/V20_RC24_RELEASE.md). Voir Comptabilité générale > Relations SQL dans les HTML. La migration PostgreSQL 017 est destinée à la cible normalisée isolée, pas au pilote. Le chargement MPI SQL est privé ; les tests PostgreSQL restent à exécuter.

# DIAVIFIN V2.0 RC23 — Comptabilité et reprise Sage MPI

**Livraison de recette confidentielle.** Ouvrir `DIAVIFIN_MPI.html` pour le dossier MY PROMOTION IMMOBILIÈRE préchargé (2023–2026) ; `DIAVIFIN.html` est la version générique sans données réelles. [Guide RC23](docs/V20_RC23_RELEASE.md) · [Tests RC23](docs/TEST_RESULTS_RC23.md). Le dossier `private/` et le HTML MPI ne doivent pas être publiés. Le serveur contrôlé reste distinct de l’historique Sage.

---

# DIAVIFIN V2.0 RC22 — Comptabilité générale

**Version de recette.** Accueil ou menu **Comptabilité · Saisie & journal** ; dans le portail partagé, ouvrir le dossier puis Comptabilité générale. Le HTML autonome contient une démonstration non persistante. [Guide RC22](docs/V20_RC22_RELEASE.md) · [Tests RC22](docs/TEST_RESULTS_RC22.md). Le plan indicatif et les états doivent être validés selon CGNC/PCSI.

---

# DIAVIFIN V2.0 RC21 — Extension relationnelle commerciale

**Candidat de réception uniquement.** La passerelle couvre 19 des 132 tables métiers. [Guide RC21](docs/V20_RC21_RELEASE.md) · [Tests RC21](docs/TEST_RESULTS_RC21.md) · [Dossier de réception](docs/RECETTE_V2.md).

# DIAVIFIN V2.0 RC20 — Production Readiness

Candidat de recette ; **production non autorisée**. Diagnostic de réception, exercice de reprise isolé, tests de livraison et vérification des habilitations. Aucun nouveau DDL. La version définitive sera V2.0.

- [Guide RC20](docs/V20_RC20_RELEASE.md)
- [Dossier de réception V2.0](docs/RECETTE_V2.md)
- [Résultats RC20](docs/TEST_RESULTS_RC20.md)

---

# DIAVIFIN V2.0 RC19 — Real Estate Intelligence

Pilote immobilier : avances, acquéreurs, titres fonciers, fonds notaire, rapprochement aux règlements et exports contrôlés. Version de recette, sans données réelles ni changement de schéma.

- [Guide RC19](docs/V20_RC19_RELEASE.md)
- [Recette RC19](docs/TEST_RESULTS_RC19.md)
- [Roadmap V2.0](docs/PRODUCTION_ROADMAP.md)

---

# DIAVIFIN V2.0 RC18 — Business Intelligence

Portefeuille multisociétés sécurisé et export BI serveur depuis des rapports approuvés et actuels. Version candidate hors production. Aucun changement de schéma.

- [Guide RC18](docs/V20_RC18_RELEASE.md)
- [Recette RC18](docs/TEST_RESULTS_RC18.md)
- [Guide Power BI](integrations/powerbi/README.md)
- [Roadmap](docs/PRODUCTION_ROADMAP.md)

---

# DIAVIFIN V2.0 RC17 — Financial Automation

Version candidate hors production : calendrier contractuel sur 13 semaines, traçabilité, export CSV et registre de dépendances. Aucun scénario écrasé ni changement SQL.

- [Guide RC17](docs/V20_RC17_RELEASE.md)
- [Recette RC17](docs/TEST_RESULTS_RC17.md)
- [Conditions de production](docs/PRODUCTION_GATE.md)

---

# DIAVIFIN V2.0 RC16 — Business Process Integration

Version candidate, hors production. Intégration du suivi des factures, échéances, règlements et avoirs. Calcul des encours côté serveur, lettrages brouillons contrôlés et circuit de validation existant. Pas de changement de schéma ni de comptabilisation automatique. 

- [Guide RC16](docs/V20_RC16_RELEASE.md)
- [Résultats RC16](docs/TEST_RESULTS_RC16.md)
- [Conditions de production](docs/PRODUCTION_GATE.md)
- [Roadmap vers V2.0](docs/PRODUCTION_ROADMAP.md)

---

# DIAVIFIN V2.0 RC15 — Accounting Intelligence

Version candidate, hors production. Nouveau générateur d’états analytiques brouillons depuis les balances et les règles de mapping explicites. 31 catégories, 43 rubriques, reçus figés, contrôles de dépendance et continuité facultative. Aucun mapping CGNC présumé, aucun changement de schéma physique ni bascule PostgreSQL.

- [Guide RC15](docs/V20_RC15_RELEASE.md)
- [Résultats RC15](docs/TEST_RESULTS_RC15.md)
- [Conditions de production](docs/PRODUCTION_GATE.md)
- [Roadmap vers V2.0](docs/PRODUCTION_ROADMAP.md)

---

# DIAVIFIN V2.0 RC14 — Database Integration

La version finale portera le nom **DIAVIFIN V2.0**, selon la décision utilisateur. RC14 reste une version candidate hors production. Outil de copie transactionnelle des 18 tables pilotes SQLite vers un PostgreSQL jetable, vérification du schéma et relecture exacte, révocation des sessions, diagnostic du rôle applicatif, recette Docker / CI dédiée.

- [Guide RC14 et procédure PostgreSQL](docs/V20_RC14_RELEASE.md)
- [Résultats RC14](docs/TEST_RESULTS_RC14.md)
- [Conditions de production](docs/PRODUCTION_GATE.md)
- [Feuille de route V2.0](docs/PRODUCTION_ROADMAP.md)

**Important :** PostgreSQL réel n'est pas disponible dans l'environnement de développement. La copie complète et les contrôles ont été testés localement avec SQLite comme cible de vérification algorithmique. Le pilote reste la source canonique. Aucun basculement automatique, aucun élargissement de la projection des 12 tables. PostgreSQL est limité aux bases de recette explicites `diavifin_test_*` dans la RC14. Les archives, données et clés réelles ne doivent jamais être incluses.

---

Les versions V1.0 ci-dessous sont historiques.

# DIAVIFIN V1.0 RC13 — Projection relationnelle multi-sociétés

RC13 : passerelle 12 tables, registre SQL de recette en lecture seule, politiques RLS proposées. Lire `docs/V10_RC13_RELEASE.md` et `docs/TEST_RESULTS_RC13.md`. Le pilote reste canonique. PostgreSQL réel non validé ; ne pas utiliser en production. `python tests/test_projection_rc13.py` vérifie le plan et l’API locale ; `bash database/recipe_projection_rc13.sh` exige une instance PostgreSQL de recette jetable.

---

# DIAVIFIN V1.0 RC11 — Intégration Sage contrôlée

**Recette hors production.** Import serveur Sage i7, balance brouillon, reçu de collecte et passerelle normalisée à huit tables. Contrôles mémoire sur quatre exports MPI, tests synthétiques ciblés réussis ; recette générale incomplète. Aucune nouvelle migration DDL.

- [Guide RC11](docs/V10_RC11_RELEASE.md)
- [Tests RC11](docs/TEST_RESULTS_RC11.md)
- [Conditions de production](docs/PRODUCTION_GATE.md)

Les sections précédentes sont historiques.

---

# DIAVIFIN V1.0 RC10 - Quality Assurance

**Recette synthétique, hors production.** Contrôles XLSX et exports renforcés, recette locale et dossier de réception métier. Aucune migration supplémentaire. 28 scripts rapides et 13 parcours navigateur réussis ; 2 parcours non conclusifs, 4 non relancés séparément.

- [Guide RC10](docs/V10_RC10_RELEASE.md)
- [Tests RC10](docs/TEST_RESULTS_RC10.md)
- [Cahier de recette métier](docs/RECETTE_METIER_RC10.md)
- [Conditions de production](docs/PRODUCTION_GATE.md)

Les guides précédents sont historiques. PostgreSQL réel et réception IT/métier restent obligatoires.

---

# DIAVIFIN V1.0 RC9 — Customization & UX

**Recette synthétique, hors production.** Centre de navigation, favoris personnels, préférences navigateur par compte et dossier, configuration no-code non destructive, prévisualisation des champs et correspondances d'import. Validation transactionnelle des définitions et valeurs personnalisées nouvelles. Aucun DDL supplémentaire ; reprendre une copie du dossier RC8 et conserver ses clés. PostgreSQL et validation métier non réalisés.

- [Guide RC9](docs/V10_RC9_RELEASE.md)
- [Tests RC9](docs/TEST_RESULTS_RC9.md)
- [Conditions de production](docs/PRODUCTION_GATE.md)

Les guides ci-dessous sont historiques. Les conditions de production restent obligatoires.

---

# DIAVIFIN V1.0 RC8 — Collaborative ERP

**Recette synthétique, hors production.** Nouveau registre de tâches collaboratives lié aux comptes réels, affectation, échéances, priorités, temps déclarés, commentaires, retour et approbation indépendante. Accès uniquement aux membres en lecture complète. Deux tables additives ; les anciennes missions restent distinctes. Les nouveautés nécessitent le serveur. PostgreSQL et recette métier non validés.

- [Guide RC8](docs/V10_RC8_RELEASE.md)
- [Tests RC8](docs/TEST_RESULTS_RC8.md)
- [Conditions de production](docs/PRODUCTION_GATE.md)

Conserver les bases et clés existantes, sauvegarder avant migration, utiliser uniquement des données fictives. Les guides suivants sont historiques.

---

# DIAVIFIN V1.0 RC7 — Business Integration

**Recette synthétique, hors production.** La RC7 ajoute un centre de contrôle balance/journal structuré, le rapprochement des mouvements par compte et une première correction de montant en accès filtré. Aucune migration DDL supplémentaire ; les politiques RC6 restent compatibles. Le serveur est requis pour ces nouveautés. PostgreSQL réel et le référentiel CGNC restent non validés.

- [Guide RC7](docs/V10_RC7_RELEASE.md)
- [Tests RC7](docs/TEST_RESULTS_RC7.md)
- [Conditions de production](docs/PRODUCTION_GATE.md)

Les guides précédents sont historiques. Utiliser des données fictives, conserver les clés et effectuer une sauvegarde avant mise à niveau.

---

# DIAVIFIN V1.0 RC6 — Data & Security

**Recette synthétique, non destinée à la production.** La RC6 ajoute une consultation filtrée côté serveur, une matrice d'habilitations par formulaire/champ, le blocage des anciennes voies d'accès pour ces membres et une migration additive. Les utilisateurs à accès filtré travaillent en lecture seule. Les droits d'écriture RC5 restent applicables aux membres en accès complet. PostgreSQL et la recette métier restent non validés.

- [Guide RC6](docs/V10_RC6_RELEASE.md)
- [Résultats des tests RC6](docs/TEST_RESULTS_RC6.md)
- [Conditions de mise en production](docs/PRODUCTION_GATE.md)

Les guides suivants sont historiques. Configurer des politiques explicites et le mode obligatoire `DIAVIFIN_REQUIRE_READ_POLICY=1` avant la recette collective. Le HTML autonome ne comprend pas les fonctions de sécurité serveur. Conserver toutes les clés et bases existantes. Ne pas déposer de données réelles dans cette version de recette.

---

# DIAVIFIN V1.0 RC5 — Identités et habilitations

**Version de recette, non destinée à la production.** Cette livraison conserve le socle RC4 et ajoute le TOTP, les politiques d’écriture transactionnelles et les contrôles de restauration associés. Voir [le guide RC5](docs/V10_RC5_RELEASE.md), [les conditions de production](docs/PRODUCTION_GATE.md) et [les tests RC5](docs/TEST_RESULTS_RC5.md). Le HTML autonome ne comprend pas les fonctions de sécurité serveur. Les droits de lecture par famille/colonne ne sont pas isolés. Ne pas déposer de données réelles avant validation IT/métier.

Pour le serveur local : installation RC4, provisionnement du coffre, enrôlement via `python -m backend.mfa enroll`, puis administration > Habilitations d’écriture. Les modes `DIAVIFIN_REQUIRE_MFA=1` et `DIAVIFIN_REQUIRE_WRITE_POLICY=1` doivent être activés après configuration des comptes. Ne jamais régénérer les clés existantes.

---

# DIAVIFIN V1.0 RC4 — Exploitation et recette collective

**Version candidate, non autorisée pour la production.** La RC4 reprend les 18 modules, 115 formulaires et 1 645 champs de la RC3. Elle ajoute un diagnostic administrateur, une sauvegarde intégrale SQLite chiffrée, un profil HTTPS de recette explicite et une passerelle de transfert limitée à cinq tables normalisées. La base active reste le registre pilote; aucune donnée MPI n'est livrée.

- [Guide RC4](docs/V10_RC4_RELEASE.md)
- [Résultats de recette RC4](docs/TEST_RESULTS_RC4.md)
- [Conditions de production](docs/PRODUCTION_GATE.md)
- [Guide RC3, calculs financiers](docs/V10_RC3_RELEASE.md)

Les guides historiques ci-dessous sont conservés pour référence. Les instructions RC4 prévalent, notamment l'installation et les sauvegardes. Le profil réseau reste désactivé par défaut. Ne pas utiliser des données réelles tant que la recette métier et la validation IT n'ont pas abouti.

---

# DIAVIFIN V1.0 RC3 — Moteur financier centralisé

**Candidate de recette locale, non destinée à la production.** La RC3 conserve les 18 modules, 115 formulaires et 1 645 champs de la RC2. Elle ajoute le recalcul serveur du moteur FI (54 formules, 50 agrégats), les KPI personnalisés, les rapports calculés par le serveur, le registre des preuves (13 tables pilotes) et le contrôle des dépendances avant validation. Node.js 22 est requis pour ces nouveaux calculs serveur ; aucune installation npm. La version HTML autonome reste utilisable sans installation.

- [Guide RC3 et installation](docs/V10_RC3_RELEASE.md)
- [Conditions de production](docs/PRODUCTION_GATE.md)
- [Résultats de recette RC3](docs/TEST_RESULTS_RC3.md)

Les documents et modules des versions précédentes sont conservés. Les sections historiques ci-dessous ne décrivent pas nécessairement les fonctionnalités de la RC3 : le guide RC3 prévaut. PostgreSQL réel, tables normalisées et sécurité de production restent non validés. Aucune donnée MPI incluse.

---

# DIAVIFIN V1.0 RC2 — Coffre documentaire & sécurité du pilote

**Nouvelle version de recette locale, hors production.** Conservation des 18 modules, 115 formulaires et 1 645 champs. Coffre documentaire serveur avec chiffrement AES-GCM, droits par dossier et niveau de confidentialité, empreinte SHA-256, historique des téléchargements/retraits et restauration contrôlée ; limitation concurrente des tentatives de connexion. 12 tables pilotes, socle financier normalisé inchangé.

- [Guide de démarrage et note RC2](docs/V10_RC2_RELEASE.md)
- [Conditions de production](docs/PRODUCTION_GATE.md)
- [Résultats de recette RC2](docs/TEST_RESULTS_RC2.md)

Le coffre n'est disponible qu'en mode serveur. La RC2 ne doit pas être exposée au réseau ni utilisée comme source principale de production avant les contrôles requis. PostgreSQL réel, migration normalisée et sécurité de production restent non validés. Les sections suivantes décrivent les livraisons historiques ; la note RC2 prévaut.

---

# DIAVIFIN V1.0 RC1 — Candidate de recette

**Nouveau :** cartographie des risques, scoring, échéances fiscales/juridiques, préconsolidation de gestion, recalcul serveur ciblé, restauration isolée et recette continue préparée. 18 modules métiers, 20 familles, 115 formulaires, 1 645 champs.

- [Note de version RC1](docs/V10_RC1_RELEASE.md)
- [Conditions de mise en production](docs/PRODUCTION_GATE.md)
- [Recette automatisée](run_recipe.py)

Pilote local, hors production. Ouvrir DIAVIFIN.html (individuel) ou utiliser les scripts Windows du serveur local (collaboration). Aucune donnée confidentielle n’est incluse. Les sections ci-dessous sont l’historique des versions ; la note RC1 prévaut.

---

# DIAVIFIN V0.9 — Reporting & BI Center

**Version actuelle du pilote :** tableaux de bord paramétrables, KPI arithmétiques, modèles versionnés, rapports figés avec manifeste source, contrôle serveur et exports BI. 113 formulaires, 1 623 champs, 18 modules et 20 familles. Voir [la note de version V0.9](docs/V09_RELEASE.md) et [la connexion Power BI par fichiers](integrations/powerbi/README.md). Usage local de recette exclusivement.

Les sections suivantes décrivent les livraisons historiques et les instructions de base ; la note V0.9 prévaut pour les nouveautés et limites actuelles.

---

# DIAVIFIN V0.8 — Financial Planning Center

**Nouveau :** business plan intégré simplifié, révisions de scénarios, écarts budgétaires, trésorerie 13 semaines, échéancier, WACC/DCF/VAN/TRI, multiples, sensibilité et Monte-Carlo reproductible. Voir [la note de version V0.8](docs/V08_RELEASE.md). Aucun changement de schéma du pilote. Recette locale uniquement.

---

# DIAVIFIN V0.7 — Document Review & Bank Reconciliation

**Nouveau :** extraction locale de texte et tableaux PDF natifs, propositions de champs facture, import bancaire contrôlé, recherche de chèques, rapprochement assisté et partiel, garde-fous serveur anti-surallocation, continuité des relevés et contrôle des totaux des lignes facture. Voir [la note de version V0.7](docs/V07_RELEASE.md). Les modules et le catalogue précédents sont conservés. Aucun changement de schéma requis ; pilote local de recette uniquement.

---

# DIAVIFIN V0.6 — Financial Intelligence Center

**Nouveau :** 50 agrégats sources, 54 formules documentées, sélection explicite des versions financières, modèles de rubriques dans la matrice, comparatif, diagnostic et exports traçables. Voir [la note de version V0.6](docs/V06_RELEASE.md). Toutes les fonctions V0.5 sont conservées. Aucun changement SQL requis. Moteur client en lecture seule, pilote de recette local uniquement.

---

# DIAVIFIN V0.5 — Data Entry Studio avancé

**Nouveau :** grille par lots, matrice financière pluriannuelle, registre des contrôles, dictionnaire et dossier société 360°. Le pilote collaboratif V0.4 est conservé et ses contrôles serveur renforcés. Lire [la note V0.5](docs/V05_RELEASE.md) pour démarrer, migrer et tester. Base vide, usage local de recette uniquement.

---

# DIAVIFIN V0.4 — Pilote transactionnel local

**Nouveau :** registre SQL par enregistrement, sauvegarde différentielle, historique individuel et migration additive depuis V0.3b. Le socle fonctionnel précédent est conservé. Pour démarrer, consulter [la note V0.4](docs/V04_RELEASE.md). Pour migrer un dossier existant, travailler sur une copie de sauvegarde, puis `python -m backend.migrate_records --apply`. Le serveur reste local uniquement. Le mode HTML autonome n'utilise pas le registre SQL. PostgreSQL et les tables métiers normalisées restent à valider et à connecter.

---

## Documentation historique conservée (V0.3b et versions précédentes)

# DIAVIFIN V0.3b — Pilote local de collaboration

**Nouveau :** portail de connexion, affectations par dossier société, sauvegardes serveur versionnées, circuit de contrôle et historique. Pour démarrer en mode partagé, exécuter `INIT_ADMIN_WINDOWS.bat`, puis `START_WINDOWS.bat` et ouvrir `http://127.0.0.1:8080/collaboration`. Le mode HTML individuel reste disponible. Lire **[la documentation V0.3b](docs/V03B_RELEASE.md)** avant utilisation. Le pilote ne doit pas être exposé au réseau et n'est pas une version de production. SQLite testé, adaptateur PostgreSQL non testé; aucune donnée MPI incluse.

---

## Documentation historique V0.3a (conservée pour les fonctions individuelles)

# DIAVIFIN — Finance Workspace V0.3a

Version incrémentale locale de travail, à base vide. DIAVIFIN est destiné à l'analyse et au pilotage financier multisociété et multiexercice. Ce dépôt est un **prototype fonctionnel**, pas une version de production. Le plan comptable détaillé et le mapping CGNC sont volontairement reportés à la phase de corrections.

## Nouveau dans V0.3a

Centre Missions & tâches, répertoire local des collaborateurs, missions liées à la société et à l’exercice, tableau Kanban ou liste, filtres par mission/responsable/validation, calcul d’avancement hors tâches annulées, échéances et journal des travaux effectués avec export CSV et impression. Les 18 modules existants sont conservés. Trois formulaires supplémentaires sont intégrés au catalogue, et trois champs sont ajoutés au formulaire des tâches. Les identités locales ne sont pas des utilisateurs authentifiés. La migration SQL de collaboration est une proposition non exécutée ; elle ne doit pas être utilisée en production. Voir `docs/V03A_RELEASE.md` et `docs/PRODUCTION_ROADMAP.md`.

## 1. Démarrer immédiatement

**Sans installation :** ouvrir `DIAVIFIN.html` avec Chrome, Edge ou Firefox. Le fichier contient l'interface, le catalogue et les calculs. Créer d'abord une société puis son exercice. Les formulaires, la grille, la personnalisation, l'import Sage TXT, les calculs et les exports CSV/JSON sont disponibles hors connexion. Si le navigateur interdit l'accès à IndexedDB sur `file://`, les données ne persistent pas : exporter une sauvegarde JSON avant fermeture, ou utiliser le serveur local ci-dessous.

**Avec OCR et exports Office :**

1. Décompresser le ZIP dans un dossier de travail, hors d'un dossier Git public.
2. Installer Python 3.11 ou 3.12. Sous Windows, lancer `START_WINDOWS.bat` (connexion Internet nécessaire au premier téléchargement des dépendances). Ou utiliser les commandes :

```bash
python -m venv .venv
# Windows PowerShell : .\.venv\Scripts\Activate.ps1
# Linux/macOS : source .venv/bin/activate
python -m pip install -r backend/requirements.txt
python -m backend.server
```

3. Ouvrir <http://127.0.0.1:8080/>. Garder cette même URL : les données navigateur sont séparées par origine.
4. Pour l'OCR de scans, installer Tesseract OCR et les langues `fra`, `eng`, et éventuellement `ara` ; vérifier `tesseract --list-langs` et la présence de Tesseract dans le PATH. Les PDF contenant du texte peuvent être lus sans exécuter Tesseract. Le serveur est prévu uniquement pour la machine locale ; **ne pas l'exposer à Internet ni au réseau de l'entreprise**.

## 2. Parcours d'essai

1. Dans l'accueil, créer une société (code, raison sociale et champs d'identification). Créer son exercice avec les dates exactes.
2. Ouvrir `Data Entry Studio`, choisir une famille, puis un formulaire. Tester les modes essentiel et détaillé, la grille (double-clic sur une cellule), le copier-coller d'un tableau et le choix des colonnes.
3. Ouvrir `Connecteur Sage`. Choisir un grand livre TXT ; contrôler le profil, les dates, l'équilibre, les soldes cumulés, le RAN, les doublons potentiels et les pièces manquantes. Valider l'instantané après lecture des contrôles.
4. Examiner `Grand livre Sage`, `Balance reconstruite`, puis `Analyse financière` : comparer les exercices sans assimiler une situation intermédiaire à une clôture annuelle. Aucun plan comptable d'une société réelle n'est intégré.
5. Pour saisir un bilan ou un CPC officiel, créer une version d'état et ses lignes. La page `Bilan · CPC · ESG` compare les états saisis directement, sans les additionner aux calculs issus du grand livre.
6. Dans `Customization Studio`, créer des champs, formulaires, modules et étapes intermédiaires. Dans `Calculs et simulations`, tester les formules arithmétiques, VAN, TRI conventionnel, WACC et DCF simplifié.
7. Sauvegarder régulièrement avec `Sauvegarde & export` (JSON). Pour Power BI, importer le CSV de la balance ou de l'analyse via Power Query ; il ne s'agit pas d'un connecteur Power BI direct.

### Profil Sage

Par défaut, neuf colonnes tabulées sans en-tête : compte, date comptable, journal, pièce, libellé, lettrage, débit, crédit, solde cumulé. Les positions, le séparateur et l'encodage sont configurables. Le lecteur gère UTF-8, CP850 et Windows-1252 ; le format n'est pas imposé par une version spécifique de Sage. Les dates acceptent JJMMAA (2000–2099), JJ/MM/AAAA et AAAA-MM-JJ. Les montants du grand livre sont convertis en entiers au 1/10 000 de devise, dans la plage des entiers sûrs JavaScript. Les montants négatifs en colonnes débit/crédit sont signalés, et non inversés automatiquement.

Le profil charge **un instantané actif par société et exercice**, pas un flux incrémental : si un nouvel export cumulé arrive, il remplace explicitement l'ancien. Le journal RAN contribue aux soldes d'ouverture et non aux mouvements. Le solde cumulé est contrôlé dans l'ordre du fichier. Les références de pièce absentes restent absentes. Aucun doublon potentiel n'est éliminé sans décision de l'utilisateur.

## 3. Architecture des sources

```text
DIAVIFIN/
├── DIAVIFIN.html              # interface autonome générée
├── START_WINDOWS.bat          # démarrage local avec services auxiliaires
├── build.py                   # régénération du HTML
├── frontend/
│   ├── index.template.html
│   ├── styles.css
│   ├── app.js                 # navigation, saisie, import, calculs, export
│   ├── missions.js            # centre des missions et reporting des travaux
│   └── catalog.json           # 107 formulaires SQL + 2 extensions locales
├── backend/
│   ├── server.py              # FastAPI : OCR, XLSX, exports Office
│   └── requirements.txt
├── database/
│   ├── DIAVIFIN_database.sql  # socle PostgreSQL précédent inchangé
│   ├── DIAVIFIN_test.sql      # recette SQL précédente
│   └── migrations/           # proposition de migration collaboration, non exécutée
├── docs/
│   ├── SQL_Foundation.md
│   ├── INTEGRATION_AVIALUX.md
│   ├── VERIFICATION.md       # recette historique V0.2
│   ├── V03A_RELEASE.md
│   └── PRODUCTION_ROADMAP.md
└── tests/
    ├── smoke_browser.py
    ├── smoke_api.py
    └── smoke_missions.py
```

Régénérer après modification des sources : `python build.py`.

### Données et interface

20 familles, 18 modules principaux, 112 formulaires (107 hérités du catalogue SQL, 2 extensions V0.2 et 3 nouveaux formulaires de collaboration). Le catalogue comprend 1 619 champs configurés. Les familles, écrans et dépendances sont décrits dans `frontend/catalog.json`. Les champs peuvent être saisis dans une fiche à sections ou en grille. Les tables partagent les références locales quand elles sont connues. Les relations, règles, formules et montants ne sont pas encore intégralement validés côté SQL. Certains libellés techniques restent à franciser.

Les fenêtres sont latérales ou centrales redimensionnables ; les onglets et la navigation par pages sont réglables. Les modes de profondeur et de densité sont indépendants. Montserrat est utilisée si installée sur la machine ; sinon police système. Aucune dépendance CDN. Pas d'IA générative.

## 4. État des modules

| Module | Disponible dans ce jet | À compléter pour la version cible |
|---|---|---|
| Gestion des sociétés | CRUD, exercices, référentiels, relations locales | droits et gouvernance serveur |
| Gestion des groupes | groupes, participations, transactions, écrans de saisie | moteur de consolidation et éliminations |
| Documents et OCR | métadonnées, OCR/lecture PDF via serveur local | structuration automatique des factures, stockage documentaire et contrôles |
| Collecte | catalogue, saisie, CSV/TXT/XLSX, contrôle Sage | connecteurs logiciels directs et import multi-profils enregistré |
| Fiabilisation comptable | comptes, balances, écritures, Sage et contrôles | validation comptable exhaustive, mapping CGNC |
| Rapprochement | tableaux de banque, opérations, chèques, correspondances | algorithmes automatiques de lettrage et rapprochement |
| BFR | formulaires clients/fournisseurs/stocks et BFR comptable indicatif | balances âgées, délais et allocation métier testés |
| Analyse financière | balance, résultat classes 6–7, indicateurs par préfixe, états saisis comparatifs | bilan/CPC CGNC générés, ESG, CAF, ratios et retraitements complets |
| Diagnostic | notes, risques, indicateurs provisoires | règles et conclusions validées |
| Stratégie | modèles et formulaires SWOT/PESTEL/Porter, marché, objectifs | visualisations et analyses sectorielles avancées |
| Risques | registre, contrôles, scoring, mitigation : saisie | scoring et stress tests métier automatisés |
| Juridique et fiscal | obligations, déclarations, contrats, litiges : saisie | référentiels réglementaires versionnés et moteur fiscal |
| Business plan | hypothèses, ventes, coûts, financement et prévisions : saisie | états prévisionnels interconnectés |
| Trésorerie et financement | contrats, échéanciers, banques et prévisions : saisie | moteur de trésorerie et DSCR validé |
| Ingénierie financière | formulaires et calculs manuels VAN, TRI, DCF, WACC | valorisation liée aux scénarios et données comptables |
| FP&A | budgets, forecasts, hypothèses et simulations : saisie | prévisions intégrées, analyse des écarts, Monte-Carlo |
| Reporting | comparatif, impression PDF, CSV, JSON et exports Office via API | Report/Dashboard Builder exhaustifs et Power BI direct |
| Audit | journal local, contrôles, tâches et corbeille | audit inviolable, permissions et séparation des rôles |

Les extensions sectorielles sont accessibles depuis `Secteurs & extensions`. Les formulaires de promotion immobilière, BTP, production, services et intragroupe sont disponibles ; des modèles supplémentaires peuvent être créés. Les règles sectorielles spécifiques (banques, assurances, etc.) ne sont pas prêtes à la production.

## 5. PostgreSQL et migration

Le fichier `database/DIAVIFIN_database.sql` est le socle de 126 tables établi précédemment. Il est conservé tel quel. Il peut être installé dans une base **vide et séparée** pour étude et recette, jamais dans un dossier de production ou une base Avialux existante sans migration contrôlée :

```bash
createdb -U postgres diavifin_dev
psql -U postgres -d diavifin_dev -v ON_ERROR_STOP=1 -f database/DIAVIFIN_database.sql
psql -U postgres -d diavifin_dev -v ON_ERROR_STOP=1 -f database/DIAVIFIN_test.sql
```

Le serveur FastAPI de cette version ne lit/écrit pas cette base ; l'interface utilise IndexedDB. Il reste à rapprocher les entités, créer les migrations, mapper les identifiants et mettre en place les API CRUD, la sécurité multi-utilisateurs, les transactions, la validation métier et les tests PostgreSQL. Voir `docs/INTEGRATION_AVIALUX.md`.

## 6. Sécurité et confidentialité

Aucune extraction Sage réelle, aucun fichier MAE, aucune société ni aucune donnée financière confidentielle ne sont présents dans ce pack. Le premier démarrage est vide. Le stockage local est modifiable et non chiffré par l'application : ce prototype ne fournit ni authentification, ni contrôle d'accès serveur, ni audit inviolable. Utiliser des données fictives ou anonymisées pour les essais ; ne pas verser les fichiers réels à un dépôt public. Les données de test sont uniquement en mémoire lors de la recette navigateur. Les exports JSON et Office peuvent contenir des données financières : les conserver dans un dossier protégé.

## 7. Recette

Voir `docs/VERIFICATION.md`. La cible V1.0 reste celle validée : 18 modules totalement fonctionnels, React/TypeScript, FastAPI, PostgreSQL, OCR, sans IA générative, multi-utilisateurs, validation hiérarchique et déploiement sécurisé. Ce premier jet ne doit pas être présenté comme cette V1.0.

## Objectif V5.0 — préparation de la réception

Voir `LISEZ_MOI_V5_PREPARATION.md` et `docs/V5.0_CHECKLIST.md`. Contrôle Neon physique en lecture seule et matrice des 115 formulaires dans `integrations/neutral/v5_preflight/`. Le build reste `4.0-rc22`, hors production.

### Préparation V5 Alpha — préférences SQL
Consulter [LISEZ_MOI_V5_ALPHA_PREFERENCES.md](LISEZ_MOI_V5_ALPHA_PREFERENCES.md). Service de recette uniquement; NO-GO production.

### Préparation V5 Alpha — référentiels SQL
Consulter [LISEZ_MOI_V5_ALPHA_REFERENTIELS.md](LISEZ_MOI_V5_ALPHA_REFERENTIELS.md). Consultation, création et renommage de brouillons sur trois référentiels synthétiques; NO-GO production.

### Préparation V5 Alpha — référentiels commerciaux SQL
Consulter [LISEZ_MOI_V5_ALPHA_REFERENTIELS_COMMERCIAUX.md](LISEZ_MOI_V5_ALPHA_REFERENTIELS_COMMERCIAUX.md). Trois référentiels commerciaux supplémentaires en recette synthétique; six au total avec le lot précédent. Aucune activation opérationnelle; NO-GO production.

## V5.0 Alpha - Socle comptable de recette

Voir [LISEZ_MOI_V5_ALPHA_SOCLE_COMPTABLE.md](LISEZ_MOI_V5_ALPHA_SOCLE_COMPTABLE.md). Comptes inactifs et journaux brouillons, consultation du calendrier, aucune activation ni cloture. NO-GO.

### V5.0 Alpha — Import de plan normalisé et couverture du calendrier

Voir [LISEZ_MOI_V5_ALPHA_IMPORT_PLAN.md](LISEZ_MOI_V5_ALPHA_IMPORT_PLAN.md). Import CSV additif en brouillons inactifs, aperçu scellé, transaction unique et relecture; diagnostic des jours manquants et chevauchements. Recette Cloud4 exclusivement, aucun plan officiel fourni, NO-GO.

## V5.0 Alpha - approbation et calendrier (recette uniquement)

Voir [le guide du lot](LISEZ_MOI_V5_ALPHA_APPROBATION_CALENDRIER.md). Pas de deploiement ni de bascule.

## V5.0 Alpha — numérotation transactionnelle de recette

Voir [LISEZ_MOI_V5_ALPHA_NUMEROTATION.md](LISEZ_MOI_V5_ALPHA_NUMEROTATION.md). Numérotation par journal et période mensuelle, soumission existante réutilisée, relecture et idempotence; format synthétique non certifié. Aucun déploiement ni bascule.

### V5.0 Alpha — Grand livre et balance normalisés (recette uniquement)

Voir `LISEZ_MOI_V5_ALPHA_GRAND_LIVRE_BALANCE.md`. Lecture contrôlée de `accounting.journal_entry` et `accounting.journal_line`, avec rapprochement du grand livre et de la balance. PostgreSQL physique et activation de production non validés. Aucun changement des migrations historiques.


## V5.0 RC06.5 — Sauvegarde et restauration
Voir [le guide RC06.5](LISEZ_MOI_V5_RC06_5.md) et `integrations/neutral/v5_rc065_setup/`. SQL de recette cumulatif RC06.4 inchangé; nouveau kit de sauvegarde, contrôle de gel et miroir chiffré. NO-GO production.
