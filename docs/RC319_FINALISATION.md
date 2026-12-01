# DIAVIFIN V3.0 — Dossier de reception consolide RC31.9

## Décision de réception

Candidat de recette technique consolidé. **NO-GO production** : le taux de réussite des tests locaux n'est pas un taux d'achèvement de l'ERP. L'architecture normalisée n'est pas la source de vérité opérationnelle actuelle ; PostgreSQL réel, intégrations natives et validation métier restent ouverts. Aucune mise en production ni changement de données réelles.

## Périmètre confirmé

- ERP financier, comptable, analytique, administratif, multisociété et multisectoriel. CGNC général proposé par défaut, plans sectoriels et modules métier activés sur décision documentée. MPI est un exemple privé d'essai, pas une contrainte imposée à toutes les sociétés.
- Écritures proposées puis validées, autorisations société/module/action, workflows paramétrables, architecture hybride, échanges Sage et Avialux souhaités, exports Excel/CSV Power BI, sans IA.
- Choix technique proposé pour la transition : conserver le registre pilote comme source applicative jusqu'à une bascule réconciliée et approuvée. Définir conjointement l'autorité comptable et les responsabilités de synchronisation Sage avant tout échange natif. Aucun logiciel déclaré maître définitif sans décision.

## 1. Corrections à terminer dans le code (avant réception)

| Lot | Travaux restants | Critère de clôture | Responsable proposé |
|---|---|---|---|
| A — SQL | Couvrir les relations et lectures restantes, préparer migrations et reprise idempotente, choisir source maître, définir bascule/repli et règles de concurrence | Réconciliation à la ligne et aux totaux, sans pertes ni doublons ; lecture/écriture et contrôle des accès sur PostgreSQL réel | Architecture/DBA |
| B — CGNC et secteurs | Charger plans complets validés, lier classifications et mappings par version ; moteur d'états par modèle applicable, règles sectorielles spécifiques et couverture multi-exercices | Jeux de recette général et secteurs retenus, états comparés et approuvés ; aucune utilisation du PCSI hors choix documenté | Comptabilité/métiers |
| C — Comptabilité/fiscalité | Compléter les cas d’affectation du résultat et de cessions non couverts par RC31.8, états de synthèse réglementaires, ETIC/tableau de financement ; fait générateur TVA, déductibilité, déclarations, contrôles et clôture globale | Scénarios datés et réconciliés, validation comptable/fiscale ; clôture et report à nouveau contrôlés | Comptabilité/fiscalité |
| D — Workflows et sécurité | Étendre les circuits aux opérations restantes ; seuils TTC factures et étapes supplémentaires (délégations temporaires livrées sur trois circuits, extension à valider) ; audit de sécurité indépendant et correction des défauts | Tests de refus, séparation des responsabilités, révocation, délégation et isolation intersociété ; validation sécurité | Finance/IT |
| E — Analyse/BI | CAF/DSCR/ROIC avec sources, consolidation réglementaire (titres, minoritaires, marges internes, devises), rolling forecast ; validation des exports M dans Power Query/Power BI | Jeux métiers approuvés, calculs reproductibles et rapprochement des exports | Finance/BI |
| F — Intégrations | Adaptateur Sage natif et intégration Avialux selon interfaces et droits réels (réception neutre par lots atomiques et contrôle des reprises livrés en RC31.5) | Tests sandbox, réconciliation des retours, idempotence, gestion conflits, aucune double comptabilisation | IT/comptabilité |

## 2. Conditions externes indispensables

