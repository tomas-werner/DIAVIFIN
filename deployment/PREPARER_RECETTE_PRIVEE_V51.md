# DIAVIFIN V5.1 - Preparation hors ligne de la recette privee

**Recette fictive uniquement. NO-GO production.** Ce generateur prepare un
registre collaboratif a 19 tables, et non le modele normalise a 162 tables.
Il ne contacte ni Neon, ni Cloudinary, ni Backblaze et ne demarre aucun serveur.

## Generer sur l'hote de recette

Sur Linux, utiliser le code du candidat Git exact et un volume chiffre.
Installer les dependances de recette dans un environnement virtuel (y compris
`httpx`, requis pour TestClient). Creer un parent prive 0700, appartenant au
compte operateur. L'enfant `synthetic-v51` ne doit pas deja exister.

```sh
umask 077
python -m pip install -r backend/requirements-cloud.txt 'httpx>=0.27,<1'
python -m tools.v51_prepare_private_recipe --synthetic-only --destination /srv/diavifin-private/synthetic-v51
```

Le generateur isole la configuration et refuse une destination existante,
relative, liee, non privee ou dans Git. Il cree cinq comptes fictifs (admin,
analyste, responsable, direction, second analyste hors dossier), deux dossiers
isoles, un exercice 2027, douze periodes, un projet et des references CGNC.
Le budget synthetique de 1 200 MAD est en brouillon avec douze lignes et trois
acteurs distincts pour le circuit budgetaire. Ce n'est pas une validation MPI.
Il verifie le MFA, les politiques explicites, la separation des dossiers,
le plan de transfert et la sauvegarde chiffree restauree. Aucune session active
n'est conservee. Les mots de passe et secrets TOTP sont aleatoires et ne sont
pas imprimes; les cles du coffre et de sauvegarde sont distinctes.

## Contenu prive genere

- `data/recipe.sqlite3` : source verifiee, jamais a ajouter a Git.
- `keys/archive.key` et `keys/backup.key` : conserver les cles originales,
  avec des copies protegees separees. Ne jamais regenerer sur une reprise.
- `credentials/passwords.json` et `credentials/totp.json` : distribuer de
  facon privee aux acteurs de recette; isoler les facteurs et faire enroler
  les utilisateurs sur leurs propres authentificateurs avant une ouverture.
  Ne jamais envoyer ces fichiers par chat, CI ou Git. Les comptes restent
  strictement fictifs, sans reutilisation en production.
- `backups/<run-id>/snapshot.dfb` : sauvegarde chiffree authentifiee et restauree.
- `report.json` : resultats agreges, sans secrets.

En cas d'echec, ne pas utiliser un dossier partiellement prepare. Conserver
les preuves en prive et recommencer dans un nouveau chemin. Aucun effacement
ou ecrasement automatique. Le mode 0700/0600 ne prouve pas le chiffrement du volume.

## Etape distincte : transfert Neon

Seulement avec une base de recette preinstallee vide, arretee, dediee au
registre pilote (19 tables) et un acces direct restreint TLS verify-full.
Configurer `DIAVIFIN_MIGRATION_TARGET_URL` et `DIAVIFIN_ARCHIVE_KEY_FILE` dans
l'environnement prive, avec la cle originale du dossier genere. Ne jamais
utiliser la base normalisee ou un identifiant administrateur.

### Compte de transfert distinct

Le transfert distant preinstalle exige un LOGIN de migration non proprietaire,
avec les seuls droits de table SELECT, INSERT et MAINTAIN sur PostgreSQL 18.
PostgreSQL 16 exige UPDATE au lieu de MAINTAIN pour le verrou exclusif : ce
privilege est temporaire, reserve au chargeur de recette, jamais au compte
applicatif sur la table des politiques. Pas de DELETE, TRUNCATE, TRIGGER,
REFERENCES, delegation de droits, CREATE ou TEMP. Aucun role privilegie herite.

Pour le projet Neon de recette, le groupe NOLOGIN
`diavifin_v51_pilot_migration` doit etre distinct de `rc072_pilot_runtime`.
Un exploitant habilite cree un LOGIN temporaire non proprietaire sur la branche
de recette, lui attribue ce groupe avec heritage (sans SET ROLE) et definit son
mot de passe par un canal prive, hors Git/CI/chat. Le groupe doit etre limite
aux 19 tables de la base de recette vide. Verifier aussi les autres bases
accessibles et l'absence de droits provenant de PUBLIC. Ne jamais utiliser un
compte proprietaire pour executer le transfert. Le test `current_user =
session_user` reste obligatoire. La cle originale du coffre reste sur l'hote.
Une fois le rapprochement termine, desactiver le LOGIN et retirer les droits
et appartenances temporaires avec l'exploitant avant le lancement applicatif.
Le compte de service permanent conserve exactement ses propres droits.

