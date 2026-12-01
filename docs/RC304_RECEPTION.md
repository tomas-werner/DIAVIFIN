# DIAVIFIN V3.0 RC30.4 — Dossier de réception générale

**Décision : NO-GO production.** Candidat de recette, pas de déploiement. Les versions historiques sont conservées. Les preuves locales ne valent ni certification comptable, ni validation d'un environnement d'exploitation réel. L'autorisation finale relève de finance, IT et direction.

## 1. Décisions V3.0 et critères de réception

| Décision confirmée | Réalisation dans le candidat | Preuve restante |
|---|---|---|
| Synchroniser Sage et DIAVIFIN | RC11, RC28.1 et RC28.3 : imports, lots neutres, retours attestés, conflits | Édition/version, interface autorisée, identifiant stable et preuve native ; reprise/idempotence sur bac à sable Sage |
| Toutes sociétés et secteurs | Catalogue commun, 20 modules, dossiers et extensions sectorielles | Tests représentatifs de plusieurs secteurs, plan comptable et fiscalité datés par pays et société |
| Workflow par société et opération | RC30.2 : circuits versionnés, trois types d'opérations, seuils MAD | Étapes supplémentaires, délégations, seuils TTC factures, extension aux autres opérations |
| Écritures proposées puis validées | RC22 et RC27 : brouillons, contrôles, propositions et provenance | Validation CGNC/PCSI, transfert normalisé, clôture complète et rapprochement Sage |
| Droits par société, module, action et hiérarchie | Habilitations et circuits du pilote | Audit indépendant, matrice réelle, révocation/filtrage et tests RLS PostgreSQL |
| Architecture hybride | Documentation et recette de déploiement privé | Réseau/TLS réel, dimensionnement, stockage, secours et passerelle près de Sage |
| Aucune IA | Moteurs déterministes, calculs et contrôles documentés | Ne pas ajouter de fonctionnalité IA sans décision nouvelle |
| BI par Excel/CSV | RC18 et RC29.4 : exports, dictionnaire et M | Exécution Power Query/Power BI sur poste autorisé, gouvernance des exports |
| Intégration complète Avialux | Contrat neutre RC28.3 uniquement | Code source autorisé, licence, inventaire et intégration native, tests de fusion |

Le choix de Sage comme registre comptable officiel en transition est une hypothèse de conception, non une autorisation d'écriture. Le nombre de collaborateurs, de sociétés et les objectifs d'exploitation restent à déterminer. Aucun secret à communiquer dans le chat.

## 2. Couverture fonctionnelle du catalogue

Les statuts ci-dessous signifient que le projet contient un parcours ou un moteur local, **pas** que chaque formulaire du module a fait l'objet d'une réception utilisateur. Les références de scripts permettent d'identifier les scénarios représentatifs ; les résultats exécutés sont dans le rapport JSON de cette livraison.