| Condition | Donnée ou action attendue | Décision d'acceptation |
|---|---|---|
| PostgreSQL | Poste/VM de recette isolé, Docker local, psql, psycopg, Node et droits de recette | 20/20 profils réels, contraintes et RLS, revue des index avec EXPLAIN, test de bascule/repli |
| Référentiels | Sources comptables officielles et plans validés par les responsables des sociétés ; balances et états approuvés des dossiers tests | Validation CGNC et plans sectoriels, rapprochement des exercices, aucun taux ou mapping supposé |
| Sage | Édition/version exacte, interfaces d'échange et droit d'accès ; environnement de test, pas de mot de passe en conversation | Adaptateur natif validé et système maître défini |
| Avialux | Sources autorisées, commit ou version, licence, documentation et accès de recette | Intégration fonctionnelle complète et tests de non-régression |
| Infrastructure | Nombre de sociétés, collaborateurs simultanés, volumétrie, réseau, hébergement, règles de sécurité et continuité | TLS, MFA, segmentation, restauration hors site, RPO/RTO, rétention, capacité validée |
| Réception | Référents Finance/IT/direction, jeux d'essai représentatifs, utilisateurs et poste cible | PV signé, formation et support, décision GO après traitement des blocages |

## 3. Ordre de finalisation recommandé

1. Figer les exigences et le périmètre général/sectoriel, compléter les référentiels avec les métiers. Conserver une base de test fictive indépendante de MPI.
2. Installer PostgreSQL de recette et exécuter le lanceur. Corriger chaque échec réel avant migration ; comparer les plans de requêtes et valider les index nécessaires. Étendre les lecteurs/écritures normalisés, prévoir la bascule avec sauvegarde vérifiée et retour arrière.
3. Valider les traitements comptables, fiscaux, de consolidation et workflows par société et exercice. Tester les secteurs représentatifs séparément. Tout état non validé reste indicatif.
4. Effectuer les intégrations Sage et Avialux sur environnements autorisés. Définir les responsabilités par type de données, contrôler doublons, conflits et retours. Valider Power BI Desktop sur les exports, sans publier de données privées.
5. Recetter l'infrastructure cible et la sécurité : réseau, accès, charge, sauvegardes chiffrées, restauration isolée et hors site, supervision. Aucun accès public direct à la base.
6. Réception métier et déploiement : dossiers de recette, PV, formation, procédures d'exploitation, support et décision écrite de mise en service. Une version officielle V3.0 ne doit être publiée qu'après cette décision.

## 4. Vérifications disponibles dans la livraison

- 84 scripts locaux réussis sur 84 exécutés (74 serveur/JavaScript/données privées et 10 parcours navigateur ciblés). Cinq branches PostgreSQL explicitement non exécutées. Les autres anciens parcours navigateur ne sont pas tous rejoués ; réseau réel à recetter.
- 115/115 formulaires ont une cible SQL déclarée, pas une migration complète. 147 tables normalisées, 717 clés étrangères, 19 tables pilote. 158 routes inventoriées, 33 routes UI, 59 vérifications JavaScript, 58 fichiers Python, zéro erreur structurelle détectée dans le périmètre statique.
- 17 profils PostgreSQL prévus, aucun exécuté réellement ici. L'audit statique ne prouve ni l'exécution des migrations ni la sécurité de production.
- Le registre détaillé `RC316_ECARTS.json` conserve les 16 écarts (8 P0, 8 P1), leurs critères et responsables proposés. Aucun écart n'est fermé sans preuve métier/technique suffisante.

## 5. Règle de mise en production

**NO-GO** tant que les P0 ne sont pas tous clôturés avec preuve, que les P1 nécessaires au périmètre contractuel ne sont pas validés, ou que la décision de réception n'est pas signée. Les limites des modules spécialisés, de l'architecture et des données doivent être visibles et acceptées. Le dossier MPI reste strictement confidentiel. Ne jamais utiliser un environnement de recette pour envoyer des écritures réelles.

## Incrément RC31.5

Réception neutre par lots, précontrôle, identités stables et anti-doublon inspirés de projets GitHub documentés, sans copie de code tiers. Les connecteurs natifs ne sont pas livrés. Les 16 écarts restent ouverts ; consulter `RC315_ECARTS.json` et la recette RC31.5.

## Incrément RC31.6 et procédure de bascule

