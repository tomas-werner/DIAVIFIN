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

```sh
export DIAVIFIN_RECIPE_NO_DOTENV=1 DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST=1
python -m backend.pilot_transfer --source /srv/diavifin-private/synthetic-v51/data/recipe.sqlite3
# Seulement apres controle de la cible vide et accord de recette :
python -m backend.pilot_transfer --source /srv/diavifin-private/synthetic-v51/data/recipe.sqlite3 --apply-synthetic --preinstalled-empty
```

Verifier le rapprochement exact des 19 tables et zero session transferee.
Configurer les cles originales et les certificats dans les chemins prives
attendus par `deployment/neon-host.env.example`. Executer ensuite les controles
et le lancement prive de [DEPLOIEMENT_V5.md](DEPLOIEMENT_V5.md), sans port public.
Le transfert effectif, le TLS depuis l'hote, la recette metier, les restaurations
reelles et la decision de production restent des portes independantes.
