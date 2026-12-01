# DIAVIFIN V3.0 RC32.5A-cloud8 - Recette transversale et preuves de livraison

**NO-GO production.** Base : cloud7 generaliste. Aucun secret, aucune donnee MPI, aucune nouvelle migration SQL. Le registre pilote reste la source de reference. Les 36 index de la migration 026 restent a recetter sur PostgreSQL.

## Corrections et nettoyage

- `backend/release.py` centralise le build et la version stable des rapports de recette. `run_recipe.py` renvoyait encore RC32.4D alors que la reception attendait RC32.5A : des resultats valides pouvaient etre refuses. Le contrat historique de l'API reste inchange.
- `tools/reception_v3.py` utilise desormais l'audit transversal cloud7, controle le build des rapports et le SHA-256 du manifeste pour les tests locaux. Le controle PostgreSQL exige la sequence complete des etapes et non seulement un indicateur final.
- La recette generale Linux recense 112 scripts (109 Python, 3 JavaScript) et 73 scripts navigateur optionnels, hors MPI et navigateur reseau. Les derniers tests de groupe, direction, habilitations et cloud1 a cloud8 y sont integres. Deux scripts (sauvegarde Linux et TLS Nginx) sont specifiques a Linux. Les tests PostgreSQL dedies restent distincts. Les skips sont explicites et ne valent pas execution PostgreSQL.
- Les lanceurs synthetiques partagent le nettoyage de l'environnement : variables Neon, Cloudinary, PostgreSQL et autres identifiants applicatifs retires, miroir Cloudinary desactive, lecture automatique du `.env` du projet desactivee. Un fichier dotenv de fixture explicitement choisi reste testable. Le lanceur de production/recette configure conserve son comportement hors de cette isolation. Les tests doivent rester synthetiques ; ces mesures ne constituent pas une sandbox generale pour du code hostile.

## Recette SQL par lots independants

Les 49 profils existants sont repartis deterministement en 7 lots (6, 6, 7, 7, 7, 8, 8 profils) suivant le nombre d'etapes. Chaque lot utilise son propre cluster Docker PostgreSQL 16 sur loopback, ses bases de test jetables et ses identifiants aleatoires. Aucun DSN Neon n'est accepte par ce lanceur.

Le workflow `.github/workflows/postgres-rc301.yml` lance au maximum 4 lots simultanement, ne les annule pas en cas d'echec d'un autre lot, puis consolide leurs rapports. Il exige le meme build et le meme identifiant de commit, la liste exacte des profils, la confirmation d'identite du serveur, les migrations/tests, la lecture physique de chaque profil et le nettoyage de son propre cluster. Les rapports manquants, dupliques, incomplets, obsoletes ou mal formes sont refuses. Le rapprochement est une verification structurelle des rapports CI, pas une preuve cryptographique autonome.

### Commandes

Plan sans connexion :

```bash
python tools/cloud8_recipe.py plan
python tests/test_cloud8_recipe.py
```

Sur GitHub, ouvrir Actions, choisir `DIAVIFIN isolated PostgreSQL 16 recipe (Cloud8)`, puis Run workflow. Recuperer `cloud8-postgres-consolidated` et, en cas d'echec, les artefacts individuels. Aucun secret de compte Neon ou Cloudinary n'est necessaire.

Sur Linux/WSL avec Docker local, psql, Node et dependances installees, on peut lancer directement les 49 profils :

```bash
python tools/recipe_postgres_rc301.py --execute --report postgres-recipe.json
```

Ou lancer un lot (depuis un depot Git propre) :

```bash
python tools/cloud8_recipe.py run --execute --shard 0 --commit "$(git rev-parse HEAD)" --report cloud8-shard-0.json
```

Apres avoir reuni les 7 fichiers `cloud8-shard-N.json` dans un dossier de rapports distinct, consolider :

```bash
python tools/cloud8_recipe.py merge --reports ./rapports --commit "$(git rev-parse HEAD)" --report cloud8-consolidated.json
```

Recette locale generale (installer les prerequis, notamment Node, Nginx et OpenSSL sous Linux) :

```bash
python run_recipe.py --jobs 4 --report local-recipe.json
```

Les fichiers de rapport ne sont jamais ecrases. Les 112 scripts et les 73 tests navigateur ne sont pas tous executes dans ce lot de developpement. Les tests cibles et leurs skips sont listes dans `docs/CLOUD8_TEST_RESULTS.json`. Une tentative du premier lot a ete bloquee avant connexion : Docker, psql et psycopg absents ; l'installation a echoue en raison de la resolution DNS. Le workflow GitHub distant n'a pas ete lance.

## Prochaine etape

Executer et examiner les 49 profils reels et les workflows cloud2/cloud6 ; corriger les erreurs SQL eventuelles avant toute bascule. Tester ensuite Neon/Cloudinary avec des donnees fictives, unifier les sources avec rapprochement, raccorder le journal normalise au frontend et au workflow parametrable sans double ecriture, puis valider Sage natif et Power BI. Aucun nouveau parametre `.env` utilisateur requis dans cloud8 ; ne jamais transmettre les identifiants prives.