- Le lanceur PostgreSQL normalise les noms de bases des profils et inclut la migration 022 dans le profil normalized. Tous les profils restent à exécuter.
- Procédure de recette : 1) vérifier les empreintes de l'archive ; 2) exécuter les tests locaux ; 3) exécuter les 17 profils PostgreSQL jetables ; 4) effectuer une restauration de contrôle ; 5) arrêter les services de la recette, produire une copie source vérifiée, transférer vers une cible pilote vide ; 6) comparer indépendamment les 19 tables avec `backend.pilot_reconciliation` avant d'ouvrir la cible ; 7) tester les connexions neuves, permissions, concurrence et restauration. La procédure ne bascule pas l'application et ne migre pas le modèle normalisé.
- Conditions de bascule réelle à concevoir et valider sur l'infrastructure cible : fenêtre d'arrêt, preuve de sauvegarde récupérable, inventaire de toutes les écritures et opérations en cours, réconciliation normalisée complète et essais d'acceptation. Conserver la source intacte et en lecture seule pendant la décision. Ne pas autoriser des écritures simultanées dans deux systèmes maîtres. Un retour arrière après des écritures nouvelles requiert leur réconciliation et leur reprise approuvée ; ne pas simplement écraser les données nouvelles par l'ancienne sauvegarde.
- Aucun PV de réception n'est signé par ce logiciel. IT/DBA vérifie le rapport PostgreSQL, Finance valide les référentiels et états, Sécurité valide le réseau et les droits, Direction approuve le périmètre et le passage en production. La documentation et les preuves locales sont livrées ; le statut reste NO-GO.

## Incrément RC31.7 — Réception du contrôle TVA documentaire

Le lot C progresse : rapprochement entre factures/avoirs documentaires et journal contrôlé, avec comptes explicitement choisis, règle datée, provenance RC27.1, contrepassations, mouvements manuels, révision et empreinte. Export réévalué côté serveur. Les six pièces et montants 180 MAD / 100 MAD sont fictifs. Aucun calcul de TVA exigible ou déductible, ni déclaration, ni écriture automatique. Les à-nouveaux et historiques restent exclus avec réserve. Validation fiscale et autres traitements du lot C restent ouverts.

Recette RC31.7 : 26/26 scripts ciblés, dont 5 navigateurs, une branche PostgreSQL non exécutée. 160 routes (33 interfaces), 59 fichiers Python et 59 contrôles JavaScript ; architecture physique inchangée. Le profil vat-review est ajouté : 0/18 profils PostgreSQL réels. Les résultats RC31.6 ci-dessus sont historiques ; les rapports RC31.7 constituent la nouvelle preuve ciblée. Les 16 écarts demeurent ouverts. Prochaine priorité proposée dans le code : affectation du résultat et cessions documentées, puis règles d'exigibilité et de déduction sur cas métiers validés.

Les prérequis externes PostgreSQL, Sage, Avialux, référentiels officiels, sécurité, infrastructure et réception métier ne peuvent pas être levés par l'archivage du projet. NO-GO production.

## Incrément RC31.8 — Opérations de fin d'exercice

Affectation intégrale du résultat N-1 sur RAN approuvé et balance scellée ; sorties totales documentées avec acquisition dans l'exercice et amortissements mensuels approuvés. Pas de calcul légal automatique de dividendes ou de réserve ; pas de vente ni TVA de cession. Les cas complexes restent manuels. Recette ciblée 25/25 (21 serveur, 4 navigateur), une branche PostgreSQL non exécutée. 0/20 profils PostgreSQL réels. 164 routes, 34 pages, 60 fichiers Python et 60 contrôles JavaScript. Les rapports RC31.8 remplacent les résultats historiques pour ce périmètre ciblé.

## Ordre opérationnel des étapes restantes

