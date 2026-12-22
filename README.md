# DIAVIFIN V5.1

Application financière multisociété pour le suivi des dossiers, la comptabilité, les budgets et le reporting. Elle associe une interface Web à un serveur Python FastAPI. Le client Windows utilise ce même serveur.

**État au 22 décembre 2026 — recette sur données fictives.** Le registre pilote conserve les décisions budgétaires. La mise en service avec des données réelles reste à autoriser. La priorité métier pendant la conception est la **budgétisation**.

[Installation locale](#installation-locale) · [Dossier](#dossier-et-habilitations) · [Sage](#rapprochement-sage) · [Budget](#contrôles-mensuels) · [Clôture](#clôture-du-projet) · [Tests et livraison](#tests-et-livraison) · [Exploitation](#https-prive) · [Historique](#historique-et-références)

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

1. Ouvrir un dossier autorisé, choisir la société et l’exercice, puis le **Centre des formulaires**. Les dossiers permanents sont indépendants de l’exercice. Une fiche archivée sort du décompte actif et reste dans l’historique.
2. Filtrer les fiches actives, vides ou en attente. Un décompte indique une présence. La validation métier exige un contrôle séparé. Pour enregistrer, conserver l’identifiant et la révision. Le serveur fixe l’auteur d’après la session. Si un lot est rejeté, relire la version courante avant de le soumettre à nouveau.
3. Dans **Contrôler la reprise du dossier**, lancer les contrôles sur tous les exercices. Examiner les anomalies par formulaire, exporter les résultats et relancer après correction. Un changement de révision exige un nouveau contrôle. L’API `POST /api/collab/workspaces/{wid}/form-center/review` exige `expected_revision`, puis `expected_digest` pour la pagination et les exports.
4. Dans **Équipe**, choisir le français, l’anglais ou l’arabe. Sur mobile, vérifier le responsable, la date et l’action sur chaque fiche. Le sens de lecture s’adapte à la langue. Les textes saisis conservent leur langue d’origine.

La [cartographie des formulaires](docs/v5_rc06_1/CARTOGRAPHIE.html) et le [catalogue](frontend/catalog.json) aident à retrouver les 115 formulaires et 1 645 champs. Huit contrats historiques restent protégés en écriture générique.

<details>
<summary>Formulaires protégés et identité des tâches</summary>

`local.group`, `local.sector`, `local.collaborator`, `workflow.mission`, `workflow.work_log`, `reporting.dashboard_template`, `local.group_package` et `local.group_elimination`. Leur lecture ne crée aucun droit d’écriture.

Dans `workflow.task`, réserver `assigned_to` au serveur. Un `collaborator_id` est une référence locale. Vérifier séparément le compte actif, la société et l’exercice. Distinguer `status` (`open`, `in_progress`, `done`, `cancelled`) de `validation_status` et du cycle des tâches d’équipe. Voir [le ticket sur les affectations](https://github.com/tomas-werner/DIAVIFIN/issues/3).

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

Le [rapport de référence avant regroupement](https://github.com/tomas-werner/DIAVIFIN/actions/runs/50819083838) concerne le [commit 499e05c3](https://github.com/tomas-werner/DIAVIFIN/commit/499e05c302f429530ed46d8d9e21a98f5eae7961). Il couvre 266 scripts locaux, 115 parcours navigateur et 60 profils PostgreSQL 16, y compris les contrôles différés vers PostgreSQL. Il distingue **16 validations externes**. Consulter [GitHub Actions](https://github.com/tomas-werner/DIAVIFIN/actions) pour le résultat du candidat actuel.

### Ordre de décision

| Étape | Pilote proposé | Preuve attendue avant de passer à la suite |
|---|---|---|
| 1. Figer la version | Direction et développement | Périmètre retenu, liste des fonctions différées, SHA complet, contrôle des dépendances et manifeste de l’archive. Affecter un responsable à chaque écart. |
| 2. Examiner les quatre tickets | Développement et relecteur indépendant | Revue des changements, résultats positifs et refus attendus sur la même version. Conserver les preuves privées et référencer leur emplacement sans secret dans les tickets. |
| 3. Répéter la migration | IT et responsable des données | Une source de référence, historique conservé, reprise sur cible vide, totaux rapprochés, droits testés et restauration chronométrée. |
| 4. Réceptionner le budget | Analyste, responsable et direction | B01 à B18, écarts résolus, reçus par version et procès-verbal budgétaire. |
| 5. Terminer la qualification | Finance, IT et utilisateurs | Après conception, valider les parcours retenus, les intégrations, les calculs, les langues, la charge et la sécurité. Documenter les anomalies bloquantes et les refaire tester après correction. |
| 6. Décider et livrer | Direction, Finance et IT | Signer le périmètre et le manifeste exacts. Créer une version GitHub sur le commit accepté avec notes, empreintes et livrables autorisés. Pour une ouverture réelle, obtenir une décision distincte, vérifier les soldes et les accès après ouverture puis assurer le suivi. |

**Pour clôturer une version locale**, retenir explicitement un périmètre de démonstration et publier, après recette et accord, une préversion identifiée comme telle. L’hébergement et l’exploitation sur données réelles restent séparés de cette livraison.

### Revue GitHub du 22 décembre 2026

Les demandes [nº 1](https://github.com/tomas-werner/DIAVIFIN/pull/1) et [nº 6](https://github.com/tomas-werner/DIAVIFIN/pull/6) sont fusionnées. Aucune revue formelle n’y était enregistrée à la date du relevé. La nº 6 documente une intégration technique. Les commentaires des tickets apportent des preuves datées sur des versions antérieures.

| Ticket ouvert au relevé | Déjà documenté | Vérification à joindre pour le solder |
|---|---|---|
| [#2 · Patrimoine](https://github.com/tomas-werner/DIAVIFIN/issues/2) | L’archive Alpha a été retrouvée. Les 1 306 fichiers d’origine ont été rapprochés. Les 88 écarts concernaient le candidat étudié en décembre. | Refaire le différentiel sur le SHA retenu, expliquer les suppressions documentaires, examiner la migration 021 et approuver les écarts. Vérifier le registre privé et restaurer une sauvegarde indépendante. |
| [#3 · Affectations](https://github.com/tomas-werner/DIAVIFIN/issues/3) | Contrat historique de `workflow.task` et champs réservés. | Rapprocher catalogue, API et SQL. Tester le service d’affectation, les transitions, la concurrence et les refus pour compte désactivé, société ou exercice étranger. |
| [#4 · Droits](https://github.com/tomas-werner/DIAVIFIN/issues/4) | Des essais ciblés de lecture Sage et d’isolation ont été rapportés sur une copie de recette. | Inventorier objets, héritages, changements de rôle, vues et routines à privilèges élevés. Rejouer les refus, la projection comptable, la révocation et B12 à B18 sous des comptes distincts. |
| [#5 · Profil serveur](https://github.com/tomas-werner/DIAVIFIN/issues/5) | Un registre de recette à 19 tables et un rôle de service ont été préparés sur Neon. | Qualifier un profil d’exploitation distinct sur PostgreSQL 18, sans création automatique du schéma. Tester le serveur connecté, MFA, HTTPS, séparation des rôles, restauration et retour arrière. |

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
python tests/test_form_register_v51.py
python tests/test_sage_ten_digit_roundtrip_v51.py
python tests/test_restore_copy.py
python tests/test_pilot_repository_rc321b.py
python tools/package_release.py --public-recipe --check-only
python tools/package_release.py --public-recipe --output ../diavifin-public.zip
```

Extraire le ZIP dans un répertoire neuf et lancer `python tools/verify_release.py --public-recipe` depuis la racine extraite, à côté de `SHA256SUMS.txt`. La distribution de recette exclut le classeur historique privé. La livraison complète exige l’original et son empreinte sur un poste autorisé. Ne pas publier de paquet contenant des données privées.

Avant de livrer, vérifier sur **le même SHA** les sept workflows de [.github/workflows](.github/workflows) et les artefacts correspondants. Contrôler la recette synthétique, PostgreSQL 16, PostgreSQL 18, l’infrastructure, HTTPS, Windows et le rapport consolidé `final-reception.json`. Examiner `checks`, `coverage`, `external_gates` et les contrôles différés. Les outils de recette ne délivrent aucune autorisation de production.

### Repères pour maintenir le code

| Chemin | Usage |
|---|---|
| [backend/modules](backend/modules) et [backend/server.py](backend/server.py) | Règles des domaines, cas d’usage, accès aux données et API FastAPI. Contrôler les droits côté serveur. |
| [frontend/features](frontend/features) et [tools/frontend_sources.py](tools/frontend_sources.py) | Sources par fonctionnalité et assemblage. Maintenir les copies de compatibilité tant que leurs consommateurs existent. |
| [database](database) et [tools/sql_kit_inventory_v51.py](tools/sql_kit_inventory_v51.py) | Migrations et comparaison avec le kit SQL historique. Examiner les écarts avant toute répétition. |
| [integrations](integrations), [deployment](deployment) et [desktop/windows](desktop/windows) | Échanges neutres, exemples d’exploitation et client Windows. |
| [tests](tests), [run_recipe.py](run_recipe.py) et [tools/final_reception.py](tools/final_reception.py) | Parcours fonctionnels, inventaire et consolidation des résultats. |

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
2. Pour SQLite, vérifier le fichier réellement utilisé avant de choisir la procédure locale. Pour PostgreSQL, réaliser un export indépendant et le restaurer dans une cible vide isolée avec les outils adaptés au format. Vérifier séparément les rôles et privilèges. Une restauration d’instantané Neon seule ne couvre pas la perte du service.
3. Rapprocher lignes, identifiants, montants, auteurs et historique. Pour le pilote, utiliser [l’audit des révisions](database/RC321B_pilot_head_audit.sql) sur source figée et copie. Tester l’ouverture des pièces restaurées, les refus entre sociétés et la connexion avec MFA. Mesurer la durée et les données manquantes.
4. Si Cloudinary est retenu, récupérer les pièces chiffrées et contrôler les empreintes avec le registre. Pour Backblaze B2, le [modèle de configuration](deployment/b2-backup.env.example) et `python -m backend.b2_backup check --recipe-only` concernent une recette optionnelle. Vérifier l’envoi puis la récupération de la version exacte sur une copie de test. Ne jamais inclure les secrets dans les preuves.
5. Si un rapprochement échoue, interrompre la bascule. Conserver les preuves, isoler la cible et revenir à la dernière source vérifiée selon la procédure approuvée. Revalider les accès et les soldes avant la reprise des écritures.

### Windows et distribution

Le client vise Windows 11 x64 avec WebView2 Evergreen. L’IT configure une origine HTTPS unique dans `server-origin.txt` d’après [le modèle](desktop/windows/server-origin.example). Il n’embarque aucune copie autonome des données. Tester le client et le navigateur sur le même serveur privé.

La construction de recette est non signée. Exécuter `python tools/windows_package_v51.py --self-test`, puis contrôler le ZIP avec `python tools/windows_package_v51.py PACKAGE.zip --commit SHA_COMPLET --sha256 EMPREINTE_EXTERNE`. Obtenir l’empreinte par un canal de confiance. Avant toute distribution d’exploitation, vérifier la signature Authenticode, l’identité de l’éditeur, les mises à jour signées et la procédure de retour arrière.

## Historique et références

Ce README est le guide maintenu du dépôt. Les versions antérieures des guides, notes de livraison et procédures ponctuelles restent consultables dans [l’arborescence avant regroupement](https://github.com/tomas-werner/DIAVIFIN/tree/499e05c302f429530ed46d8d9e21a98f5eae7961). Les manifestes, résultats d’audit, identifiants de build et rapports historiques conservent leurs références d’origine. Le préfixe d’archive `DIAVIFIN_V4_RC22` et l’affichage technique `4.0-rc22` relèvent de cet historique.

Ne pas réécrire le manifeste Alpha ni élargir ses exceptions. Contrôler l’intégrité du patrimoine dans son instantané d’origine, puis conserver le différentiel et le manifeste du candidat séparément. Pour les évolutions futures, modifier la section concernée ici. Générer les rapports de travail hors du dépôt.

- [GitHub · organisation du README](https://docs.github.com/fr/repositories/managing-your-repositorys-settings-and-features/customizing-your-repository/about-readmes), [revues de code](https://docs.github.com/fr/pull-requests/collaborating-with-pull-requests/reviewing-changes-in-pull-requests/about-pull-request-reviews) et [versions publiées](https://docs.github.com/fr/repositories/releasing-projects-on-github/about-releases)
- [OWASP ASVS · vérification des contrôles de sécurité](https://owasp.org/www-project-application-security-verification-standard/)
- [PostgreSQL 18 · sauvegarde et restauration](https://www.postgresql.org/docs/18/backup-dump.html) et [Neon · branches de base de données](https://neon.com/docs/manage/branches)
