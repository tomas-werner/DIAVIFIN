# DIAVIFIN V3.0 — Référentiel de décisions et contrat d'architecture

**Statut :** décisions utilisateur confirmées, propositions techniques identifiées comme telles. Référentiel établi lors du cadrage RC26, conservé dans RC26.1. Voir `V30_RC261_RELEASE.md` pour les modifications SQL apportées depuis. Ni RC27 livrée ni déploiement autorisé.

## 1. Décisions confirmées

| ID | Décision validée | Conséquence pour V3.0 |
|---|---|---|
| D01 | Synchroniser Sage et DIAVIFIN | Connecteur à deux sens contrôlé, selon les interfaces effectivement disponibles ; ne pas assimiler la synchronisation à une double saisie ou à deux registres maîtres. |
| D02 | Tous types de sociétés et secteurs | Noyau commun, référentiels versionnés et extensions sectorielles. Première recette sur MPI et le référentiel marocain CGNC/PCSI. |
| D03 | Validation paramétrable par société et opération | Politiques et étapes versionnées, seuils et responsabilités ; appliquer les règles en vigueur à l'enregistrement de chaque dossier. |
| D04 | Écritures proposées puis validées | Aucun posting automatique ; propositions explicites, équilibre débit/crédit, contrôle humain, correction tracée. |
| D05 | Droits par société, module, action et niveau hiérarchique | Autorisations côté serveur, politique de refus par défaut, vérification à chaque consultation, export et mutation. |
| D06 | Architecture hybride | Composants locaux pour les échanges avec Sage, services centralisés privés et accès sécurisé ; topologie et implantation des données à faire valider. |
| D07 | Pas d'intelligence artificielle pour le moment | Pas de service IA générative, modèle externe ni transmission de données à un fournisseur IA. Calculs et règles déterministes ; OCR local existant séparé, sans nouvelle fonction IA. |
| D08 | Power BI par exports Excel et CSV | Pas de connexion directe de Power BI à la base dans le périmètre V3.0. |
| D09 | Intégration complète d'Avialux | Objectif de fusion fonctionnelle, non réalisation acquise ; sources autorisées, commit, licence, inventaire et migrations à obtenir. |
| D10 | Nombre de collaborateurs et sociétés à définir | Architecture extensible ; aucun chiffre de capacité garanti sans mesure des volumes et de la concurrence. |
| D11 | Version finale nommée DIAVIFIN V3.0 | RC = candidat de recette ; la publication finale nécessite une réception technique et métier. |

## 2. Contrat de synchronisation Sage — proposition technique

Recommandation à confirmer avec la finance : Sage demeure maître des écritures comptabilisées officiellement pendant la transition ; DIAVIFIN demeure maître des propositions, des circuits métier, des validations et des analyses. Les écritures approuvées dans DIAVIFIN sont éligibles à une transmission, mais ne deviennent « confirmées Sage » qu'après réception et rapprochement d'une preuve d'intégration. L'inverse (Sage -> DIAVIFIN) actualise le registre historique ou une projection versionnée. Il ne crée pas une deuxième écriture métier ou une nouvelle demande d'envoi. Le pilote actuel reste la source canonique des écritures contrôlées DIAVIFIN ; la projection RC26 n'est pas le grand livre officiel. Une modification ultérieure de l'autorité comptable nécessite une décision explicite et un plan de bascule.

Flux sortant cible : pièce métier -> proposition -> validation selon politique -> file d'échange -> export ou interface Sage autorisée -> accusé de réception -> rapprochement des lignes -> confirmation ou anomalie. Un échec ou accusé absent impose un contrôle avant relance. Les refus, délais et divergences sont conservés sans écrasement. Une écriture comptabilisée ne se corrige pas par modification directe : contrepassation / écriture de correction après validation.

Flux entrant cible : fichier ou API -> zone de transit -> contrôle format, identité société/exercice, comptes, lignes et totaux -> lot versionné scellé -> sélection contrôlée -> rapprochement des identifiants externes. Utiliser une identité stable de la source quand elle existe et un hash de contenu pour vérifier la révision ; ne pas supposer que date/journal/pièce identifie une écriture Sage sans ambiguïté. Réimporter un instantané cumulé ne doit pas cumuler les mêmes mouvements. Aucun SQL direct sur une base Sage active sans interface supportée et approbation.

### Relations cibles à spécifier avant DDL