| Module (catalogue) | Preuves locales principales | Écart ou réception à obtenir |
|---|---|---|
| Gestion des sociétés | test_records, test_collaboration, test_read_access_rc6 | Référentiels, groupe et périmètre des droits réels |
| Gestion des groupes | test_review_transactions, test_group_review_rc293, smoke_review | Participations, conversion, minoritaires et éliminations complètes |
| Gestion documentaire | test_document_vault, test_document_review, smoke_vault | Rétention, antivirus, sécurité stockage et accès |
| Collecte des informations | smoke_api, test_document_review, test_io_rc10 | Contrôle d'exhaustivité et documents réels |
| Fiabilisation comptable | test_sage_intake_rc11, test_accounting_ledger_rc22, test_accounting_reference_rc272, test_closing_review_rc274 | Mapping officiel, normalisation, clôture et annexes |
| Rapprochement bancaire | test_bank_transactions, test_business_cycle_rc16, test_business_relations_rc262 | Plafonds et concurrence PG ; cas banque/notaire réels |
| Gestion du BFR | test_financial_server, test_financial_analysis_rc291, test_business_cycle_rc16 | Valider encours, stocks et conventions par secteur |
| Analyse financière | test_financial_engine.js, test_financial_analysis_rc291 | CAF, DSCR, ROIC et états officiels |
| Diagnostic financier | smoke_financial, test_financial_server, test_financial_analysis_rc291 | Référence métier et seuils documentés |
| Analyse stratégique | smoke_studio, smoke_missions | Validation qualitative des matrices et hypothèses |
| Analyse des risques | test_review_transactions, smoke_review | Méthodologies, appétit au risque et responsabilités |
| Juridique et fiscal | test_review_transactions, test_accounting_reference_rc272, smoke_review | Règles à jour, TVA exigible et déclarations officielles |
| Business plan et modèle | test_planning_transactions, test_fpa_review_rc292 | Hypothèses réelles, cohérence du modèle d'affaires |
| Trésorerie et financement | test_financial_automation_rc17, test_fpa_review_rc292 | Prévisions validées, dette et rapprochements |
| Ingénierie financière | test_planning_engine.js, smoke_planning | Conventions et simulations d'investissement validées |
| FP&A et simulations | test_fpa_review_rc292, smoke_fpa_review_rc292 | Rolling forecast complet, modèle intégré détaillé |
| Reporting et BI | test_reporting_transactions, test_bi_portfolio_rc18, test_management_reporting_rc294 | Actualisation Power BI, grain et droits sur diffusion |
| Audit et contrôle interne | test_commissioning_rc20, test_workflow_builder_rc302, test_recovery_drill_rc20 | Audit externe, sécurité, traces, preuve de réception |
| Personnalisation | test_customization_rc9, smoke_customization_rc9 | Gouvernance des paramètres et formation |
| Secteurs et extensions | test_real_estate_rc19, test_cycle_trace_rc282 | Recette MPI réelle, autres secteurs et couverture du mapping |

## 3. Relations SQL et composants

Le modèle normalisé (145 tables, 713 FK déclarées) est séparé du registre pilote (19 tables). La passerelle générale RC21 couvre 19 tables métier et la projection RC26 est distincte ; ni l'une ni l'autre ne prouve la migration complète. L'inventaire RC30.4 est dans `docs/AUDIT_RC304.json` : 19 schémas, 2 369 colonnes, 266 index explicites, 28 vues, 253 triggers déclarés. Le parseur est statique et ne traite pas complètement trois ALTER (activation de sécurité); aucune validation réelle des contraintes RLS, triggers ou transactions PostgreSQL.

Le catalogue présente 115 formulaires et 1 645 champs, 110 formulaires ont une table correspondante. Cinq formulaires locaux (`local.group`, `local.sector`, `local.collaborator`, `local.group_package`, `local.group_elimination`) doivent être réconciliés avec les référentiels et règles de consolidation. Le champ `workflow.task.collaborator_id` est sans colonne normalisée correspondante : définir l'identité utilisateur et l'affectation officielle plutôt que créer une FK arbitraire. 527 FK candidates à une revue d'index (préfixe complet non identifié statiquement), à analyser avec les plans d'exécution. Aucun index à créer en masse sans mesure.

148 définitions de routes, dont 32 UI, 109 collaboration/exploitation protégées par dépendance de contrôle, quatre auxiliaires avec contrôle de profil ; pas de doublon méthode/chemin détecté. Ce contrôle n'est pas un audit de sécurité ni une garantie de chaque autorisation au niveau de la ligne. Les tests de droits exécutent des cas représentatifs.

## 4. Registre des écarts et portes de sortie

Chaque P0 interdit la mise en production globale. P1 doit être fermé pour les fonctionnalités concernées ou explicitement exclu du périmètre par une décision écrite. Le projet V3.0 demandé conserve l'objectif de les compléter. Aucune case ne se valide automatiquement. Voir `docs/RC304_ECARTS.json` pour le registre machine-lisible.

