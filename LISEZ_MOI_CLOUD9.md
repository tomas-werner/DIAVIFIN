# DIAVIFIN V3.0 - RC32.5A-cloud9

## Objet

Rapprochement de lecture entre le registre pilote et sa projection comptable SQL historique. Le registre pilote reste la seule source de reference; aucun posting dans `accounting.journal_entry`, aucune ecriture HTTP vers la cible, aucune bascule de production. Les modules, migrations, Cloudinary et Sage existants sont conserves.

## Changements

- Le backend valide chaque ecriture et ligne approuvee via le moteur existant, compare l'identite source, journal, exercice, date, numero, piece, contrepassation, compte, libelles, montants decimaux et references auxiliaires avec les champs de la projection scellee. Les comptes, montants et cardinalites sont controles, meme si les totaux generaux concordent.
- `read_snapshot` exige le plan source. La preuve et la page sont lues dans la meme transaction PostgreSQL REPEATABLE READ READ ONLY; le role lecteur, sa base, son perimetre RLS et l'absence du registre pilote sont controles. Le pilote est relu avec controle des droits, revision et empreinte apres la lecture SQL. Le lecteur normalise historique utilise egalement `indexed_read` et `Cache-Control: no-store`.
- Une tentative de publication repetee d'une projection historique ne signale plus un succes si son contenu diverge. Les projections communes avec axes utilisent toujours leur propre recette de verification.
- L'ecran `Projection comptable SQL` exige une preuve, affiche les compteurs verifies, et fixe toutes les pages suivantes a la revision/empreinte de la premiere. En cas d'erreur, le tableau est efface. Le bouton Actualiser reinitialise le contexte.
- La preuve porte sur les champs historiques projetes; elle ne certifie pas les IDs numeriques des references cibles, ni les axes analytiques, les budgets ou le journal officiel normalise. Ces perimetres restent sous la recette unifiee dediee hors HTTP.

## Utilisation

Aucune nouvelle variable `.env`. Ne pas mettre les identifiants lecteurs dans GitHub. Le lecteur historique reste desactive sans `DIAVIFIN_ENABLE_LEDGER_PROJECTION=1` et une configuration privee `DIAVIFIN_LEDGER_READER_CONFIG` contenant une URL de lecteur de recette par dossier (groupe `diavifin_ledger_projection_reader`, TLS verify-full a distance). Respecter le guide RC26 et les migrations 019/020. Ne pas utiliser le role proprietaire Neon comme lecteur. N'utiliser que des donnees synthetiques. Le registre pilote est la source actuelle.

Dans le journal comptable du dossier, ouvrir le lien Projection SQL. `GET /api/collab/workspaces/{wid}/ledger-projection` renvoie `reconciliation`, `source_of_truth=pilot_register`, `production_authorized=false`, et les lignes paginees. Les parametres `expected_revision` et `expected_sha256` doivent etre fournis ensemble si l'on fixe le contexte de lecture. HTTP 409 en cas d'ecart ou de revision perimee; HTTP 503 si la cible n'est pas disponible; 403/404 pour les habilitations; aucune donnee de projection en cas de refus. Une ancienne interface peut ignorer les nouveaux champs, mais la nouvelle interface exige la preuve. Le nouvel argument interne `plan` de `read_snapshot` est obligatoire.

## Verification

`python tests/test_ledger_bridge_rc26.py` : API pilote reelle, adaptateur cible SQLite jetable; huit mutations rejetees, retours idempotents verifies, pagination et controle d'acces. `python tests/smoke_ledger_projection_rc26.py` : Chromium avec transport HTTP simule (aucun serveur distant). Les tests historiques sont inclus dans la recette generale et le workflow GitHub. Le rapport `docs/CLOUD9_TEST_RESULTS.json` enumere les tests effectivement executes.

## Limites et suites

Aucune migration SQL nouvelle; l'inventaire et les relations du schema cloud7 restent en vigueur. Les comparaisons sont effectuees a chaque page, donc cout lineaire selon le nombre de lignes du dossier; une mesure sur gros dossiers PostgreSQL est necessaire avant tout deploiement. Pas de test reel PostgreSQL/Neon/Cloudinary/Sage dans cet environnement. Recette PostgreSQL cloud8 et verification des identifiants cibles/axes, journal SQL transactionnel cloud4, workflows parametrables et bascule restent a finaliser. NO-GO production.
