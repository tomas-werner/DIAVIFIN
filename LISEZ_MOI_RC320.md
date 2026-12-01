# DIAVIFIN V3.0 - Candidat de reception RC32.0

**NO-GO production.** ERP financier et comptable generaliste CGNC, multisociete et multisectoriel. MPI est exclusivement un dossier prive d'essai. Aucun nouveau deploiement ni changement de donnees reelles.

## Essai et installation

- Ouvrir `DIAVIFIN.html` dans un navigateur pour decouvrir les interfaces autonomes. Le HTML ne remplace pas le serveur pour les papiers de travail financiers, les traitements fiscaux, la cloture, les workflows ou les permissions.
- Pour la recette serveur, decompresser dans un repertoire neuf, sans ecraser une installation existante. Python 3.11/3.12, Node.js 22, dependances de `backend/requirements.txt`, Chromium/Playwright pour les parcours navigateur ; Tesseract fra/eng pour OCR. PostgreSQL 16, Docker local, psql et `backend/requirements-postgres.txt` pour la recette PostgreSQL isolee. Les scripts Windows et Linux et le guide RC31.8 restent applicables au demarrage local.
- Ne pas utiliser des identifiants de production ni exposer le serveur de recette sur Internet. L'archive MPI et son HTML sont confidentiels.

## Recette automatique unique

Depuis le repertoire extrait et avec l'interpreteur de l'environnement de recette, verifier et planifier sans executer :

```sh
python -m tools.reception_v3 --report ../plan_reception_v3.json
```

Executer ensuite, sur un poste de recette equipe et autorise :

```sh
python -m tools.reception_v3 --execute --report ../reception_v3.json
```

Ajouter `--private-mpi` uniquement pour l'archive confidentielle ; le dossier temporaire de recette contiendra les fichiers prives. Les parcours navigateur sont inclus par defaut. `--no-browser` reduit explicitement le perimetre ; `--network-browser` ajoute le parcours Chromium reseau sur un poste qui le permet. Choisir un fichier de rapport neuf en dehors du repertoire source. Aucun mot de passe, DSN externe, installation de production ou bascule automatique. Les dependances doivent etre provisionnees au prealable.

Le lanceur verifie le manifeste SHA-256, copie uniquement les fichiers autorises vers un repertoire temporaire, lance les scripts locaux, l'audit statique, puis la recette PostgreSQL jetable. Les captures des tests n'alterent pas les fichiers de l'archive extraite. Il reverifie les empreintes a la fin. Les scripts doivent etre executes sans l'option Python `-O` ; les assertions sont indispensables. Le manifeste ne constitue pas une signature de provenance. Un rapport reussi n'autorise jamais la production ; les validations externes et la reception doivent etre obtenues separement.

## Developpements et limites

- RC32.0 : depuis Analyse financiere serveur, generer et choisir un recu RC15, calculer le rapport, puis choisir CAF, DSCR ou ROIC et completer chaque montant et sa reference, y compris les zeros. Le RN et le resultat exploitation sont issus de RC15 recontrole ; les autres montants sont declaratifs, non verifies independamment. Export CSV recontrole ; aucun enregistrement, aucune publication. Les six anciens parcours navigateur exigeant MPI ont ete rendus compatibles avec le ZIP generaliste.
- Recette ciblee actuelle : 47 cas reussis sur 47 (41 scripts distincts, 28 serveur/statique, 19 cas navigateur dont 6 sans MPI). Une branche PostgreSQL ignoree. 0/22 profils reels, aucun GO production. Les rapports RC319 ci-dessous sont historiques, non rejoues integralement.

- RC31.8 : affectation du resultat N-1 et sortie totale de certains actifs amortissables sur justificatifs ; proposition comptable et workflow, pas de calcul legal ou fiscal automatique.
- RC31.9 : simulation partielle de TVA sur encaissements ou debits documentes, achats par virement rapproche et fraction de deduction declaree. Les totaux ne representent pas la TVA nette due, le credit fiscal, ni la declaration. Acomptes, avoirs, regimes speciaux, exercices anterieurs et autres exclusions restent a traiter manuellement. La simulation est serveur, en lecture seule, revision et empreinte controlees a l'export.
- Reconciliation des 19 tables du registre pilote preparee ; la base normalisee de 147 tables reste une cible non basculee.
- 91 scripts locaux acheves et reussis (78 serveur/JS/donnees et 13 navigateurs cibles). Sur les 130 scripts du perimetre complet local et prive, un ancien parcours navigateur a ete interrompu et 38 n'ont pas ete rejoues. Cinq branches PostgreSQL explicitement non executees. Aucun profil PostgreSQL reel (0/21). Le controle reseau Chromium n'a pas ete lance.
- Dossier de reception : `docs/RC320_FINALISATION.md`, registre `docs/RC320_ECARTS.json`, note technique `docs/V30_RC320_RELEASE.md`, rapports `docs/TEST_RESULTS_RC320.json`, `docs/AUDIT_RC320.json`, `docs/POSTGRES_STATUS_RC320.json`.
