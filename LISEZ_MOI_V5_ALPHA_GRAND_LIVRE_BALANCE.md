# DIAVIFIN V5.0 Alpha — Grand livre et balance normalisés

**NO-GO production.** Lot ajouté au projet V5.0 Alpha Numérotation Écritures récupéré dans la bibliothèque. Le build applicatif reste `4.0-rc22`. Aucun fichier SQL historique sous `database/` n'est modifié. Aucun déploiement GitHub/Neon ni connexion à des données réelles.

## Nouveau contrat de lecture

`cloud4.ledger_report(company_id, fiscal_year_id, start_date, end_date)` : une fonction en lecture métier exclusivement, autorisée aux analystes, responsables, directeurs et auditeurs ayant une identité Cloud4 active et accès à la société. Un rôle PostgreSQL distinct `diavifin_v5_ledger_reader` est nécessaire, sans accès direct aux tables. Les contrôles et les calculs sont effectués sur `core.fiscal_year`, `core.period`, `accounting.account`, `accounting.journal`, `accounting.journal_entry` et `accounting.journal_line`, avec les clés composées par société. Les accès et le verrou société suivent la recette existante.

- Grand livre : lignes validées et comptabilisées de l'intervalle inclusif, par compte, date, ID écriture et numéro de ligne. Montants et solde progressif signés exacts, exprimés en chaînes décimales MAD (deux décimales). Le solde initial est calculé avec les mouvements du même exercice précédant la date de départ.
- Balance à six colonnes monétaires : solde d'ouverture débiteur/créditeur, mouvements débit/crédit, solde final débiteur/créditeur. Les comptes validés sans mouvement apparaissent avec zéro. Les comptes ayant une activité passée restent dans le rapport même si leur référentiel n'est plus actif.
- Les brouillons, écritures soumises et rejetées ne sont pas inclus. Les incohérences d'écriture comptabilisée (lignes absentes ou non validées, déséquilibre, statut inversé historique, exercice incohérent) font échouer le rapport au lieu d'être masquées. Les clôtures n'interdisent pas la lecture.
- Les ouvertures d'exercice doivent être matérialisées par des écritures d'à-nouveaux validées : ce lot ne reconstruit pas les soldes des exercices antérieurs et ne prouve pas l'exhaustivité des à-nouveaux. Il n'est pas un arrêté comptable CGNC certifié. Les libellés de compte/journal sont ceux du référentiel courant. Aucune conversion de devise ni aucun filtre analytique. Le rapport est limité à 10 000 lignes validées depuis le début de l'exercice et 10 000 comptes ; le dépassement provoque une erreur, pas une troncature.
- Le backend contrôle les identités, dates, ordre des lignes, cohérence des soldes et égalité débit/crédit en centimes entiers avant de restituer le rapport. Pas de modification des écritures.

## Recette uniquement

Installer le script après `v5_numbered_journal` et avant les fixtures, sur le profil Cloud4 isolé déjà prévu par le projet. Le nom de la base doit respecter la convention `diavifin_test_normalized_cloud4` et elle doit être neuve au moment de l'installation. **Ne pas exécuter sur la base de production, le registre pilote, ni une branche comportant des données réelles.** Le kit SQL est un complément aux lots précédents, non une installation autonome.

```sh
python tests/test_normalized_ledger_report_v5alpha.py
python -m tools.recipe_postgres_rc301 --execute --profile cloud-journal
python -m backend.normalized_ledger_report --recipe-only --input integrations/neutral/v5_ledger_report/02_REPORT.example.json
```

La dernière commande exige une connexion de recette individuelle et des identifiants de société/exercice synthétiques réels. Ne pas enregistrer les secrets de connexion dans Git. Le CLI est une lecture métier ; l'installation crée une fonction et un rôle. Le profil de recette intégré prépare des données synthétiques, teste l'isolation des sociétés, les droits, les statuts, les soldes et le périmètre des dates.

## Résultat de vérification de cette livraison

- Test Python local du nouveau contrat : PASS (37 cas invalides rejetés, réconciliation des lignes et soldes, exactitude décimale, simulations d'isolation et de permissions, marqueurs statiques SQL).
- Test Python local de numérotation existant : PASS (46 cas invalides rejetés).
- PostgreSQL physique : NON EXÉCUTÉ (pas de serveur PostgreSQL ni de Docker accessible ici). Les scripts PL/pgSQL ne sont donc pas validés par un moteur réel et le scénario physique est fourni, pas certifié. Pas de recette frontend ni HTTP pour ce lot.
- Étape suivante : recette physique, contrepassation liée à l'original (écriture opposée, approbation séparée, protection contre l'amendement divergent et doubles annulations), clôtures et à-nouveaux, raccordement frontend, puis validation globale Neon/GitHub avant mise en production.

## V5.1 — Balance mensuelle issue du grand livre

Depuis la racine du projet, sur une base Cloud4 de recette déjà configurée avec un lecteur habilité, exécuter

    python -m backend.normalized_ledger_report --recipe-only --input integrations/neutral/v5_ledger_report/02_REPORT.example.json --monthly-balance

Adapter la copie du fichier de demande à la société et à l’exercice de test. Pour obtenir janvier et février 2028, utiliser les dates 2028-01-01 et 2028-02-29. L’option accepte de 1 à 12 mois civils d’un même exercice. Les premier et dernier mois respectent les dates inclusives demandées. Sans cette option, le format historique reste inchangé.

Le résultat JSON contient une liste months. Chaque période contient les lignes balance et les totaux totals. Les montants sont des chaînes en MAD à deux décimales. Conserver les identifiants et les codes de comptes en texte. Les comptes sans mouvement restent visibles. Pour cumuler plusieurs mois, additionner uniquement les mouvements et reprendre l’ouverture du premier mois et la clôture du dernier.

Le calcul utilise une seule lecture du grand livre rapproché. Les plafonds du rapport source restent applicables à l’ensemble de la demande. L’option --opening-columns conserve le traitement des à-nouveaux validés. Cette commande de recette ne modifie aucune écriture.
