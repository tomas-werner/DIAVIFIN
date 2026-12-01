# DIAVIFIN V3.0 RC32.5A-cloud4 - journal normalise transactionnel

**NO-GO production. Donnees synthetiques exclusivement.** Suite de cloud3. Le registre pilote reste la source de reference. Aucune route HTTP nouvelle, aucune bascule automatique, aucun envoi Sage. Le schema 025 est reserve a une base de recette cloud4 distincte; ne pas le lancer sur la cible de projection cloud3, la base pilote, ou une base contenant des donnees d'entreprise.

## 1. Ce qui est ajoute

La migration `database/migrations/025_cloud4_transaction_recipe.sql` reutilise les tables `accounting.journal_entry`, `accounting.journal_line`, `core.period`, `core.fiscal_year`, `core.company_access` et `audit.change_log`. Pas de deuxieme journal. Le schema auxiliaire `cloud4` conserve les identites SQL, demandes, decisions et clotures.

- `cloud4.submit` : une seule transaction pour la demande, l'entete et les lignes; MAD, deux decimales, debit/credit exclusifs, montants positifs, au moins deux comptes distincts, equilibre exact, comptes et journal valides dans la societe. Les requetes identiques du meme auteur retournent le meme identifiant; les reutilisations conflictuelles et numeros dupliques sont refuses.
- `cloud4.inspect` : consultation de la demande et de sa version par un utilisateur habilite.
- `cloud4.decide` : approbation/rejet motive, separation auteur/validateur, refus d'une version obsolete, comparaison du contenu soumis avec les lignes SQL, validation atomique. `posted` designe uniquement une ecriture de recette. Les triggers existants protegent les ecritures postees.
- `cloud4.close_period` : cloture motivee par la direction, refus si des brouillons ou demandes sont en attente dans l'intervalle; les dates couvertes par une periode ou un exercice clos restent bloquees, meme via une autre periode chevauchante. Pas de reouverture automatique.
- Les fonctions ecrivent sous le verrou de generation RC26.1 par societe. La recette prevoit des tests de concurrence (soumission, decision et cloture). La gestion d'une panne reseau au commit doit passer par `inspect`; ne pas soumettre une nouvelle cle pour la meme operation.

Les acteurs sont identifies par `session_user` associe a `core.app_user`; les roles sont derives de `organization_member` et `company_access`. Le groupe SQL `diavifin_cloud4_operator` ne recoit que l'execution des quatre fonctions publiques du schema auxiliaire. Ne jamais lui donner de droits directs, de proprietaire, d'administration ou de groupe supplementaire privilegiant les tables. Le proprietaire de la migration et l'administrateur de recette restent de confiance. Les modifications concurrentes par un administrateur hors fonctions ne font pas partie du contrat. L'identification SQL individuelle ne remplace pas la future authentification FastAPI et MFA.

## 2. Recette locale (priorite, aucune nouvelle base Neon necessaire maintenant)

Installer Docker local, psql, Node, bash et `backend/requirements-postgres.txt` avec httpx. Depuis le projet :

```bash
python tests/test_cloud_journal_rc325a.py
python tools/recipe_postgres_rc301.py --profile cloud-journal --execute --report /chemin/prive/neuf/cloud4-postgres.json
```

Le premier script verifie la saisie JSON et les gardes de configuration sans SQL. Le second lance le profil PostgreSQL 16 avec fondation, migrations 016 a 025, fixtures synthetiques, logins distincts, essais negatifs, trois courses concurrentes et lecture physique des ecritures. Il supprime seulement son propre cluster Docker. Aucun secret Neon ou Cloudinary n'est utilise. Les memes tests sont inclus dans le workflow PostgreSQL GitHub existant. Verifier le rapport et les journaux prives; ne pas publier de donnees de societe. L'execution SQL reelle n'est pas attestee par le test hors ligne.

## 3. Client de recette (apres validation SQL)

