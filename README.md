# DIAVIFIN V5.1

Application financière multisociété pour le suivi des dossiers, la comptabilité, les budgets et le reporting. Elle associe une interface Web à un serveur Python FastAPI. Le client Windows utilise ce même serveur.

**État au 23 décembre 2026 — recette sur données fictives.** Le registre pilote conserve les décisions budgétaires. La mise en service avec des données réelles reste à autoriser. La priorité métier pendant la conception est la **budgétisation**.

[Installation locale](#installation-locale) · [Dossier](#dossier-et-habilitations) · [Sage](#rapprochement-sage) · [Budget](#contrôles-mensuels) · [Clôture](#clôture-du-projet) · [Architecture](#architecture-et-responsabilités) · [Tests et livraison](#tests-et-livraison) · [Exploitation](#https-prive) · [Historique](#historique-et-références)

## Installation locale

Prévoir Python 3.11 ou 3.12 avec `venv` et **Node.js 22.x** dans le chemin de commande. Le contrôle de démarrage vérifie cette version majeure. Pour les documents numérisés, installer Tesseract avec les langues requises (français, anglais, arabe). Les moteurs JavaScript du projet fonctionnent sans installation npm.

### Linux

Depuis la racine d’une copie neuve, sur un poste privé, lancer les commandes suivantes. La deuxième crée le premier administrateur par saisie interactive. L’omettre si le compte existe déjà.

```bash
bash INSTALL_LINUX.sh local
.venv/bin/python -m backend.cloud_cli collaboration init-admin --login admin --name "Administrateur DIAVIFIN"
bash START_LINUX.sh
```

Ouvrir [le poste de travail local](http://127.0.0.1:8080/collaboration) sur la même machine. Le port est configurable. Arrêter le processus avec Ctrl+C. Pour les commandes Python du guide, activer ensuite l’environnement dans le terminal utilisé avec `source .venv/bin/activate`.

### Windows

Lancer `INSTALL_WINDOWS.bat`, puis `INIT_ADMIN_WINDOWS.bat` uniquement à la première installation et `START_WINDOWS.bat`. La fenêtre du serveur doit rester ouverte. C’est le mode local. Pour le client de bureau connecté à un serveur privé, voir [Windows et distribution](#windows-et-distribution).

### Configuration et dépannage

- L’installation initialise `.env` depuis [le modèle local](.env.example) sans remplacer un fichier existant. `bash CONFIGURE_LINUX.sh local` ou `CONFIGURE_WINDOWS.bat` permet de le créer séparément. Le mode local utilise SQLite et écoute sur la boucle locale.
- Avant un nouvel essai, exécuter `python -m backend.preflight --require-runtime` puis `python -m backend.cloud_start --check`. Contrôler le profil, la version de Node, les dépendances, les clés et l’état du coffre. Un refus de démarrage impose de corriger la configuration. Ne pas exposer le port au réseau.
- Pour un coffre **neuf**, initialiser séparément la clé documentaire avec `python -m backend.cloud_cli archive_key` et celle des sauvegardes avec `python -m backend.cloud_cli encrypted_backup init-key`. Sauvegarder ces clés hors du dépôt et séparément des archives. Si un dossier existe, retrouver ses clés d’origine avant toute reprise.
- Enrôler les utilisateurs avec `python -m backend.cloud_cli mfa enroll` et configurer leurs politiques de lecture et d’écriture avant de les rendre obligatoires. Tester les refus avec un compte extérieur à la société. Garder hors de Git les secrets, fichiers `.env` actifs, bases, exports, journaux nominatifs et pièces réelles.

## Dossier et habilitations

Dans **Matrice unifiée des habilitations**, sélectionner le dossier et le collaborateur. Ouvrir **Droits enregistrés** et rechercher un formulaire par nom ou code. La lecture affichée tient compte des politiques sauvegardées. La création et la modification en grille restent soumises aux contrôles des fiches. Pour le budget, le contrôle du circuit exige trois intervenants habilités et distincts, y compris les titulaires des délégations. Les contrôles propres à chaque opération restent obligatoires.

1. Ouvrir un dossier autorisé, choisir la société et l’exercice, puis le **Centre des formulaires**. Les dossiers permanents sont indépendants de l’exercice. Une fiche archivée sort du décompte actif et reste dans l’historique.
2. Filtrer les fiches actives, vides ou en attente. Un décompte indique une présence. La validation métier exige un contrôle séparé. Pour enregistrer, conserver l’identifiant et la révision. Le serveur fixe l’auteur d’après la session. Si un lot est rejeté, relire la version courante avant de le soumettre à nouveau.
3. Dans **Contrôler la reprise du dossier**, lancer les contrôles sur tous les exercices. Examiner les anomalies par formulaire, exporter les résultats et relancer après correction. Un changement de révision exige un nouveau contrôle. L’API `POST /api/collab/workspaces/{wid}/form-center/review` exige `expected_revision`, puis `expected_digest` pour la pagination et les exports.
4. Dans **Équipe**, choisir le français, l’anglais ou l’arabe. Sur mobile, vérifier le responsable, la date et l’action sur chaque fiche. Le sens de lecture s’adapte à la langue. Les textes saisis conservent leur langue d’origine.

La [cartographie des formulaires](docs/v5_rc06_1/CARTOGRAPHIE.html) et le [catalogue](frontend/catalog.json) aident à retrouver les 115 formulaires et 1 645 champs. Huit contrats historiques restent protégés en écriture générique.

<details>
<summary>Formulaires protégés et identité des tâches</summary>

`local.group`, `local.sector`, `local.collaborator`, `workflow.mission`, `workflow.work_log`, `reporting.dashboard_template`, `local.group_package` et `local.group_elimination`. Leur lecture ne crée aucun droit d’écriture.

Dans `workflow.task`, réserver `assigned_to` au serveur. Un `collaborator_id` est une référence locale. Vérifier séparément le compte actif, la société et l’exercice. Distinguer `status` (`open`, `in_progress`, `done`, `cancelled`) de `validation_status` et du cycle des tâches d’équipe. La saisie du pilote et la projection relationnelle refusent les états inconnus. Un état absent ou vide utilise le défaut `open` sans réécrire les versions historiques. Voir [le ticket sur les affectations](https://github.com/tomas-werner/DIAVIFIN/issues/3).

</details>

## Rapprochement Sage

**Avant l’import**, choisir le dossier, la période cumulée depuis l’ouverture, la devise et le plan de comptes. Pour le profil MPI, traiter les comptes généraux et les tiers comme des **textes de dix chiffres**. Conserver les zéros initiaux. Documenter les exceptions sans renuméroter automatiquement les données antérieures.

Dans `operations.party`, préciser le nom, les indicateurs client et fournisseur et le collectif principal. Le parcours reconnaît notamment `3421` et `4421` côté client, `4411` et `3411` côté fournisseur. Vérifier le rôle du tiers et les correspondances avant enregistrement.

Dans le **Centre d’intégration Sage**, utiliser une extraction indépendante pour vérifier le journal importé. Deux formats sont disponibles.

- **Balance CSV** en UTF-8 avec séparateur point-virgule. Les six montants sont obligatoires et non négatifs. Pour chaque solde net, un seul côté peut être non nul. Exemple fictif équilibré en MAD

```csv
compte;ouverture_debit;ouverture_credit;mouvement_debit;mouvement_credit;cloture_debit;cloture_credit
3421000000;0;0;1234,56;0;1234,56;0
7111000000;0;0;0;1234,56;0;1234,56
```

- **Journal Sage i7 tabulé** sans en-tête, en CP850, Windows 1252 ou UTF-8. Utiliser dans l’ordre le compte général, la date JJMMAA, le journal, la pièce, le libellé, le lettrage, le débit, le crédit et le solde cumulé. Indiquer le code des à-nouveaux de la source.

Rapprocher ouverture, mouvements et clôture par compte, puis les pièces par date, journal, numéro, compte, nature d’ouverture, montants et nombre d’occurrences. Vérifier les lignes sans pièce, les doublons, les écritures en attente et les correspondances ambiguës. Garder l’empreinte de la source et exporter les écarts. La comparaison est en lecture seule. La liaison native aller-retour avec Sage reste à qualifier sur une installation de test.

### Centralisations et pièces à justifier

Dans **Intégration comptable contrôlée**, lancer l’aperçu et ouvrir les contrôles mensuels par journal. Pour une source MAD lisible et sans blocage, DIAVIFIN reconnaît le libellé de [centralisation de fin de mois de Sage](https://fr-kb.sage.com/portal/app/portlets/results/viewdocument.jsp?solutionid=220125200004187#page=533) sur un seul compte 5141… ou 5161…, à la date de fin du mois couvert. Il exige au plus une ligne sans pièce par sens, sans lettrage, et contrôle séparément les débits et les crédits du détail contre les montants opposés de la centralisation. Un simple solde net ne suffit pas.

- Dans le ZIP, commencer par `Controles.csv`, puis `A_verifier.csv`. Les paires suggérées ont des écarts opposés uniques à date et journal identiques. Vérifier les références sur justificatif. Pour les groupes à compte unique, rapprocher le tiers, le motif et le lettrage.
- `Centralisations.csv` détaille les deux égalités. Les alertes brutes restent dans `Groupes.csv` et `Lignes.csv`. L’option confidentielle `Grand_livre.csv` restitue chaque ligne lisible une fois avec son numéro source, sa date et sa référence, même vide. Garder les codes en texte et les fichiers hors du dépôt.
- La balance suit ses contrôles habituels. Une centralisation reconnue ne fournit aucune contrepartie individuelle. Pour créer des brouillons, obtenir de Sage un export avec contrepartie par opération et relancer la prévisualisation. Ne pas redistribuer les montants mensuels.

### Suivi du lettrage

L’historique des imports présente, pour chaque nouveau reçu, le nombre de lignes à justifier au moment de l’import et leur répartition avec ou sans code de lettrage. Le reçu JSON et la table `Synthese.csv` du diagnostic reprennent ces compteurs. « Non disponible » désigne un ancien reçu sans ce contrôle. Un code de lettrage ne prouve ni l’identité du tiers ni la validité de la pièce. Conserver le fichier source et le diagnostic en privé pour le contrôle manuel ultérieur.

Pour les nouveaux reçus, si seul le lettrage change dans un même exercice, le serveur refuse de recréer la balance et les écritures. Il compare les lignes, y compris les occurrences, les libellés, les montants et les références. La reprise détaillée d’une balance exige toujours le fichier d’origine. Lors d’une comparaison de cumuls, les groupes dont seul le lettrage diffère sont signalés et la reprise reste suspendue. Les reçus antérieurs gardent leurs contrôles d’origine.

## Contrôles mensuels

1. Dans **Validation des versions budgétaires**, choisir un scénario et charger l’aperçu. Vérifier les comptes de classes 6 et 7, le projet, le centre de coûts et la période. Lors d’un import Excel, fournir les montants explicites de la feuille `Budget`, sans formule dans les cellules d’entrée. Le montant signé est le débit moins le crédit.
2. Ouvrir **Contrôle mensuel par poste**. Une valeur absente est représentée par un tiret. Un zéro est une valeur saisie. Examiner les mois manquants, les doublons et les totaux annuels. Le classeur et le ZIP CSV comprennent aussi les postes masqués par le filtre.
3. Dans le profil de comparaison PostgreSQL, rapprocher les lignes du scénario. Un centime ou un axe analytique différent exige une vérification. Corriger la source avant de régénérer le rapport. Conserver les écritures Sage d’origine et la justification des ventilations.
4. Faire soumettre le budget par le préparateur, contrôler par le responsable et approuver par la direction. Les trois intervenants doivent être distincts et habilités. Une référence modifiée impose le retour et une nouvelle soumission. Conserver le justificatif JSON et le classeur historique avec sa feuille **Circuit**.
5. Pour une révision, ouvrir un nouveau brouillon. Comparer les versions et vérifier que le reçu de la version approuvée reste identique. Pour le réalisé et les prévisions, documenter la date d’arrêté, le sens de l’écart et les hypothèses.
6. Dans Power Query, importer en UTF-8 avec le séparateur point-virgule, désactiver le typage automatique et conserver les codes en texte. Repérer les mois de forme `m_2027_01` et contrôler les totaux après actualisation. Tester le périmètre de lecture du compte BI.

<details>
<summary>Recette budgétaire MPI · 18 contrôles à documenter</summary>

À exécuter sur un jeu autorisé. Pour chaque cas, consigner le résultat attendu, le résultat observé, la version, le responsable, la preuve privée et l’éventuel ticket d’écart. Aucune case ne se valide automatiquement.

| Cas | Opération | Critère de réussite |
|---|---|---|
| B01 | Import plan général/tiers | Codes texte exacts, rejets documentés, correspondances validées |
| B02 | Import journal/rapprochement | Totaux par période, compte, projet et centre égaux à Sage. Écart inexpliqué nul |
| B03 | Création budget mensuel | Grain unique, somme annuelle exacte, montants absents distincts du zéro |
| B04 | Réalisé/forecast | Réalisé contrôlé jusqu'à l'arrêté. Prévision après arrêté, écart signé et comparabilité |
| B05 | Révision indépendante | Ancienne version inchangée, nouveau brouillon, aucun transfert d'approbation |
| B06 | Marchés/décomptes | Quantités, prix, révisions, avances, retenues et justificatifs rapprochés |
| B07 | Engagements | Affectations exclusives. Réalisé net, reste et dépassements réconciliés. Hypothèses documentées |
| B08 | Coût analytique | Conservation des charges réparties, clés justifiées, stocks/CAPEX séparés |
| B09 | Coût à terminaison | Historique, acquisitions, reste à faire et budget de vie justifiés sans recouvrement. Marge HT conditionnelle |
| B10 | Trésorerie | Solde initial rapproché aux banques, échéances et paiements vérifiés, flux internes exclus, besoins calculés |
| B11 | Excel/BI | Totaux identiques au rapport. Codes texte, valeurs nulles et signes, import Power Query privé |
| B12 | Soumission | Scénario et toutes les lignes passent ensemble au statut soumis. Aucun changement financier dans la transition |
| B13 | Contrôle indépendant | Préparateur refusé comme contrôleur. Direction non habilitée au contrôle refusée |
| B14 | Retour et référence modifiée | Refus d'approbation si référence changée. Retour puis nouvelle soumission |
| B15 | Approbation et verrouillage | Direction distincte. Modifications des montants et nouvelles lignes refusées |
| B16 | Justificatif et traçabilité | Trois événements, acteurs distincts, mêmes empreintes et lignes. Export historique stable après révision |
| B17 | Documents | Dépôt chiffré, visibilité, retrait, sauvegarde et restauration Cloudinary effectivement vérifiée |
| B18 | Habilitations et isolation | Lecteur sans écriture, autre société sans accès, révocation contrôlée |

</details>

## Clôture du projet

Le dernier point de comparaison avant la réorganisation du serveur est [df58c575](https://github.com/tomas-werner/DIAVIFIN/commit/df58c575211f53d522ce4aacd2af95d954f7f907). Sur cette version, [la réception technique](https://github.com/tomas-werner/DIAVIFIN/actions/runs/51002182658) a abouti avec 266 scripts locaux, 115 parcours navigateur et 60 profils PostgreSQL 16. Le rapport recense 16 vérifications externes à examiner séparément. Chaque nouvelle version nécessite ses propres [résultats GitHub Actions](https://github.com/tomas-werner/DIAVIFIN/actions).

### Contrôles de livraison V5.1

- **Intégrité.** Après `python -m tools.prepare_public_recipe`, exécuter `python -m tools.candidate_integrity`. Le [différentiel V5.1](docs/patrimoine/V51_delta.json) répertorie les documents regroupés dans ce guide et fixe les empreintes des fichiers Alpha modifiés. Les autres fichiers Alpha gardent leur empreinte d’origine. Toute révision de ce différentiel exige une revue. Le manifeste du ZIP couvre les ajouts. La recette privée exige aussi le classeur historique d’origine.
- **SQL.** Les [33 révisions ordonnées](database/v51_revisions.json) lient chaque source à sa précédente. Le générateur cumulatif vérifie cette chaîne sur le commit demandé avant de produire le SQL de recette. Ne pas rejouer ce script d’installation sur une base remplie. Tester toute future migration incrémentale et son retour arrière sur une copie.
- **Équipe.** Dans « Tâches du dossier », le contrôleur affecte une tâche brouillon à un membre habilité. Le responsable la démarre et la termine. Un conflit impose une actualisation. L’API `POST /api/collab/workspaces/{wid}/team/workflow` accepte aussi l’annulation par le contrôleur. Le serveur conserve l’identifiant pilote séparément de `assigned_to`. La répétition SQL exige un lien explicite vers le collaborateur et un compte cible actif habilité sur la société. Elle relit les affectations puis annule la transaction. Toute identité non résolue reste à traiter.
- **Sage.** Pour les nouveaux reçus, une deuxième empreinte compare les lignes décodées du même exercice, avec leurs occurrences et leurs codes texte. Un export équivalent réencodé est refusé. Pour reprendre en détail une balance déjà importée, fournir le fichier original. Les anciens reçus gardent le contrôle par empreinte du fichier.
- **Engagements.** Le serveur compare le réalisé de classe 6 et les restes à reconnaître au budget du projet sur l’horizon sélectionné. `DIAVIFIN_BUDGET_WARNING_PERCENT` règle l’avertissement de 1 à 100 % (100 par défaut). `DIAVIFIN_BUDGET_LIMIT_MODE=warn` conserve le brouillon. Avec `block`, un dépassement ou des données incomplètes empêchent d’enregistrer le rapprochement. L’aperçu reste accessible. Ce paramètre ne bloque ni la saisie comptable ni un paiement. Un changement de politique exige un nouveau calcul.
- **Base vierge.** Générer hors ligne le plan avec `python -m tools.prepare_production_registry --database diavifin_live --runtime-role diavifin_app --loader-role diavifin_loader`. Choisir des noms dédiés, relire le SQL puis exécuter la transaction complète en tant que propriétaire de la nouvelle base PostgreSQL 18. Le plan refuse les bases de recette, les objets préexistants et les profils déjà utilisés. Il installe uniquement le registre applicatif à 19 tables et deux profils `NOLOGIN`. Aucun utilisateur, mot de passe, dossier ou événement financier n’est créé.
- **Séparation des droits.** Réserver le profil de chargement à la reprise hors ligne. Affecter à chaque identité dédiée un seul profil avec `WITH INHERIT TRUE, SET FALSE`, sans droit d’administration. Après la reprise, retirer l’accès de chargement. Vérifier les droits effectifs sur les autres bases de la branche avant d’activer des connexions. Le service peut ajouter et consulter les versions du circuit, sans les modifier ni les supprimer. Le compte BI doit rester séparé du registre privé.
- **Profil serveur.** Sur le poste privé, définir les trois exigences MFA, lecture et écriture à 1, désactiver les options de recette et fournir par gestionnaire de secrets `DIAVIFIN_AUDIT_SERVICE_URL` avec un compte de service PostgreSQL 18 sur connexion directe, `sslmode=verify-full` et `channel_binding=require`. La commande `python -m backend.production_check` contrôle la configuration hors ligne. Ajouter `--connect` pour examiner en lecture seule le schéma pilote préinstallé, les droits de table et de colonne, les délégations, les comptes actifs et le circuit budgétaire. Une base vide échoue au contrôle des comptes. Vérifier séparément le HTTPS, l’enrôlement MFA, les restaurations et les accès réels. Cette commande ne démarre aucun service.
- **Réception.** Le rapport consolidé contient `budget_synthetic_evidence` pour B01 à B18. Les résultats techniques restent distincts des signatures MPI. Le test du coffre emploie un miroir simulé. Le test de charge local mesure les écritures concurrentes et vérifie aussi le refus de sept collisions sur huit. Les essais PostgreSQL restaurent deux sociétés et vérifient le retrait des droits d’un lecteur en session.

Références de conception · [Affectations Frappe](https://github.com/frappe/frappe/blob/develop/frappe/desk/form/assign_to.py) · [Budgets ERPNext](https://github.com/frappe/erpnext/blob/develop/erpnext/accounts/doctype/budget/budget.py) · [Révisions Alembic](https://alembic.sqlalchemy.org/en/latest/tutorial.html) · [Droits PostgreSQL](https://www.postgresql.org/docs/18/functions-info.html).

### Plan de travail par dépendance

**Premier dossier à traiter** — choisir une société fictive, un exercice, un projet et un mois déjà arrêté dans la source de comparaison. Préparer deux sociétés de test, trois acteurs budgétaires distincts et un lecteur. Conserver un jeu de référence immuable pour rejouer exactement le même cas après chaque modification.

| Ordre | Responsable proposé et points couverts | Travail à réaliser | Condition pour passer à la suite |
|---|---|---|---|
| A · Accès et données | Développement et IT · 1, 2, 9 | Traiter [les affectations](https://github.com/tomas-werner/DIAVIFIN/issues/3) et [les droits](https://github.com/tomas-werner/DIAVIFIN/issues/4). Désigner la source de chaque opération. Identifier les fiches en lecture seule et les huit contrats protégés. | Pour chacun des 115 formulaires, consigner le rôle, la société, la lecture, les écritures prévues et les refus. Vérifier les accès croisés et révoqués sur une copie isolée. |
| B · Reprise et Sage | Développement, IT et comptabilité · 3, 4, 5 | Rejouer la migration, contrôler les pièces, les tiers et les axes. Tester un second import puis une reprise après interruption. Traiter le [rapprochement historique](https://github.com/tomas-werner/DIAVIFIN/issues/2). | Aucun écart inexpliqué sur les soldes, montants et pièces. Aucun doublon après relance. Restaurer la base et le coffre sur une cible vierge. |
| C · Budget | Analyste, responsable et direction · 7 | Reprendre le mois témoin. Exécuter [B01 à B18](#contrôles-mensuels) sur un dossier autorisé, puis comparer la version approuvée avec sa révision. | Dix-huit résultats documentés, anomalies traitées, justificatif historique inchangé et procès-verbal budgétaire. La validation métier pendant la conception se limite à cette étape. |
| D · Autres parcours | Finance, utilisateurs et développement · 6, 8, 10, 11 | En fin de conception, comparer les calculs aux cas de référence par exercice et régime. Vérifier les exports, les trois langues, le mobile, les droits BI et le volume de travail attendu. | Cas métier acceptés, résultats chiffrés rapprochés, temps de réponse mesurés et anomalies bloquantes rejouées après correction. |
| E · Livraison | Développement, direction et IT · 12 et contrôle final du point 9 | Refaire l’installation sur poste vierge, examiner le différentiel et le manifeste, vérifier le [profil serveur](https://github.com/tomas-werner/DIAVIFIN/issues/5) et chronométrer le retour arrière. | Version, périmètre et preuves identifiés. Séparer la livraison locale de la décision d’exploiter des données réelles. |

Traiter les écarts techniques dès leur identification. Appliquer les critères de passage au périmètre de la livraison retenue. Pour chaque anomalie, relever le SHA, le scénario, le résultat attendu, le résultat observé, son responsable et la référence privée du test après correction.

- **Livraison locale** — figer la version testée avec ses limites, fournir le paquet de recette et documenter les fonctions différées. L’hébergement en ligne reste à la charge de l’exploitant.
- **Exploitation réelle** — prévoir une revue indépendante des changements, les validations externes pertinentes, une décision signée et un responsable de la reprise. Après accord, publier la version acceptée et vérifier les accès et les soldes après ouverture. En cas d’écart bloquant, appliquer la [procédure de reprise](#sauvegarde-et-reprise).

### Revue GitHub du 22 décembre 2026

Les demandes [nº 1](https://github.com/tomas-werner/DIAVIFIN/pull/1) et [nº 6](https://github.com/tomas-werner/DIAVIFIN/pull/6) sont fusionnées. Aucune revue formelle n’y était enregistrée à la date du relevé. La nº 6 documente une intégration technique. Les commentaires des tickets apportent des preuves datées sur des versions antérieures. Avant la livraison officielle, définir la [protection de la branche principale](https://docs.github.com/fr/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches/about-protected-branches) et les contrôles requis avec le propriétaire du dépôt.

| Ticket ouvert au relevé | Déjà documenté | Vérification à joindre pour le solder |
|---|---|---|
| [#2 · Patrimoine](https://github.com/tomas-werner/DIAVIFIN/issues/2) | L’archive Alpha a été retrouvée. Les 1 306 fichiers d’origine ont été rapprochés. Les 88 écarts concernaient le candidat étudié en décembre. | Refaire le différentiel sur le SHA retenu, expliquer les suppressions documentaires, examiner la migration 021 et approuver les écarts. Vérifier le registre privé et restaurer une sauvegarde indépendante. |
| [#3 · Affectations](https://github.com/tomas-werner/DIAVIFIN/issues/3) | Contrat historique de `workflow.task` et champs réservés. | Rapprocher catalogue, API et SQL. Tester le service d’affectation, les transitions, la concurrence et les refus pour compte désactivé, société ou exercice étranger. |
| [#4 · Droits](https://github.com/tomas-werner/DIAVIFIN/issues/4) | Des essais ciblés de lecture Sage et d’isolation ont été rapportés sur une copie de recette. | Inventorier objets, héritages, changements de rôle, vues et routines à privilèges élevés. Rejouer les refus, la projection comptable, la révocation et B12 à B18 sous des comptes distincts. |
| [#5 · Profil serveur](https://github.com/tomas-werner/DIAVIFIN/issues/5) | Le générateur hors ligne prépare un registre vierge de 19 tables et sépare les profils de chargement et de service. | Valider le profil HTTPS privé et les identités sur l’hôte retenu. Rejouer les tests de restauration et de retour arrière en conditions d’exploitation. |

### Les douze points à suivre

| Point | Acquis en recette | Critère de clôture |
|---|---|---|
| 1. PostgreSQL | Copie contrôlée et relecture transactionnelle | Désigner la source unique, basculer les parcours retenus et vérifier la réversibilité. |
| 2. Formulaires | 115 formulaires et 1 645 champs inventoriés | Pour chacun, prouver la lecture, les opérations autorisées ou la lecture seule et les refus. Traiter les huit contrats protégés. |
| 3. Reprise | Contrôles de révisions, auteurs, coffre et droits | Rapprocher par dossier les identités, pièces, totaux et historiques sur la cible. |
| 4. Sage i7 | Rapprochement de pièces et retour de lots neutres | Tester un aller-retour natif, une interruption et une répétition sans doublon. |
| 5. Comptabilité | Soldes, pièces, projets et centres contrôlables | Rapprocher les journaux, le grand livre, la balance et les axes avec des états de référence autorisés. |
| 6. Analyses | Contrôles de cohérence et scénarios de démonstration | Faire vérifier hypothèses, risques, stratégie, fiscalité, valorisation et simulations par les responsables métier. |
| 7. Budgets | Historique, réouverture et export par version en recette | Rejouer les 18 contrôles sur la cible et faire signer la réception budgétaire. |
| 8. Calculs | Tests de cohérence comptable et de TVA | Comparer bilan, CPC, ESG, CAF, financement et annexes à des cas CGNC et fiscaux validés par exercice et régime. |
| 9. Accès et exploitation | Contrôles de couverture des politiques et du MFA | Auditer le profil final, les dépendances, les privilèges et la restauration complète. |
| 10. Interfaces | Équipe et contrôle de reprise en français, anglais et arabe | Relire les autres écrans et exports, vérifier les mobiles et le sens d’écriture. |
| 11. Charge | Scénario de huit sessions et 501 enregistrements | Fixer les seuils attendus, mesurer les temps et les conflits au volume et sur le réseau cibles. |
| 12. Documentation | Guide unique et procédures de contrôle | Confier l’installation et la reprise à un autre opérateur, corriger les écarts, actualiser les captures utiles et dater le procès-verbal. |

Le [plan de contrôle structuré](docs/V5.0_PLAN.json) conserve les 47 critères historiques et leurs responsables proposés. La [grille HTML](docs/V5.0_CHECKLIST.html) permet une revue hors ligne. Ses chiffres et identifiants de version sont historiques. Ses identifiants `V5-B…` concernent le schéma SQL et se distinguent des cas budgétaires B01 à B18. Pour le candidat courant, consigner le périmètre, le SHA, la date, le résultat et la référence de preuve pour chaque critère.

## Tests et livraison

Sur une copie propre, depuis la racine, avec l’environnement Python activé et Node.js 22, préparer uniquement les jeux de recette fictifs. La génération de l’interface réécrit `DIAVIFIN.html` à partir des sources.

```bash
python -m pip install -r backend/requirements-cloud.txt 'httpx>=0.27,<1'
python build.py
python -m tools.prepare_public_recipe
python tests/test_public_recipe_rc072.py
python tests/test_reception_v4rc14.py
python tests/test_web_routes_v51.py
python tests/test_form_register_v51.py
python tests/test_sage_ten_digit_roundtrip_v51.py
python tests/test_restore_copy.py
python tests/test_pilot_repository_rc321b.py
python tools/package_release.py --public-recipe --check-only
python tools/package_release.py --public-recipe --output ../diavifin-public.zip
```

Extraire le ZIP dans un répertoire neuf et lancer `python tools/verify_release.py --public-recipe` depuis la racine extraite, à côté de `SHA256SUMS.txt`. La distribution de recette exclut le classeur historique privé. La livraison complète exige l’original et son empreinte sur un poste autorisé. Ne pas publier de paquet contenant des données privées.

Avant de livrer, vérifier sur **le même SHA** les sept workflows de [.github/workflows](.github/workflows) et les artefacts correspondants. Contrôler la recette synthétique, PostgreSQL 16, PostgreSQL 18, l’infrastructure, HTTPS, Windows et le rapport consolidé `final-reception.json`. Examiner `checks`, `coverage`, `external_gates` et les contrôles différés. Les outils de recette ne délivrent aucune autorisation de production.

### Architecture et responsabilités

DIAVIFIN reste une application modulaire déployée en un seul serveur. Les écrans Web et le client Windows partagent les API. Le schéma indique la répartition des responsabilités. Les anciens modules migrent progressivement, en conservant les contrats des clients.

```mermaid
flowchart TD
    W[Navigateur] --> S[Serveur FastAPI]
    C[Client Windows] --> S
    S --> P[Pages et navigation]
    S --> I[Import et export de fichiers]
    S --> R[API métier]
    R --> A[Services applicatifs]
    A --> D[Règles de gestion]
    A --> T[Adaptateurs de stockage]
    T --> B[(Base du profil choisi)]
    T --> V[Coffre documentaire]
```

| Besoin | Point d’entrée et règle de maintenance |
|---|---|
| Démarrer le serveur | [backend/server.py](backend/server.py) garde le démarrage, les exigences réseau, les erreurs, le diagnostic et le montage des routeurs. |
| Ajouter un écran | Déclarer le chemin, le nom, le fichier et le contrôle dans [navigation.py](backend/web/navigation.py). [pages.py](backend/web/pages.py) applique les politiques. L’[inventaire des formulaires](tools/v5_form_readiness.py) lit le même catalogue hors ligne. |
| Ajouter une opération métier | Monter explicitement son routeur dans [features.py](backend/web/features.py). Préserver les contrôles par action dans l’API. Les parcours expérimentaux restent hors du profil ordinaire. |
| Lire ou générer un fichier | [intake.py](backend/web/intake.py) gère les limites de lecture, l’OCR, les PDF et les classeurs. [exports.py](backend/web/exports.py) valide les rapports et produit les fichiers Excel, Word et PowerPoint. |
| Modifier une règle | Dans [backend/modules](backend/modules), isoler les calculs dans le domaine, la coordination dans la couche applicative, SQL et les fournisseurs dans l’infrastructure. Pour le code historique, vérifier les consommateurs avant de retirer une ancienne entrée. |
| Modifier l’interface | Travailler dans [frontend/features](frontend/features) et contrôler [l’assemblage](tools/frontend_sources.py) avec `python build.py`. |
| Contrôler les données | [database](database) contient les migrations. Comparer les sources avec le [kit SQL historique](tools/sql_kit_inventory_v51.py). Répéter le transfert sur une cible distincte avant toute décision. |
| Préparer une livraison | [integrations](integrations), [deployment](deployment) et [desktop/windows](desktop/windows) contiennent les adaptateurs, les exemples d’exploitation et le client. Le [lanceur](run_recipe.py) et [la réception](tools/final_reception.py) consolident les contrôles. |

**Les quatre politiques du catalogue** — `SHELL` sert une page sans données du dossier. `SIGNED_IN` exige une session. `MEMBER` contrôle l’accès au dossier. `INDEXED` vérifie aussi la lecture sur index. Les contrôles des API restent obligatoires pour toute opération sur les données. Le [test de navigation](tests/test_web_routes_v51.py) vérifie les 72 écrans, dont 31 protégés par dossier et un par session, avec des comptes fictifs.

### Références de conception

- [FastAPI et APIRouter](https://fastapi.tiangolo.com/tutorial/bigger-applications/) et [migration progressive](https://learn.microsoft.com/en-us/azure/architecture/patterns/strangler-fig) orientent le découpage par responsabilité. Comparer les URL, les méthodes, les autorisations et les schémas de réponse avant de remplacer un parcours.
- [Contrôles des privilèges PostgreSQL](https://www.postgresql.org/docs/18/functions-info.html) et [Supabase Splinter](https://github.com/supabase/splinter/blob/main/lints/0028_anon_security_definer_function_executable.sql) documentent la vérification des droits effectifs sur les tables, les colonnes et les fonctions. La séparation des rôles suit les [options d’appartenance PostgreSQL](https://www.postgresql.org/docs/18/role-membership.html).
- [PostgreSQL 18 et sécurité des lignes](https://www.postgresql.org/docs/18/ddl-rowsecurity.html) explique les exceptions pour les rôles privilégiés et les propriétaires. Vérifier les accès avec les identités applicatives réelles de recette et distinguer les privilèges du compte de migration.
- [Sage 100 et formats paramétrables](https://fr-kb.sage.com/portal/app/portlets/results/viewsolution.jsp?solutionid=211010150051441&view=print) documente les échanges de fichiers. Vérifier l’édition i7 installée et les interfaces disponibles avant de retenir un mécanisme de synchronisation.
- [Microsoft et modèle en étoile pour Power BI](https://learn.microsoft.com/en-us/power-bi/guidance/star-schema) guide la séparation des montants et des axes de lecture. Pour le suivi budgétaire, rapprocher le réalisé et le budget au même niveau de détail avant de comparer les totaux.

### Registres et migration

Ne pas mélanger les trois structures. La présence d’une table dans le schéma normalisé ne garantit ni sa migration ni son raccordement à l’interface.

| Structure | Usage et contrôle |
|---|---|
| Pilote à 19 tables | Registre collaboratif standard. Sur une copie arrêtée, `python -m backend.pilot_transfer --source CHEMIN_COPIE` produit le plan. Vérifier la cible vide et les droits avant tout transfert synthétique. Les sessions sont exclues. |
| Pilote à 20 tables | Recette facultative d’historique des budgets de groupe. Sur copie jetable uniquement, contrôles et sauvegarde avant l’ajout. Comparer les versions, les signatures et les droits sur toutes les sociétés. |
| Modèle normalisé à 162 tables | Contrats SQL et essais PostgreSQL distincts. Rapprocher les relations, données, versions, documents et identités. Valider chaque parcours avant de désigner cette source comme référence. |

<details>
<summary>Essai isolé de l’historique des budgets de groupe</summary>

Dans un processus neuf, utiliser `DIAVIFIN_RECIPE_NO_DOTENV=1`, `DIAVIFIN_SYNTHETIC_PILOT=1`, `DIAVIFIN_GROUP_BUDGET_REOPEN_RECIPE=1` et `DIAVIFIN_CLOUD_MIRROR=0`. Conserver le mode local sans projection ni cible de migration. Pour SQLite, utiliser une copie privée existante `group-budget.sqlite3`. Pour PostgreSQL 16 ou 18, réserver la base locale jetable `diavifin_test_rc301_group_budget_api` et ses droits de recette. Injecter les paramètres de connexion hors du code.

- Exclusivement sur la copie à 19 tables, `python -m backend.group_budget_recipe --add-history` ajoute une seule fois la table d’historique.
- À 20 tables, lancer `python -m backend.group_budget_recipe --check` puis `python -m backend.group_budget_recipe --serve`. Ces deux opérations ne migrent aucune table.
- Pour préparer le transfert d’une copie à 20 tables, utiliser `python -m backend.pilot_transfer --source CHEMIN_COPIE --group-history`. Conserver le mode préinstallé à 19 tables séparé. En cas de refus, conserver la copie pour diagnostic et repartir d’une sauvegarde vérifiée.

</details>

<a name="https-prive"></a>

## HTTPS privé

### Registre privé PostgreSQL 18 sur Linux

Le profil `tls-registry` utilise une base préinstallée, une connexion directe PostgreSQL et un serveur HTTPS limité à la boucle locale. Il n’installe aucune table au démarrage. Il refuse les en-têtes de proxy et les paramètres de recette. Il conserve le registre applicatif à 19 tables. Une bascule du grand livre normalisé demande sa propre réception. La projection relationnelle de recette reprend les journaux valides de la société, même sans écriture approuvée, en brouillon avec leur origine séparée. Les indicateurs explicites de période ou exercice ouvert sont restitués à l’identique ; les clôtures officielles ne sont pas transférées sans preuve. Les codes ambigus, références invalides ou documents non migrés restent préservés dans le registre ; une écriture approuvée dépendant d’un journal non projetable bloque le transfert.

**Préparer les accès**

1. Préparer une base vierge avec le plan décrit dans « Base vierge ». Utiliser deux identités distinctes sans privilèges d’administration. Les URL restent dans le gestionnaire de secrets du processus concerné. Sur chaque connexion PostgreSQL, utiliser le pilote `postgresql+psycopg`, `sslmode=verify-full`, `channel_binding=require` et une autorité de confiance. Écarter les URL de pool, les autres URL de base et les réglages de recette.
2. Examiner les deux profils avant de créer des identités de connexion. Sur une base existante, **garder l’option `--audit`** dans la commande ci-dessous. Elle produit une transaction de lecture seule à relire et exécuter sur la base concernée. Remplacer les trois noms d’exemple par ceux de l’installation.

   ```bash
   python -m tools.prepare_production_registry --audit --database diavifin_live \
     --runtime-role diavifin_app --loader-role diavifin_loader
   ```

   Le bilan distingue le propriétaire chargé de l’administration sans héritage ni changement de rôle (`owner_admin_only`), les comptes de connexion directs à héritage limité (`login_members`) et les autres affectations à examiner (`other_memberships`). Vérifier séparément les droits de chaque identité. Les compteurs `with_connect`, `with_temp` et `with_create` portent sur les autres bases ouvertes aux connexions, hors modèles. Les modèles sont comptés séparément dans `templates_with_connect`. Ces droits peuvent venir de `PUBLIC`. Aucun droit n’est modifié. Examiner l’impact sur les autres applications avant toute intervention. Voir les [attributs des rôles](https://www.postgresql.org/docs/18/role-attributes.html) et les [privilèges PostgreSQL](https://www.postgresql.org/docs/18/ddl-priv.html).
3. Préparer les personnes et les dossiers avec l’assistant hors ligne décrit ci-dessous. Un registre préparé manuellement doit aussi contenir uniquement les identités, dossiers vierges et droits explicites, avec trois intervenants distincts sur `planning.scenario` et le MFA activé.
4. Dans les processus de chargement et de service, fixer `DIAVIFIN_DB_MODE=postgresql` et `DIAVIFIN_REGISTRY_NAME` au nom exact de la base. Activer `DIAVIFIN_REQUIRE_MFA`, `DIAVIFIN_REQUIRE_READ_POLICY` et `DIAVIFIN_REQUIRE_WRITE_POLICY` à 1. Indiquer `DIAVIFIN_ARCHIVE_KEY_FILE` et un `TMPDIR` privé sur volume chiffré. Retirer `DATABASE_URL` et `DIAVIFIN_DATABASE_URL`.
5. Vérifier les droits réels depuis deux processus distincts. Pour le chargement, définir `DIAVIFIN_DEPLOYMENT_MODE=local` et `DIAVIFIN_LOADER_URL`, puis exécuter `python -m backend.production_check --access loader` sur la cible vierge. Pour le service, utiliser le profil du tableau ci-dessous et `python -m backend.production_check --access service`. Les contrôles sont en lecture seule et fonctionnent avant l’installation des comptes métier. Examiner aussi `database_scope`. La réussite du contrôle des droits sur la cible ne garantit pas l’isolement des bases voisines.
6. Dans le processus de chargement uniquement, exécuter `python -m backend.registry_onboarding --source /chemin/prive/comptes.sqlite3`. Ce contrôle est en lecture seule. Après vérification des identités et de la cible, ajouter `--install-accounts` pour la première installation. L’outil refuse toute activité métier, tout dossier déjà modifié et toute cible non vide. Il exige le marqueur du registre SQLite créé par la préparation hors ligne et refuse les vues ou déclencheurs ajoutés. Il vérifie les rôles initiaux avant le transfert puis sur PostgreSQL, et contrôle les 19 tables avant validation de la transaction. Révoquer ensuite l’accès de chargement et refaire le bilan des profils.

**Assistant hors ligne pour les comptes budgétaires**

Depuis une console Linux privée sans enregistrement de session, préparer deux répertoires distincts en mode 0700 sur un volume chiffré, hors du projet. Dans une nouvelle session locale, renseigner uniquement `DIAVIFIN_ARCHIVE_KEY_FILE` avec le chemin absolu de la clé d’archive de 32 octets en mode 0600. Utiliser la même clé lors de l’installation et sur le serveur. N’indiquer aucune URL de base. Le fichier des comptes doit être nouveau.

```bash
python -m backend.registry_setup --source /chemin/prive/comptes.sqlite3 --create
python -m backend.registry_setup --source /chemin/prive/comptes.sqlite3 --enroll
python -m backend.registry_setup --source /chemin/prive/comptes.sqlite3 --check
```

- **Création.** Saisir le compte d’administration, le libellé du dossier, puis les trois comptes nominatifs. Chaque titulaire choisit son mot de passe sans écho. Ajouter `--reader` à la création pour un lecteur par dossier et `--workspaces 2` pour deux dossiers. La réutilisation d’un compte dans la même fonction sur un autre dossier demande confirmation. L’outil crée le fichier contrôlé en mode 0600 sans écrasement.
- **Enrôlement.** Répéter la deuxième commande individuellement pour tous les comptes, administrateur compris. Chaque titulaire confirme son mot de passe, saisit la clé affichée dans son application TOTP et fournit un code valide. Fermer la console privée après chaque enrôlement et protéger son historique. Les mots de passe et les codes restent hors de la ligne de commande.
- **Vérification.** La dernière commande relit le registre, les droits et les facteurs MFA. Elle renvoie un code d’échec tant que `mfa_pending` est positif. `ready_for_loader_check=true` permet de passer au contrôle du chargement. Conserver cette source confidentielle hors de Git et des archives distribuées.

| Fonction initiale | Consultation | Actions initiales |
|---|---|---|
| Administration | Utilisateurs, affectations et habilitations. Aucun dossier métier attribué. | Administration des comptes et droits |
| Préparation | Dossier complet, tous exercices | Créer, modifier, soumettre |
| Contrôle | Dossier complet, tous exercices | Contrôler ou retourner |
| Direction | Dossier complet, tous exercices | Approuver ou retourner |
| Lecture facultative | Champs sélectionnés des scénarios et lignes approuvés uniquement | Aucune écriture |

Les actions métier initiales concernent la famille 17 dans son ensemble, qui comprend la planification et le reporting. Aucun droit spécial d’import, de configuration ou de coffre n’est accordé. Pour saisir les référentiels du premier budget, habiliter séparément la personne désignée dans la matrice des droits. Vérifier la société, l’exercice, les périodes, le projet, le centre et les comptes, puis retirer les habilitations temporaires. Ne jamais utiliser un dossier financier existant pour initialiser des comptes.

**Démarrer et vérifier**

| Paramètre du service | Valeur attendue |
|---|---|
| `DIAVIFIN_DEPLOYMENT_MODE` | `tls-registry` |
| `DIAVIFIN_REGISTRY_ORIGIN` | Origine locale exacte, par exemple `https://localhost:8443` |
| `DIAVIFIN_SERVICE_URL` | URL du seul compte d’exécution, avec les paramètres TLS ci-dessus |
| `DIAVIFIN_PRIVATE_KEY_DIR` | Répertoire contenant `archive.key` et `backup.key`, deux clés de 32 octets distinctes |
| `DIAVIFIN_ARCHIVE_KEY_FILE`, `DIAVIFIN_BACKUP_KEY_FILE` | Chemins absolus de ces deux fichiers |
| `DIAVIFIN_PRIVATE_TLS_DIR` | Répertoire de `server.pem`, `server.key` et `ca.pem` pour localhost |
| `TMPDIR` | Répertoire de travail distinct de ceux des clés, des certificats et des sauvegardes |

Utiliser des répertoires réservés au compte de service (0700), des fichiers privés (0600) et des chemins absolus sans lien symbolique. Exécuter `python -m backend.private_registry --check`, qui vérifie aussi la confiance du certificat, sa validité et le nom `localhost` par une négociation TLS en mémoire (sans écoute réseau). Exécuter `python -m backend.private_registry --serve` uniquement après réception. Depuis une autre console privée, exécuter `python -m backend.private_registry --health` pour contrôler le certificat et la réponse HTTPS. Aucun de ces contrôles ne signe la réception métier.

Pour une sauvegarde, exécuter `python -m backend.private_registry --backup /chemin/prive/instantane.dfb` avec un nouveau nom à chaque exécution. Le programme vérifie le déchiffrement et la relecture, exclut les sessions et refuse l’écrasement. Sauvegarder séparément les clés, les rôles et les paramètres du serveur. Planifier les sauvegardes sur l’hôte et vérifier une restauration isolée avant l’ouverture aux utilisateurs.

Pour reproduire le test intégral avec données fictives sous un compte Linux sans privilèges, placer les outils PostgreSQL 18 dans le `PATH`, installer OpenSSL, Node 22 et Tesseract avec le français et l’anglais, puis lancer `python tests/registry_https_pg18_v51.py`. Le test crée son propre cluster temporaire, charge deux dossiers avec neuf comptes fictifs, vérifie les refus entre sociétés et la révocation du lecteur, redémarre le service puis compare le justificatif du budget approuvé avant et après restauration isolée.

### Recette synthétique sous Docker

La recette Web fonctionne sur une machine Linux de test autorisée avec Docker et Compose v2. Elle utilise des données fictives, une origine HTTPS privée et une écoute locale. Pour tester l’interface à distance, préférer un tunnel SSH. Ne pas publier les ports 8080 ou 8443 sur Internet.

<details>
<summary>Préparer et vérifier une démonstration isolée</summary>

Utiliser une copie neuve du code. Dans un terminal privé, avec les dépendances de test installées, créer un répertoire parent neuf, hors du dépôt, appartenant à l’opérateur, en mode 0700. Le générateur prépare cinq comptes, deux sociétés, douze lignes de budget brouillon pour 1 200 MAD et une sauvegarde chiffrée. Les accès générés doivent rester dans le répertoire privé.

```bash
set -eu
umask 077
mkdir -m 700 "$HOME/diavifin-recette"
SRC="$(cd "$HOME/diavifin-recette" && pwd -P)/synthetique"
python -m tools.v51_prepare_private_recipe --synthetic-only --destination "$SRC"
test ! -e cloud6-recipe-data
test ! -e cloud6-recipe-tls
mkdir -m 700 cloud6-recipe-data
mkdir -m 755 cloud6-recipe-tls
install -m 600 "$SRC/data/recipe.sqlite3" cloud6-recipe-data/recipe.sqlite3
install -m 600 "$SRC/keys/archive.key" cloud6-recipe-data/archive.key
install -m 600 "$SRC/keys/backup.key" cloud6-recipe-data/backup.key
```

Faire fournir par l’IT un certificat valable pour `localhost` et son ancre de confiance. Pour une démonstration locale uniquement, le bloc suivant génère un certificat de test dans le répertoire neuf. Ne jamais remplacer une clé existante. Les permissions ci-dessous supposent le conteneur du projet avec l’UID et le GID 10001.

```bash
set -eu
umask 077
test ! -e cloud6-recipe-tls/server.key
test ! -e cloud6-recipe-tls/server.pem
test ! -e cloud6-recipe-tls/ca.pem
openssl req -x509 -newkey rsa:2048 -nodes -days 30 -subj /CN=localhost \
  -addext subjectAltName=DNS:localhost -keyout cloud6-recipe-tls/server.key \
  -out cloud6-recipe-tls/server.pem
cp -n cloud6-recipe-tls/server.pem cloud6-recipe-tls/ca.pem
chmod 644 cloud6-recipe-tls/server.pem cloud6-recipe-tls/ca.pem
sudo chown -R 10001:10001 cloud6-recipe-data cloud6-recipe-tls
docker compose -f compose.cloud6.yaml config --quiet
docker compose -f compose.cloud6.yaml up --build -d --wait --wait-timeout 150
curl --fail --cacert cloud6-recipe-tls/ca.pem https://localhost:8443/api/health
```

Depuis le poste autorisé, ouvrir au besoin un tunnel avec `ssh -N -o ExitOnForwardFailure=yes -L 127.0.0.1:8443:127.0.0.1:8443 UTILISATEUR@HOTE`. Vérifier l’empreinte du certificat par un canal indépendant avant de faire confiance à l’ancre de test. Utiliser [l’interface HTTPS de recette](https://localhost:8443/collaboration). Arrêter avec `docker compose -f compose.cloud6.yaml down`. En cas d’échec, conserver les données et les clés pour diagnostic, sans désactiver les vérifications TLS.

</details>

### Sauvegarde et reprise

1. Identifier la source, le SHA et l’heure de l’arrêt des écritures. Fixer la perte de données maximale acceptable et le délai maximal de reprise. Sauvegarder la base, le coffre et les éléments de configuration nécessaires. Conserver une copie indépendante et protéger les clés séparément.
2. Pour SQLite, vérifier le fichier réellement utilisé avant de choisir la procédure locale. La restauration et la préparation du transfert refusent les vues ou déclencheurs supplémentaires avant de révoquer les sessions ; conserver la sauvegarde source intacte pour diagnostic. Pour PostgreSQL, réaliser un export indépendant et le restaurer dans une cible vide isolée avec les outils adaptés au format. Vérifier séparément les rôles et privilèges. Une restauration d’instantané Neon seule ne couvre pas la perte du service.
3. Rapprocher lignes, identifiants, montants, auteurs et historique. Pour le pilote, utiliser [l’audit des révisions](database/RC321B_pilot_head_audit.sql) sur source figée et copie. Tester l’ouverture des pièces restaurées, les refus entre sociétés et la connexion avec MFA. Mesurer la durée et les données manquantes.
4. Si Cloudinary est retenu, récupérer les pièces chiffrées et contrôler les empreintes avec le registre. Pour Backblaze B2, le [modèle de configuration](deployment/b2-backup.env.example) et `python -m backend.b2_backup check --recipe-only` concernent une recette optionnelle. Vérifier l’envoi puis la récupération de la version exacte sur une copie de test. Ne jamais inclure les secrets dans les preuves.
5. Si un rapprochement échoue, interrompre la bascule. Conserver les preuves, isoler la cible et revenir à la dernière source vérifiée selon la procédure approuvée. Revalider les accès et les soldes avant la reprise des écritures.

### Windows et distribution

Le client vise Windows 11 x64 avec WebView2 Evergreen. L’IT configure une origine HTTPS unique dans `server-origin.txt` d’après [le modèle](desktop/windows/server-origin.example). Il n’embarque aucune copie autonome des données. Tester le client et le navigateur sur le même serveur privé.

La construction de recette est non signée. Exécuter `python tools/windows_package_v51.py --self-test`, puis contrôler le ZIP avec `python tools/windows_package_v51.py PACKAGE.zip --commit SHA_COMPLET --sha256 EMPREINTE_EXTERNE`. Obtenir l’empreinte par un canal de confiance. Avant toute distribution d’exploitation, vérifier la signature Authenticode, l’identité de l’éditeur, les mises à jour signées et la procédure de retour arrière.

### Intégration relationnelle des historiques Sage

La projection combinée sélectionne les versions actives explicites, conserve les versions archivées représentables et refuse les exercices ambigus, les lots incomplets ou les contrôles incohérents. Les lignes historiques sont conservées dans `accounting.sage_batch`, `accounting.sage_line` et `accounting.sage_selection`, sans produire d'écritures officielles. L'empreinte du fichier source est portée par le manifeste ; l'empreinte canonique du lot et ses métadonnées sont également conservées. Les anomalies de pièces, doublons et soldes ne sont ni corrigées ni supprimées automatiquement. Les références aux journaux, comptes et périodes doivent être projetables.

La recette rapproche chaque champ des lignes, les totaux débit/crédit, les à-nouveaux et mouvements par compte/exercice, la sélection active et, sur PostgreSQL, les vues SQL et le journal des sélections. Toute divergence empêche la validation de la transaction. L'authentification des fichiers bruts doit être menée séparément dans l'environnement privé. La recette SQLite ne certifie pas les contraintes PostgreSQL ; le profil `unified` sous PostgreSQL 18 teste le même parcours avec des données exclusivement fictives. Les données réelles ne doivent jamais être publiées sur GitHub.

## Historique et références

Ce README est le guide maintenu du dépôt. Les versions antérieures des guides, notes de livraison et procédures ponctuelles restent consultables dans [l’arborescence avant regroupement](https://github.com/tomas-werner/DIAVIFIN/tree/499e05c302f429530ed46d8d9e21a98f5eae7961). Les manifestes, résultats d’audit, identifiants de build et rapports historiques conservent leurs références d’origine. Le préfixe d’archive `DIAVIFIN_V4_RC22` et l’affichage technique `4.0-rc22` relèvent de cet historique.

Ne pas réécrire le manifeste Alpha ni élargir ses exceptions. Contrôler l’intégrité du patrimoine dans son instantané d’origine, puis conserver le différentiel et le manifeste du candidat séparément. Pour les évolutions futures, modifier la section concernée ici. Générer les rapports de travail hors du dépôt.

- [GitHub · organisation du README](https://docs.github.com/fr/repositories/managing-your-repositorys-settings-and-features/customizing-your-repository/about-readmes), [revues de code](https://docs.github.com/fr/pull-requests/collaborating-with-pull-requests/reviewing-changes-in-pull-requests/about-pull-request-reviews) et [versions publiées](https://docs.github.com/fr/repositories/releasing-projects-on-github/about-releases)
- [OWASP ASVS · vérification des contrôles de sécurité](https://owasp.org/www-project-application-security-verification-standard/)
- [PostgreSQL 18 · sauvegarde et restauration](https://www.postgresql.org/docs/18/backup-dump.html) et [Neon · branches de base de données](https://neon.com/docs/manage/branches)