| ID | Priorité | Écart | Responsable proposé | Critère de clôture |
|---|---|---|---|---|
| SQL-01 | P0 | PostgreSQL réel non exécuté | IT/DBA | 11 profils de recette réussis sur PG16 jetable ; RLS, contraintes, concurrence, reprise |
| SQL-02 | P0 | Pilote et modèle normalisé distincts | Architecture/DBA | Mapping intégral, réconciliation des projections, stratégie source maître, tests de bascule/repli |
| SQL-03 | P1 | 5 formulaires locaux et 1 champ sans mapping | Architecture/métiers | Relations explicites, migrations testées, couverture vérifiée |
| SQL-04 | P1 | 527 FK à examiner, 3 ALTER non analysés | DBA | Catalogue réel et plans d'exécution ; validation des index retenus |
| ACC-01 | P0 | Référentiel et balances officielles MPI non validés | Comptabilité | Plan/mapping CGNC/PCSI versionné ; rapprochement sur quatre exercices avec états approuvés |
| ACC-02 | P1 | Clôture, affectation résultat, cessions, ETIC/tableau de financement incomplets | Comptabilité | Scénarios réglementaires rapprochés, validation et clôture réellement contrôlée |
| TAX-01 | P1 | TVA exigible et déclarations complètes | Fiscalité | Règles datées et cas de recette documentés, rapprochement aux déclarations |
| EXT-01 | P0 | Sage natif non connecté | IT/comptabilité | Édition/version, adaptateur autorisé, idempotence, preuve de retour et non-double comptabilisation |
| EXT-02 | P0 | Avialux non fusionné | IT/juridique | Code autorisé, commit/licence, mapping, tests et intégration complète |
| SEC-01 | P0 | Sécurité réseau, isolation et audit indépendant | IT/sécurité | TLS, MFA, ACL, RLS, segmentation, tests de sécurité et révocation |
| WF-01 | P1 | Workflows partiels | Finance/IT | Délégations, seuils factures, étapes additionnelles, tous modules demandés |
| FIN-01 | P1 | Indicateurs et consolidation réglementaire incomplets | Finance | CAF, DSCR, ROIC, titres, minoritaires, marges internes, conversion ; jeux d'essai validés |
| BI-01 | P1 | Power Query/Power BI réel non exécuté | Finance/BI | Import M et contrôles relationnels, actualisation, droits et réconciliation |
| OPS-01 | P0 | Dimensionnement et PRA/PCA réels non validés | IT/direction | Volumes, charge cible, RPO/RTO, rétention, récupération hors site et PostgreSQL |
| UX-01 | P1 | Recette navigateur réseau sur site | IT/utilisateurs | Collaboration réelle sur navigateur autorisé, postes cibles et tests d'acceptation |
| UAT-01 | P0 | Réception métier et décision finale | Finance/IT/direction | Procès-verbal de réception, formation, support, décision Go signée |

## 5. Recette et procédure de mise en service

1. Utiliser uniquement des données fictives ou une copie privée autorisée. Vérifier le manifeste dans une extraction neuve : `python -m tools.verify_release` (archive sans MPI) ou `python -m tools.verify_release --private` (archive confidentielle).
2. Installer les dépendances sur un poste de recette isolé (`INSTALL_LINUX.sh` ou procédure Windows existante), vérifier Node, Tesseract et les langues. Exécuter `python build.py` puis `python run_recipe.py --browser --timeout 120 --report /chemin/prive/recette.json`. Les tests écrivent des captures et peuvent modifier les fichiers de recette : partir d'une copie. Le test Chromium HTTP réel est explicite `--network-browser`. Les tests MPI exigent `--private-mpi`; ne jamais les exécuter dans un CI public.
3. Recette PostgreSQL : suivre `LISEZ_MOI_RC301.md` et `LISEZ_MOI_RC302.md`, installer les prérequis Docker, psql, psycopg, puis `python tools/recipe_postgres_rc301.py --execute --report /chemin/prive/postgres.json`. Le lanceur est synthétique et ne migre pas une base réelle. Examiner chaque échec et les tests spécifiques RLS/concurrence ; ne pas passer en production sur la seule base du rapport.
4. Effectuer un transfert sur copie, comparer les comptages, clés, montants, historiques et états, vérifier séparément les données Sage et les lots non confirmés. Ne jamais traiter les écritures historiques comme des propositions nouvelles.
5. Préparer les jeux d'essai métier, la matrice des droits et les scénarios par rôle. Finance contrôle les calculs, IT les accès, la sécurité, les sauvegardes et la charge ; la direction arbitre les écarts et la réception.
6. Planifier la bascule uniquement après approbation formelle, un exercice de restauration hors site et un plan de repli vérifié. Aucun script RC30.4 n'autorise la mise en production.

