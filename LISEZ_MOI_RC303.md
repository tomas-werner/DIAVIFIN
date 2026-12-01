# DIAVIFIN V3.0 RC30.3 — Performances, sauvegardes et PRA

**Candidat de recette, NO-GO production.** Cette livraison conserve le registre pilote à 19 tables et le modèle normalisé (145 tables, 713 clés étrangères selon l'inventaire statique RC30.1). Aucune migration physique, aucune connexion à Sage ou Avialux, aucune donnée MPI modifiée.

## Nouveautés

- `backend/backup_job.py` : outil Linux de recette SQLite (création, contrôle de fraîcheur, nouvelle restauration de contrôle). Le lot n'est publié qu'après vérification de la restauration et révocation des sessions dans la copie. Le lot contient un fichier chiffré AES-256-GCM et un reçu JSON sans contenu comptable. Verrou non bloquant, publication atomique dans un répertoire privé, pas d'écrasement ni de purge automatique. La sauvegarde en ligne SQLite de RC4 est réutilisée. Les fichiers temporaires en clair restent dans le répertoire de travail privé explicitement choisi.
- `deployment/diavifin-backup.recipe.service.example` et `.timer.example` : exemples non installés de planification nocturne Linux. L'opérateur doit adapter le compte de service et les chemins.
- `tests/test_load_rc303.py` : mesure reproductible des latences et des collisions sur le pilote SQLite, API HTTP en processus, données fictives. Vérifie également l'utilisation de l'index de périmètre pour une requête échantillon.
- `database/RC303_performance_readonly.sql` : diagnostic PostgreSQL en lecture seule (tailles, statistiques de scans, clés étrangères sans préfixe B-tree complet). Aucun index créé automatiquement ; script préparé, non exécuté dans cet environnement.
- Centre d'exploitation : lien d'information vers la recette CLI. Les sauvegardes ne sont ni déclenchées ni surveillées en temps réel depuis le navigateur.

## Recette de sauvegarde (Linux)

Utiliser une copie de recette SQLite, jamais une base de production ; prévoir deux répertoires distincts, appartenant au compte qui lance la recette, en mode 0700, sur des volumes protégés/chiffrés. Le chiffrement réel des volumes relève de l'opérateur. Les deux clés indépendantes de 32 octets sont hors des répertoires de sauvegarde et de travail, protégées en mode 0600. Préparer une copie sécurisée des clés dans un coffre distinct ; leur perte rend la restauration impossible. Ne jamais les déposer dans Git ou les transmettre avec l'archive.

Les chemins suivants sont des exemples à remplacer par des chemins absolus dédiés. Renseigner les clés de recette, déjà provisionnées, par variables d'environnement :

```bash
export DIAVIFIN_ARCHIVE_KEY_FILE=/etc/diavifin-recipe/keys/archive.key
export DIAVIFIN_BACKUP_KEY_FILE=/etc/diavifin-recipe/keys/backup.key
python -m backend.backup_job create --recipe-only \
  --source /srv/diavifin-recipe/source/pilot.sqlite3 \
  --repository /srv/diavifin-recipe/backups \
  --scratch /srv/diavifin-recipe/scratch
python -m backend.backup_job status --repository /srv/diavifin-recipe/backups --max-age-hours 24
python -m backend.backup_job reverify --recipe-only \
  --repository /srv/diavifin-recipe/backups \
  --scratch /srv/diavifin-recipe/scratch --run-id ID_DU_LOT
```

Le contrôle `status` vérifie la présence, l'âge et l'empreinte du dernier lot, pas son authentification cryptographique complète ; `reverify` déchiffre, contrôle l'intégrité et restaure une copie temporaire. Un contrôle de fraîcheur échoué renvoie un code non nul. Il n'y a pas de report automatique sur un ancien lot sain si le dernier est altéré. Les répertoires de staging abandonnés sont signalés ; les examiner manuellement, sans suppression automatique. Les délais de fraîcheur mesurés sont indicatifs et ne prouvent pas le RPO de production.

Pour le service systemd, adapter les fichiers `.example`, tester manuellement sur la copie de recette, puis installer et activer le timer par l'administrateur seulement après réception. Horaire proposé : 02:00, heure du serveur ; seuil de fraîcheur proposé : 24 heures. Aucune activation n'a été effectuée. Prévoir une fenêtre sans écritures ou vérifier les conditions WAL et droits SQLite pour un snapshot en ligne. Timeout du service proposé : 15 minutes. Sur Windows, les procédures RC4 antérieures restent disponibles ; le nouveau lanceur est spécifique Linux.

## Plan de reprise (PRA) et continuité (PCA) — procédure proposée

1. Déclarer l'incident, isoler la source et arrêter les écritures ; ne pas relancer une transmission Sage au hasard. Conserver les journaux et la preuve de dernière synchronisation.
2. Rechercher un lot récent avec justificatifs et clés disponibles ; vérifier empreintes et authenticité via une restauration isolée. Conserver l'original et les anciens lots.
3. Contrôler les 19 tables du pilote, les référentiels, les historiques, le coffre, les droits et les politiques de validation ; exiger une nouvelle connexion des utilisateurs. Vérifier également les données externes et les lots Sage avant toute reprise d'envoi.
4. Effectuer un test métier indépendant (journal, balances, pièces, exports). Faire approuver le point de reprise par IT, finance et direction.
5. Bascule réelle uniquement via procédure autorisée, avec plan de retour arrière. Le lanceur ne remplace jamais la source et ne possède aucune action de bascule.

Le PRA PostgreSQL doit couvrir séparément sauvegardes natives, restauration sur instance isolée et éventuel PITR/WAL, plus copie distante protégée, restauration hors site, clés, coffre, configuration et preuves de synchronisation. Les cibles RPO/RTO, rétention, capacité, site de secours et budget restent à valider avec le responsable IT et la direction. La disponibilité réelle ne peut pas être déduite des mesures SQLite.

## Performance et vérifications

```bash
python tests/test_load_rc303.py
python tests/test_backup_job_rc303.py
python run_recipe.py --report /chemin/prive/recette_rc303.json
python tools/recipe_postgres_rc301.py --execute --report /chemin/prive/postgres_rc303.json
```

Le test de charge est une micro-recette à huit éditeurs et 501 enregistrements (500 établissements fictifs + une société). Les latences incluent l'API en processus et les opérations SQLite ; elles n'incluent ni un réseau réel ni TLS, ni charge métier complète. La recette PostgreSQL est bloquée faute de Docker, psql et psycopg. Les 11 profils de recette sont conservés, aucun exécuté. N'optimiser les index normalisés qu'après mesure et validation PostgreSQL. Ne pas considérer les statistiques d'usage d'un index sur une courte fenêtre comme une preuve d'inutilité.

Voir `docs/TEST_RESULTS_RC303.json`, `docs/POSTGRES_STATUS_RC303.json` et `docs/V30_RC303_RELEASE.md`. La recette RC1 navigateur historique interrompue en RC29.3 reste à rejouer. Prochaine priorité : RC30.4, réception générale, registre des écarts et critères Go/No-Go, avec tous les blocages réels maintenus.
