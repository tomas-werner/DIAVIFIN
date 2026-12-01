# DIAVIFIN V3.0 RC32.5A-cloud3 - projection comptable et controle Sage

**Recette synthetique uniquement. NO-GO production.** Suite de cloud2. Le registre pilote reste la source de reference, y compris les validations, les documents et les historiques. Cette version n'effectue ni bascule de production, ni envoi natif a Sage, ni comptabilisation officielle.

## 1. Installation et configuration

Conserver le `.env` et les deux cles de chiffrement existantes. Ne pas copier les secrets dans GitHub. Installer les dependances avec `INSTALL_WINDOWS.bat` ou `bash INSTALL_LINUX.sh`. Le diagnostic hors ligne ne necessite aucun compte Cloudinary ni aucune connexion Neon. Il necessite une archive `.dfb` compatible cloud2 et ses cles d'origine.

Creer un repertoire de travail prive sur volume chiffre (permissions 0700 sous Linux; ACL privee et BitLocker ou equivalent sous Windows). Les repertoires d'archive et de travail doivent etre distincts. Conserver les cles de chiffrement en dehors de ces deux volumes. Les fichiers temporaires contiennent des donnees en clair et sont supprimes a la fin d'une execution normale, sans garantie d'effacement physique. Apres une interruption brutale, inspecter le volume prive.

## 2. Diagnostic de projection depuis la sauvegarde

Exemple PowerShell a adapter aux chemins et a l'identifiant reel du dossier de **recette fictive** (identifiant dans `/api/collab/workspaces` ou URL du dossier) :

```powershell
.venv\Scripts\python.exe -m backend.cloud_projection --archive "D:\DIAVIFIN-backups\recette-001.dfb" --scratch "E:\DIAVIFIN-scratch" --workspace "ID_DOSSIER_RECETTE" --report "D:\DIAVIFIN-backups\projection-001.json" --recipe-only
```

Linux : remplacer le lanceur par `.venv/bin/python`, utiliser des chemins absolus. Le dossier parent du rapport doit exister et etre prive. Le fichier de rapport doit etre nouveau. Ne pas publier ce fichier dans GitHub : les montants et empreintes sont des informations internes.

Le diagnostic authentifie et dechiffre la sauvegarde, verifie les 19 tables et les preuves du registre, epingle l'identifiant et l'empreinte de la revision source, puis construit le plan commun existant. Il distingue les lignes projetees, archivees, non couvertes ou exclues du journal controle. Le rapport contient les montants exacts des ecritures approuvees, les liens facture/ecriture, les metadonnees restant a traiter, et la partition Sage (non reservees, lots en attente, retours attestes). Les evenements Sage entrants et les decisions de rapprochement sont comptabilises separement. Les attestations prouvent le rapprochement interne, pas une transmission ou une livraison reelle par Sage. Le registre actuel des ecritures controlees et des echanges est limite au MAD.

## 3. Recette PostgreSQL reelle automatisee, en local ou sur GitHub

Le profil `cloud-projection` de l'orchestrateur RC30.1 cree un cluster PostgreSQL 16 de recette local, une cible synthetique isolee, installe le schema normalise et ses migrations, projette une archive fictive, verifie les montants et references puis supprime uniquement son propre cluster. Aucune URL Neon privee n'est utilisee par ce profil. Installer Docker local, psql, Node, bash et les dependances PostgreSQL. Lancer depuis le projet :

```bash
python tools/recipe_postgres_rc301.py --profile cloud-projection --execute --report /chemin/prive/neuf/cloud3-postgres.json
```

Sur GitHub, `.github/workflows/postgres-rc301.yml` inclut le profil dans la recette complete. Le workflow `cloud2-recipe.yml` execute aussi le nouveau test local. Les executions GitHub et PostgreSQL n'ont pas ete lancees dans l'environnement de construction de cloud3. Voir `docs/CLOUD3_TEST_RESULTS.json`.

## 4. Option manuelle : cible normalisee Neon de recette

Seulement apres la recette automatisee et avec donnees synthetiques : creer une troisieme base distincte, par exemple `diavifin_test_normalized_cloud`. Ne pas utiliser la base pilote ou de restauration. Une base vide sans schema ne suffit pas : faire preparer par l'administrateur SQL la fondation et les migrations exactes du profil `cloud-projection` jusqu'a 024, avec les contraintes et privileges de recette. Le lanceur ne cree aucun schema normalise automatiquement. Certains scripts historiques de recette necessitent des privileges d'administration ; la compatibilite des roles et migrations avec Neon reste a verifier. Ne pas modifier la securite du service pour forcer l'installation.

Ajouter localement dans `.env` (jamais dans GitHub) :

```dotenv
DIAVIFIN_NORMALIZED_DATABASE_URL=postgresql+psycopg://USER:PASSWORD@HOST/diavifin_test_normalized_cloud?sslmode=verify-full&sslrootcert=system&channel_binding=require
```

Conserver `DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST=1` exclusivement pour la recette. Adapter certificat CA/libpq. La cible doit etre dediee, avec PostgreSQL 15+ et UTF8, sans registre pilote, et sans organisations existantes. Ne connecter aucun autre processus a cette cible pendant la recette. Apres le diagnostic hors ligne, utiliser la valeur exacte `source_state_sha256` du rapport, un nouveau nom de rapport et les memes chemins et dossier :

```powershell
.venv\Scripts\python.exe -m backend.cloud_projection --archive "D:\DIAVIFIN-backups\recette-001.dfb" --scratch "E:\DIAVIFIN-scratch" --workspace "ID_DOSSIER_RECETTE" --report "D:\DIAVIFIN-backups\projection-002.json" --recipe-only --apply-synthetic --expected-state-sha256 "EMPREINTE_DU_RAPPORT"
```

Une transaction de recette unique reutilise la projection existante, avec verification des montants, references, liens analytiques et budgetaires. Apres commit, une seconde lecture SQL independante reconcilie le manifeste et le journal projete. Cette lecture ne recertifie pas toutes les valeurs commerciales. Si cette seconde lecture echoue, la cible peut etre deja remplie : le rapport annonce `committed_recipe_readback_failed`; ne pas relancer ni effacer automatiquement. En cas de coupure reseau au commit ou d'echec de publication du rapport, verifier la cible avant toute nouvelle tentative. La commande refuse une cible deja remplie. Aucune ecriture officielle n'est creee. L'archive et le pilote ne sont pas modifies.

## 5. Etapes restantes

- Executer et analyser la recette PostgreSQL locale et Neon, dont le nouveau profil.
- Tester le stockage Cloudinary authentifie et la restauration Neon reelle.
- Completer la couverture des donnees non projetees et des metadonnees (tous types de societes, regles comptables sectorielles a valider).
- Developper les ecritures normalisees transactionnelles et leur validation, avant toute bascule.
- Identifier la version exacte de Sage, les interfaces officiellement supportees, le mapping et le traitement des rejets/reprises. Le flux actuel reste un echange neutre controle, pas un connecteur natif.
- Recette multisociete, securite, performances et validation metier ecrite avant production.