Les noms ci-dessous désignent des responsabilités de tables/services, pas des tables installées. Réutiliser les objets existants après comparaison avec le DDL RC26 et les sources Avialux.

| Objet | Références principales / garanties |
|---|---|
| Connexion d'intégration | Société, système externe, profil d'échange versionné, statut ; secrets hors tables applicatives et hors dépôt |
| Correspondance externe | Société, système, type d'objet, identifiant externe stable, identifiant interne vérifié ; unicité selon périmètre et type, historique de version |
| Lot d'import/export | Société, connexion, exercice/période si pertinent, empreinte, auteur, statut, révision, provenance |
| Proposition comptable et source métier | Société, opération source, compte/journal/période, version du modèle, lignes débit/crédit, justificatifs ; lien univoque à la comptabilisation attendue |
| File d'envoi (outbox) | Société, proposition approuvée, clé d'idempotence, révision, état et tentatives ; création dans la même transaction que l'autorisation de publication |
| Accusé / rapprochement | Lot, identifiant transmis, référence Sage vérifiée, statut, écarts, preuves ; aucune confirmation en l'absence de preuve |
| Anomalie d'intégration | Lot, opération source, catégorie, responsable, résolution, événements de révision |

Critères : pas de double envoi après timeout ; pas de doublon après aller-retour Sage ; refus des références inter-sociétés ; pas d'export sans validation ; rejet d'une période fermée ; échec simulé sans perte d'écriture ; rapprochement des totaux par exercice/lot/journal/compte. Sans interface Sage idempotente, aucune relance automatique d'une demande au résultat incertain.

## 3. Noyau multisectoriel

Les objets communs : organisation, société, établissements, exercices, périodes, devises, référentiel applicable, plan comptable, tiers, journaux, pièces, projets, centres analytiques, documents, utilisateurs et affectations. Le secteur n'impose pas à lui seul un référentiel comptable. Associer explicitement pays/référentiel et versions effectives des règles comptables et fiscales ; ne pas appliquer le CGNC à toutes les juridictions ni le PCSI à toutes les activités. Les extensions (immobilier, BTP, industrie, services, commerce, autres) doivent réutiliser les identités communes, sans dupliquer les tiers ni les écritures. MPI est le dossier pilote : 10 380 lignes sur quatre extractions 2023–2026 ; 2026 arrêté au 30 septembre. Les états reconstruits restent indicatifs et doivent être rapprochés aux états approuvés.

## 4. Circuits et permissions

Proposition : politique de validation versionnée par société / type d'opération / conditions (seuil, catégorie, risque). Les opérations gardent la version appliquée. Étapes possibles : brouillon, soumis, contrôlé, approuvé, transmis, confirmé, rejeté/retourné, corrigé. Les statuts d'échange ne remplacent pas le statut comptable. Séparation des rôles par défaut, pas d'auto-approbation, délégation bornée et motivée, justification des exceptions, audit auteur/date/ancienne et nouvelle valeur. Les seuils et règles sont paramétrables, pas des montants imposés par ce document.

Droits proposés : société + module + action (consulter, créer, modifier brouillon, soumettre, contrôler, approuver, exporter, administrer, publier) + niveau hiérarchique/affectation. Refus par défaut et aucune permission implicite par simple rôle administrateur. Les accès aux montants, documents, exports et éventuelles fonctions de synchronisation sont contrôlés séparément. Tester la révocation de droits en cours d'opération, l'escalade, les approbations concurrentes, la visibilité entre sociétés et la confidentialité des journaux.

## 5. Hébergement hybride — architecture proposée

Un environnement privé central (FastAPI, PostgreSQL, stockage de documents protégé, sauvegardes) constitue la cible, avec une passerelle locale près de Sage. Le choix de l'emplacement exact et des hébergeurs reste à valider avec IT. La passerelle échange via une API authentifiée, HTTPS, secrets hors code, moindre privilège, messages rejouables et journal d'échange ; pas d'exposition publique de PostgreSQL, pas de synchronisation de fichiers SQLite sur un partage réseau, pas de réplication libre de données de production. Une interruption de liaison doit suspendre ou mettre en attente les transmissions, sans créer de seconde base maître. Séparer dev/recette/production, chiffrer stockage et sauvegardes, vérifier restauration et procédure de repli ; définir RPO/RTO et localisation après validation des contraintes de l'entreprise.

## 6. BI et Avialux

