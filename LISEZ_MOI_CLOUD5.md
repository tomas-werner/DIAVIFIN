# DIAVIFIN V3.0 RC32.5A-cloud5 — Supervision des echanges Sage

**Recette synthetique, NO-GO production.** Suite de cloud4. Aucune connexion a Sage,
aucun envoi automatique, aucune comptabilisation officielle. Le pilote reste la source
actuelle de reference; cloud4 reste isole. Aucun nouveau schema SQL ni nouveau secret.

## 1. Integration dans le projet

- `backend/sage_supervision.py` : supervision et calculs de comparaison sans mutation comptable.
- `backend/server.py` : trois routes API en reutilisant authentification, membership,
  revision, droits d'import, et controleur distinct du preparateur pour le retour.
- `frontend/sage_exchange.html` : tableau des exercices et lots, controle des retours,
  referentiel et historique des mappings, rapprochement de balance et export JSON.
- Le circuit existant de reservation et attestation RC28.1, la reception de references
  RC28.3/RC31.5 et l'import historique RC11 sont preserves. Ils sont accessibles depuis
  le centre Sage; aucun nouveau registre parallele et aucune fusion avec Sage.

## 2. Demarrage et configuration

Conserver le `.env` prive, les cles de chiffrement et les URL deja configurees cloud1-4.
Ne pas copier le modele `.env.example` sur un fichier actif. Aucune nouvelle base Neon
ni cle API Sage n'est requise pour cette recette. Pour un essai local SQLite sur donnees
fictives, choisir `DIAVIFIN_DB_MODE=sqlite` et ne pas reutiliser la base active.
Pour Neon suivre la recette existante, sans lever ses garde-fous.

Apres installation des dependances du projet, lancer le lanceur habituel et ouvrir le
centre Sage d'un dossier collaboratif autorise : `/workspace/<id>/sage-exchange`.
L'analyste habilite peut preparer les lots; la comparaison et le diagnostic des retours
sont reserves au reviewer habilite aux imports. Un utilisateur en lecture filtree ou
sans affectation ne peut pas acceder aux routes de supervision.

## 3. Flux sortant et retour

1. Preparer uniquement des ecritures controlees et approuvees, expliciter mapping
   comptes/journaux et dossier, verifier l'absence de doublon dans Sage.
2. Figer le lot et garder son identifiant et son empreinte. Le telechargement ne prouve
   ni transmission ni import. Les fichiers sont neutres, pas un format natif Sage.
3. Si une extraction independante de retour existe, importer son JSON dans l'ecran
   de rapprochement, puis utiliser « Diagnostiquer le retour ». Anomalies detectees :
   ligne absente/inconnue/double, champs divergents, montant invalide, identifiants
   externes ambigus ou reutilises, et empreinte/revision obsolete.
4. Si aucun ecart, le controleur distinct peut utiliser l'attestation existante.
   Le diagnostic seul n'enregistre rien. L'attestation ne certifie pas la comptabilisation.
5. Si erreur ou retour absent : rechercher le lot dans Sage et verifier l'etat externe
   avant toute reprise. Ne jamais reemettre aveuglement ni creer un nouveau lot pour
   les memes ecritures. Aucun rejet d'import natif n'est stocke ici, aucune relance automatique.

## 4. Flux entrant — rapprochement de balance

Le volet RC11 d'import historique et les recus d'evenements externes sont maintenus.
Le nouveau volet compare une extraction neutre de balance Sage au seul journal pilote
controle approuve. Les ecritures non approuvees et les donnees historiques non controlees
sont signalees; elles ne sont pas fusionnees avec la balance. Le rapprochement est
indicatif et n'ecrit ni dans le journal ni dans Sage.

Selectionner une periode cumulative debutant au premier jour de l'exercice; l'arrete
est inclus. La devise de recette est le MAD. Confirmer independance et couverture
(dossier, periode, devise, traitement des a-nouveaux). Les mappings historiques sont
repris sans modification possible; les mappings proposes sont limites a cet apercu,
explicites, bijectifs, et controles par societe. Les identifiants sont disponibles
sous « Referentiel des comptes et mappings historiques ». Aucune assimilation par
simple ressemblance des codes.