| Étape | Travaux et preuve exigée | Condition |
|---|---|---|
| 1 — Socle PostgreSQL | Exécuter les 20 profils sur base jetable, corriger échecs, RLS et contraintes, analyser EXPLAIN et les index | VM de recette équipée |
| 2 — Bascule SQL | Compléter lecteurs, écritures et relations métier, rapprocher intégralement les 19 tables pilote et les projections normalisées, simuler bascule/repli | PostgreSQL validé, règle source maître approuvée |
| 3 — Comptabilité/fiscalité | Plan CGNC exhaustif, mappings et extensions sectorielles documentés ; TVA exigible/déductibilité, autres cas de cession/affectation, ETIC, tableau de financement et clôture globale ; comparer aux états approuvés | Référents comptables, jeux métiers, sources datées |
| 4 — Finance et BI | CAF/DSCR/ROIC documentés, consolidation complète et validation Power BI/Power Query | Périmètres et sources métier |
| 5 — Droits et processus | Étendre les workflows et seuils ; audit sécurité indépendant, tests d'isolation et des habilitations | Organigramme, profils et responsables |
| 6 — Intégrations | Sage et Avialux natifs, synchronisation idempotente et réconciliation aller-retour | Version Sage, accès de recette, licence et source Avialux autorisés |
| 7 — Infrastructure | Déployer sur environnement cible sécurisé, tester capacité, PCA/PRA, sauvegarde hors site, restauration et réseau | Volumétrie, nombre de sociétés et utilisateurs, RPO/RTO validés |
| 8 — Réception | Recette métier représentative, formation, PV, autorisation écrite et déploiement contrôlé | Preuves des P0 et P1 requis validées |

Les étapes 3 à 6 peuvent avancer en parallèle avec les étapes SQL sur des jeux isolés. Priorité P0 : rendre PostgreSQL réellement testable ; tant que cette condition externe manque, la base normalisée n'est pas validée. Les 16 écarts restent ouverts ; consulter `RC318_ECARTS.json`. Aucun GO production.

## Incrément RC31.9 — Simulation TVA et recette automatique

La feuille de route initiale est réordonnée pour traiter le moteur fiscal déjà présent dans la branche RC31.9. La simulation reste partielle : ventes ordinaires sur encaissements ou débits documentés ; achats par virement rapproché et fraction admise déclarée. Aucun solde fiscal, aucune déclaration, aucune écriture automatique. Les autres cas et les obligations réglementaires restent ouverts.

Recette locale de cette livraison : **91 scripts achevés et réussis** (78 serveur/JS/données, 13 navigateur), un ancien parcours navigateur interrompu et 38 non rejoués sur les 130 scripts locaux planifiés. Cinq branches PostgreSQL explicitement non exécutées. Recette réelle : **0/21 profils**. L'audit statique est réussi dans son périmètre. La tentative de téléchargement de dépendances PostgreSQL a été bloquée par la résolution DNS.

Le lanceur unique `python -m tools.reception_v3 --execute --report ../reception_v3.json` permet de rejouer automatiquement les contrôles en copie isolée après vérification des empreintes. Il ne fait pas évoluer le code automatiquement, n'installe pas PostgreSQL et ne déploie rien en production. Voir le guide RC31.9.

## Reste à faire jusqu'à la V3.0 officielle

| Lot | Critère de réception | Blocage actuel |
|---|---|---|
| SQL | 21 profils PostgreSQL réels, contraintes/RLS, reprise et réconciliation, extension du modèle normalisé, bascule/repli | Poste équipé, développement de la bascule encore incomplet |
| Comptabilité | Plans CGNC exhaustifs et référentiels sectoriels, affectations/cessions complexes, clôture réglementaire, ETIC et tableau de financement, états rapprochés | Sources validées et travaux métiers restants |
| Fiscalité | TVA exigible et déductibilité complètes, IS et déclaration documentée, cas représentatifs | Règles officielles validées, moteur partiel |
| Finance | CAF, DSCR, ROIC, consolidation réglementaire et BI | Ventilations et recettes métiers, Power BI Desktop |
| Intégrations | Sage et Avialux natifs testés en recette | Édition Sage, accès et sources autorisées |
| Sécurité et workflows | Tous les circuits, audit indépendant, isolation et habilitations | Organigramme, sécurité et tests réels |
| Infrastructure | Charge, réseau, TLS/MFA, sauvegardes hors site et reprise | Infrastructure cible et volumétrie |
| Réception | Recette utilisateurs, formation, PV et autorisation formelle | Référents et validation direction |

**Aucun passage automatique en production.** Les 16 écarts du registre RC319 restent ouverts. Les étapes peuvent être préparées en parallèle ; une nouvelle archive ne ferme aucun écart à elle seule.