## 6. Guide utilisateur synthétique

- HTML autonome : ouvrir `DIAVIFIN.html` (démonstration) ou `DIAVIFIN_MPI.html` (confidentiel) dans un navigateur. Les essais locaux ne remplacent pas le serveur, et les brouillons locaux ne sont pas transmis à Sage.
- Serveur de recette : suivre le guide d'installation, initialiser un administrateur de test et les clés séparées, démarrer sur la boucle locale avec le profil de recette. Accéder au portail Collaboration. Créer un dossier de recette, des comptes nominatifs, les habilitations lecture/écriture et le circuit de validation.
- Parcours comptable : créer référentiels, exercice et période, approuver une pièce fictive, générer une proposition, la contrôler puis l'approuver via un autre utilisateur ; vérifier journal/grand livre/balance et préparer le lot neutre. Ne pas importer ce lot dans Sage sans adaptation et réception.
- Parcours analyste : utiliser une balance source rapprochée et un mapping validé, construire les états analytiques, lancer analyse financière, FP&A et reporting ; conserver les références, les dates, les statuts des sources et les limites des calculs.
- Administrateur : vérifier les accès, les journaux, les états des services et les sauvegardes. Suivre RC30.3 pour la restauration isolée. Aucun stockage public des données MPI.

## 7. Preuves formelles à compléter sur site

| Décision | Nom et fonction | Référence de preuve | Date | Signature |
|---|---|---|---|---|
| Réception comptable | À renseigner | À renseigner | — | — |
| Réception métier | À renseigner | À renseigner | — | — |
| Réception sécurité et infrastructure | À renseigner | À renseigner | — | — |
| Autorisation de production direction | À renseigner | À renseigner | — | — |

En l'absence de ces validations et de résolution des blocages P0 : **NO-GO**.

## 8. Résultat de la recette RC30.4 (30 novembre 2026)

110 scripts exécutés, 109 réussis, un échec, aucun timeout. 108 scripts historiques et fonctionnels (107 réussis) et deux nouveaux tests RC30.4 (tous deux réussis). Le test `smoke_shared_browser.py` a rencontré `net::ERR_BLOCKED_BY_ADMINISTRATOR` lors de la navigation Chromium vers le serveur HTTP local. Le test collaboratif alternatif en processus `smoke_shared_browser_inprocess.py` et le test réel HTTP API `test_server_entrypoint_rc17.py` ont réussi ; la navigation navigateur réseau reste à rejouer sur un poste autorisé. Le test historique `smoke_review.py` (RC1), auparavant interrompu, a réussi. Trois scripts réussis contiennent un saut explicite d'une branche PostgreSQL ; aucune de ces branches n'est comptée comme validation PostgreSQL. La recette PG16 est bloquée : 0/11 profils.

Les quatre extractions Sage ont conservé leurs 10 380 lignes et 109 comptes, et les six fichiers privés sources sont identiques octet pour octet à RC30.3. Les DDL sont inchangés. Aucun envoi Sage, aucune fusion Avialux ni mise en production.