Format des mappings complementaires :

```json
[{"source_id":"id-compte-interne-fictif","external_code":"SAGE5141"}]
```

Exemple synthetique de balance neutre (les deux comptes forment une balance equilibree) :

```json
[
  {"external_code":"SAGE5141","opening_debit":"0.00","opening_credit":"0.00","movement_debit":"1000.00","movement_credit":"0.00","closing_debit":"1000.00","closing_credit":"0.00"},
  {"external_code":"SAGE7111","opening_debit":"0.00","opening_credit":"0.00","movement_debit":"0.00","movement_credit":"1000.00","closing_debit":"0.00","closing_credit":"1000.00"}
]
```

Chaque montant est une chaine decimale non negative (deux decimales au maximum),
les soldes initiaux et finaux sont nets (un seul sens), les mouvements sont bruts.
L'equation de solde et les totaux debit/credit sont controles. Aucun arrondi flottant,
aucune tolerance implicite. Les absences de compte ne valent pas zero; l'outil signale
les comptes sans mapping, absents du retour, presents seulement dans l'extraction,
ambigus, ou divergents. Les comptes externes dupliques sont refuses. Les differences
sont calculees DIAVIFIN moins Sage. Plafond : 2000 comptes par balance.

Le rapport JSON inclut la revision du dossier, les references declarees, les montants,
les ecarts, les blocages et les empreintes de la source, requete et resultat. Il ne
constitue ni un recu d'import, ni une signature, ni une attestation persistante. Conserver
le rapport et les extractions dans un espace protege. Recalculer apres tout changement.
Un match de balance n'implique pas que tous les lots ont ete transmis; l'indicateur des
ecritures approuvees non attestees dans Sage reste distinct.

## 5. API et recette

Sous `/api/collab/workspaces/<id>/sage-exchange` :

| Methode | Route | Role minimum | Effet |
|---|---|---|---|
| GET | `/supervision` | editor avec imports | Etats des lots/exercices, references, compteurs entrants |
| POST | `/return-preview` | reviewer avec imports et distinct du preparateur | Diagnostic lie a la revision et l'empreinte |
| POST | `/balance-preview` | reviewer avec imports | Comparaison sans enregistrement |

Les POST exigent le header `X-DIAVIFIN-Request: workspace`. Les routes reprennent les
verrous/revisions du pilote. Aucun nouveau droit, aucune exception au filtrage.

```bash
python tests/test_sage_supervision_cloud5.py
python tests/smoke_sage_supervision_cloud5.py
python tests/test_sage_exchange_rc281.py
python tests/test_external_batches_rc315.py
```

Le smoke navigateur requiert Playwright et Chromium. Rapport : `docs/CLOUD5_TEST_RESULTS.json`.
15 scripts locaux reussis, dont deux tests navigateur. Un script de recette PostgreSQL
Sage RC25 a ete bloque avant execution faute d'environnement de recette reel autorise.
Le workflow GitHub Actions est complete avec trois tests API; il n'a pas ete execute ici.

## 6. Avant un connecteur natif / cloud6

Pour le connecteur Sage, il reste a documenter l'edition exacte et sa version, le mode
d'hebergement et les interfaces accessibles et autorisees, le format d'import/export
reel (journaux, auxiliaires, devises, analytique, TVA), les droits et identifiants
externes stables, puis a valider un dossier de test. Il faudra creer un transport
specifique a cette edition, journaliser les transmissions et retours confirmes,
gerer erreurs et reprises idempotentes, verifier les permissions et la couverture
comptable, sans import automatique avant validation humaine. Les entrees Sage
ne sont pas transformees en nouvelles ecritures par cloud5.

Le deploiement cloud6 devra aussi traiter hebergement HTTPS, isolation et tests
multisocietes, restauration, supervision, migrations SQL et raccordement cloud4.
Les profils PostgreSQL reels, Neon, Cloudinary et Sage natif restent a executer.
Aucune publication GitHub n'a ete effectuee dans cette livraison.