BI : exports Excel/CSV cohérents par société/période/version approuvée, identifiants stables, dictionnaire de données, types décimaux et dates explicites, valeurs absentes distinctes de zéro, contrôle des droits et journal d'export. Neutraliser les formules CSV/Excel issues de texte non fiable et ne pas diffuser un export nominatif à des destinataires non habilités. Les requêtes Power Query existantes sont conservées et testées dans l'outil cible ; pas de connecteur SQL Power BI direct.

Avialux : la note `docs/INTEGRATION_AVIALUX.md` indique le dépôt `https://github.com/tomas-werner/avialux`, l'échec du clonage antérieur et l'absence de licence confirmée. L'objectif d'intégration complète est confirmé, mais le code n'est pas disponible dans cette archive. Obtenir un ZIP autorisé ou un accès au dépôt, confirmer le commit et les droits. Inventorier UI/React, API/FastAPI, schémas et migrations, workflow, authentification, tests ; produire une matrice conserver/adapter/migrer/remplacer. Fusionner sans écraser les bases existantes ; aligner sociétés, utilisateurs et référentiels ; procéder par migrations testées et conserver les fonctionnalités DIAVIFIN actuelles. Ne pas importer du code dont la réutilisation n'est pas autorisée. Aucune fusion n'est annoncée comme réalisée.

## 7. Priorités et portes de sortie

| Étape | Travaux | Validation exigée |
|---|---|---|
| RC26.1 (proposée) | Réconcilier passerelles (19 tables métier générales observées, projection RC26 spécifique), corriger références de tests, renforcer cohérence période/journal, hiérarchie des comptes, contrepassations, intégrité des affectations et sécurité ; exécuter migrations PostgreSQL 16 isolées | Tests de contraintes, RLS sur deux sociétés, concurrence, régression, inventaire réel et analyse des index ; aucun test sur la base de production |
| RC27 | CGNC/PCSI, modèles d'écritures versionnés, TVA, amortissement, inventaire/clôture, états, préparation connecteur Sage et contrôle humain | Balance, Bilan, CPC, ESG, ETIC, tableau de financement rapprochés aux sources officielles ; règles et mapping approuvés |
| RC28 | Relations pièces métier/écritures, achats/ventes/banque, immobilier, connecteur Sage et fusion Avialux selon accès et tests | Scénarios de bout en bout, idempotence, rapprochement, aucun double enregistrement, workflow et droits testés |
| RC29 | Analyse, FP&A, consolidation, contrôles et BI par exports uniquement | Traçabilité aux sources, exports Excel/CSV et Power Query réels, droits de diffusion |
| RC30 | Infrastructure hybride, sécurité, performance, sauvegarde et formation | Restauration réelle, dimensionnement, recette finance/IT/direction, audit indépendant, Go/No-Go écrit |

La correction documentaire et les deux assertions de version RC26 obsolètes constituent le seul changement de cette livraison de cadrage ; les autres travaux SQL restent à effectuer. Le plan ne remplace pas l'audit RC26, et ne constitue pas un résultat de recette PostgreSQL. Aucun DDL nouveau n'est installé par ce document. Les 525 candidates d'index de l'audit sont à évaluer avec des plans d'exécution et la charge réelle, pas à ajouter automatiquement.

## 8. Informations restant à fournir (pas de mots de passe dans le chat)

- Sage : produit/édition/version, installation locale ou hébergée, formats d'import d'écritures acceptés ou API officiellement disponible, mode de preuve/accusé. La proposition Sage maître des comptes officiels est à confirmer avant l'activation d'échanges sortants.
- Avialux : archive source autorisée ou accès au dépôt, branche/commit et droits de réutilisation ; le dépôt déjà communiqué n'a pas besoin d'être répété.
- Pour la recette RC27 : plan comptable détaillé validé, états officiels MPI et règles fiscales applicables ; les quatre fichiers TXT déjà intégrés ne sont pas à renvoyer.
- Pour la mise en service : nombre de sociétés et collaborateurs, volumes, infrastructure hybride et responsabilités IT, politique de conservation et objectifs de reprise. Ces informations peuvent être précisées ultérieurement.

Pas de fonctionnalité d'IA à ajouter sans nouvelle décision. Préserver les fonctionnalités existantes et privilégier le renforcement des liens, la traçabilité et la sécurité plutôt que l'accumulation de nouveaux écrans.
