# DIAVIFIN V3.0 — RC27.1 | Accounting Automation — propositions

Version candidate, hors production. Premier lot de RC27, à partir de RC26.2. Les données MPI 2023–2026 et les 10 380 lignes restent inchangées. Aucun transfert Sage, aucune intégration Avialux, aucune IA. L'édition exacte de Sage et les sources Avialux restent à fournir. Sage demeure le registre officiel pendant la transition, à titre d'hypothèse de conception.

## Accès et parcours

- HTML autonome : sélectionner une société et un exercice, Comptabilité générale > Propositions comptables. Huit modèles préparent des lignes à partir des montants documentés et des comptes choisis. Le résultat ouvre la saisie comptable locale ; rien n'est enregistré tant que l'utilisateur n'enregistre pas le brouillon. Ce parcours ne lit pas une facture approuvée, n'est pas une validation serveur et ne conserve pas de preuve source. Les brouillons locaux restent distincts des historiques Sage.
- Serveur : portail collaboratif > dossier > Comptabilité générale > Propositions comptables. Le service utilise le registre canonique pilote et les pièces approuvées existantes (facture, lignes, échéances, règlement déclaré effectif) en MAD. Le compte du tiers doit être cohérent avec son référentiel s'il est paramétré ; le compte banque/caisse doit être renseigné pour un règlement. L'éditeur choisit les comptes du plan de la société, le journal, la période, le numéro d'écriture. Pour une facture, confirmer que tout le HT est imputable sur un seul compte ; les factures hétérogènes nécessitent encore la saisie multiligne. Confirmer l'absence de doublon avec Sage. Le logiciel n'a pas encore accès au registre officiel Sage pour le prouver.
- Prévisualiser les montants calculés et les comptes. La TVA est celle issue des lignes approuvées, non un taux fiscal déduit par DIAVIFIN. Les montants doivent être représentables exactement au centime ; pas d'arrondi implicite d'une source à quatre décimales. Le moteur refuse les comptes non mouvementables ou inactifs et les périodes clôturées. Pour les factures la période est celle de la pièce et la date est celle de la facture ; pour les règlements, date effective de compensation et période ouverte du même exercice source.
- Créer le brouillon après contrôle. Le serveur recalcule la proposition, vérifie la révision, l'empreinte et l'unicité de la source parmi les propositions actives. Une proposition issue d'une source ne peut être modifiée directement : retirer le brouillon puis recréer. Le circuit standard RC22 de soumission, contrôle par un autre utilisateur et approbation reste en place. L'approbation est une comptabilisation du registre pilote, pas Sage. La preuve source est revalidée lors de la soumission, du contrôle et de l'approbation. Après approbation, les lignes et échéances source restent verrouillées. Les contrepassations utilisent le service RC22 ; une source déjà approuvée ne peut pas être régénérée automatiquement après contrepassation.

## Modèles indicatifs

| Modèle | Débit | Crédit |
|---|---|---|
| Facture de vente | Client TTC | Produit HT, TVA facturée si non nulle |
| Facture d'achat | Charge, actif ou stock HT, TVA récupérable si applicable | Fournisseur TTC |
| Avoir client | Produit HT, TVA | Client TTC |
| Avoir fournisseur | Fournisseur TTC | Charge, actif ou stock HT, TVA |
| Encaissement client effectif | Banque ou caisse | Client |
| Décaissement fournisseur effectif | Fournisseur | Banque ou caisse |
| Avance reçue | Banque ou caisse | Avance client |
| Avance versée | Avance fournisseur | Banque ou caisse |

Le modèle ne détermine pas la TVA récupérable ou exigible, le fait générateur, la reconnaissance du chiffre d'affaires, les conditions de l'avance ni le compte définitif. Les restrictions de préfixes sont des garde-fous du sous-périmètre CGNC indicatif et non un plan complet validé. Pas de traitement automatique de chèques non compensés, de retenues, de devises ou de factures à imputation multiple. Vérifier la période fiscale et les opérations mixtes avant toute utilisation réelle.

## Architecture, données et SQL

Nouvelles routes : GET `/api/collab/workspaces/{wid}/accounting-proposals`, POST `.../accounting-proposals/preview`, POST `.../accounting-proposals`. Le serveur lit les données enregistrées via `business_cycle.analyze`, puis utilise la validation et la transaction du journal contrôlé. La preuve `rc27_proposal` est portée par l'enregistrement de l'écriture pilote : identifiant/type de source, comptes, configuration, totaux, empreinte de la source et empreinte de la proposition. Les droits et révisions du registre existant s'appliquent aux créations et transitions. Le contrôle générique protège le marqueur contre sa création manuelle ou modification ; les entrées approuvées restent verrouillées par le workflow. L'empreinte n'est pas une signature ni une preuve contre un administrateur de base de données. Le test de non-duplication porte sur les propositions du dossier, pas l'intégralité des écritures manuelles ou du registre Sage.

Aucune migration SQL supplémentaire dans ce lot. Le pilote conserve 18 tables ; le modèle SQL normalisé RC26.2 conserve ses 145 tables et 713 clés étrangères recensées statiquement. `accounting.business_proposal` (migration 021) existe comme relation cible de brouillon, mais le marqueur pilote RC27.1 n'est pas encore transféré vers cette table. La passerelle de projection RC26 demeure distincte et ne transporte pas la provenance RC27.1 en tant que relation normalisée. Les contrôles des migrations 017–021, la fusion des passerelles, le raccordement des preuves, les workflows paramétrables, la synchronisation Sage, les conflits et accusés de réception doivent être validés avant basculement. PostgreSQL/psql indisponible ici : aucune recette PostgreSQL attestée.

## Recette et suite

- `python tests/test_accounting_proposals_rc271.py` : FastAPI TestClient/SQLite synthétique, ventes, achats, avoirs, règlements, avances, montants explicites, droits, révision, empreinte, double proposition, provenance immuable, blocage source modifiée et approbation indépendante.
- `python tests/smoke_accounting_proposals_rc271.py` : Chromium avec transport vers FastAPI TestClient ; prévisualisation, invalidation en cas de changement, création du brouillon et affichage mobile ; en présence du HTML privé, modèle local d'avance et saisie équilibrée.
- Régressions ciblées réussies : registre RC22, passerelle RC26 sur cible SQLite, import serveur privé, contrôle des relations Sage MPI, navigateur MPI, recette V3.0, contrôles des imports/exports RC10 et réception RC20. Les tests ne valident pas le réseau de production, PostgreSQL, la comptabilité réglementaire, le dimensionnement ou la production.

Étapes suivantes : RC27.2 référentiel CGNC/PCSI versionné et mapping validé, TVA (règles historiques confirmées et contrôles, non déduites automatiquement) ; RC27.3 immobilisations, dotations et régularisations ; RC27.4 clôture, RAN, états de synthèse et rapprochement avec les états officiels Sage. Ces subdivisions sont un séquencement proposé. RC28 intégration Sage/Avialux et cycles métiers ; RC29 Financial Intelligence et exports Excel/CSV ; RC30 architecture hybride, sécurité, charge et réception. DIAVIFIN V3.0 définitive uniquement après validation métier et technique.