```sh
export DIAVIFIN_RECIPE_NO_DOTENV=1 DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST=1
python -m backend.pilot_transfer --source /srv/diavifin-private/synthetic-v51/data/recipe.sqlite3
python -m backend.pilot_transfer --check-target
# Seulement apres controle de la cible vide et accord de recette :
python -m backend.pilot_transfer --source /srv/diavifin-private/synthetic-v51/data/recipe.sqlite3 --apply-synthetic --preinstalled-empty
```

Le diagnostic --check-target doit retourner empty_target_preflight_passed.
Il utilise une transaction READ ONLY et ne reserve pas la base : aucune
ecriture, aucun verrou exclusif, aucune validation de la source. Il refuse
un proprietaire, un compte applicatif, une base non vide ou un schema different.
Pour une cible distante, l'URL doit inclure sslmode=verify-full et
channel_binding=require, sans pooler. Le transfert repete ensuite les
controles sous verrous exclusifs. Conserver les rapports sans URL ni secrets.
Verifier le rapprochement exact des 19 tables et zero session transferee
avant l'ouverture, avec le controle independant suivant :

```sh
python -m backend.pilot_reconciliation --source /srv/diavifin-private/synthetic-v51/data/recipe.sqlite3
```
Configurer les cles originales et les certificats dans les chemins prives
attendus par `deployment/neon-host.env.example`. Executer ensuite les controles
et le lancement prive de [DEPLOIEMENT_V5.md](DEPLOIEMENT_V5.md), sans port public.
Le transfert effectif, le TLS depuis l'hote, la recette metier, les restaurations
reelles et la decision de production restent des portes independantes.

## Lanceur de reprise integre (V5.1)

Le lanceur `tools.v51_private_recipe_runner` encapsule les quatre etapes
existantes. Il ne provisionne aucun serveur, ne cree aucun compte SQL,
n'active aucun role, ne modifie aucun ACL et ne lance pas l'application.
Utiliser un checkout Git propre (aucun fichier non suivi hors fichiers
ignores), un compte non-root et un venv Python 3.11+ sur volume chiffre.

L'exploitant renseigne **independamment** le SHA complet valide par CI, le
hostname direct de la branche Neon de recette, la base `diavifin_test_*`
et le LOGIN temporaire. Ces identifiants de cible ne sont pas figes dans Git.
Le mot de passe reste dans `DIAVIFIN_MIGRATION_TARGET_URL` injecte par le
gestionnaire de secrets de l'hote, jamais sur la ligne de commande. Les
variables ci-dessous ne contiennent pas le mot de passe.

```bash
# Variables CANDIDATE_SHA, RECIPE_HOST, RECIPE_DB et LOADER_ROLE :
# renseigner depuis le candidat approuve et la console Neon de recette.
# Le parent de RECIPE_DIR doit exister, appartenir a l'operateur et etre 0700.
RECIPE_DIR=/srv/diavifin-private/synthetic-v51
args=(--candidate-sha "$CANDIDATE_SHA" --destination "$RECIPE_DIR" --confirm-encrypted-volume)
target=(--expected-host "$RECIPE_HOST" --expected-database "$RECIPE_DB" --expected-role "$LOADER_ROLE")

python -m tools.v51_private_recipe_runner prepare "${args[@]}"
# Apres validation de l'isolation du LOGIN et injection privee du DSN :
python -m tools.v51_private_recipe_runner check-target "${args[@]}" "${target[@]}"
# Uniquement apres succes des recettes du SHA, accord operateur et cible arretee :
python -m tools.v51_private_recipe_runner transfer "${args[@]}" "${target[@]}" --approve-transfer
# Rapprochement independant, sans nouveau transfert :
python -m tools.v51_private_recipe_runner reconcile "${args[@]}" "${target[@]}"
```

La confirmation du chiffrement et l'accord de transfert sont des attestations
de l'exploitant, pas des controles automatiques de l'hote ou des ACL d'autres
bases. La commande transfer effectue aussi le rapprochement. En cas d'echec
apres le commit, inspecter et rapprocher la cible sans reessayer le transfert.
Les sorties JSON agregees n'incluent ni DSN ni cle. Conserver les preuves dans
le volume prive. Aucun GO production n'est emis par ce lanceur.