`backend/cloud_journal.py` fournit un client CLI, sans route web. L'administrateur cree les logins synthetiques et affecte explicitement les droits comme dans les fixtures de `tests/test_cloud_journal_rc325a.py`. Les roles fixes du prototype sont analyst (saisie), reviewer/director (decision), director (cloture), auditor (lecture). Un auteur ayant aussi le role reviewer ne peut pas s'approuver. Les circuits parametrables par operation et societe, les delegations et les controles MFA du pilote ne sont pas encore raccordes a ce client.

Pour des essais durables, une cible *dediee et synthetique* de nom `diavifin_test_normalized_cloud4` peut etre preparee separement par un administrateur qualifie, apres verification des migrations et privileges sur PostgreSQL local. La creation de roles et les privileges Neon necessaires restent a valider. Ne pas donner une URL de proprietaire au client. Ne pas activer ce client en production.

```dotenv
DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST=1
DIAVIFIN_CLOUD4_DATABASE_URL=postgresql+psycopg://OPERATOR:PASSWORD@HOST/diavifin_test_normalized_cloud4?sslmode=verify-full&sslrootcert=system&channel_binding=require
```

Laisser cette variable vide jusqu'a la validation locale. Conserver les autres variables et cles existantes. Chaque utilisateur de recette utilise son propre secret, hors GitHub. Les identifiants, les IDs et les chemins suivants sont fictifs; adapter aux fixtures. Exemple de fichier JSON prive `saisie-fictive.json` :

```json
{"company_id":1,"request_id":"OD-TEST-1","journal_id":1,"period_id":1,"accounting_date":"2026-01-15","entry_number":"OD-001","label":"Recette vente fictive","lines":[{"account_id":1,"label":"Debit banque","debit":123.45,"credit":0},{"account_id":2,"label":"Credit produit","debit":0,"credit":123.45}]}
```

Utiliser le login analyste pour la saisie; le login reviewer pour inspecter et decider; le login director pour cloturer. Remplacer les IDs et la version par les valeurs observees. Aucune saisie de donnees reelles. Les sorties d'inspection contiennent le detail synthetique et doivent rester privees.

```bash
python -m backend.cloud_journal --recipe-only submit --input saisie-fictive.json
python -m backend.cloud_journal --recipe-only inspect --company 1 --request OD-TEST-1
python -m backend.cloud_journal --recipe-only decide --company 1 --request OD-TEST-1 --version 1 --decision approve --reason "Controle fictif"
python -m backend.cloud_journal --recipe-only close-period --company 1 --period 1 --reason "Cloture fictive"
```

Sur Windows, utiliser `.venv\Scripts\python.exe` et, sur Linux, `.venv/bin/python`. En cas de rejet, lire le statut, ne pas contourner les gardes. Une decision explicite de rejet est conservee; une erreur SQL annule la transaction. La correction consiste pour le moment a une nouvelle demande distincte, sans reutiliser le numero du brouillon rejete. Les ecritures postees ne sont pas modifiables; les contrepassations liees, les mouvements analytiques, les devises et la numerotation legale restent a qualifier dans cette API. La migration ne certifie pas le CGNC et ne choisit pas un plan sectoriel.

## 4. Reste a faire

- Executer la recette PostgreSQL reelle et corriger les anomalies eventuelles avant tout usage externe.
- Verifier Neon et Cloudinary, leurs droits, restauration et quotas; le registre pilote reste canonique.
- Completer le journal normalise : contrepassations et pieces, analytique, workflows par operation, verrou annuel et controles de cloture, mise en coherence avec le registre et les autres modules.
- Raccorder FastAPI et l'interface existante apres validation du modele et des habilitations; ne pas donner un login de proprietaire au serveur.
- Sage : mapping versionne, identites externes, reprises et rejets; identifier l'edition de Sage et les interfaces supportees avant integration native.
- Tests multisocietes complets et validation metier/CGNC, puis decision de bascule. Aucune production autorisee.
