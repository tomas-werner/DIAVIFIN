# DIAVIFIN V3.0 — RC25, fiabilisation SQL

**Version définitive prévue : DIAVIFIN V3.0.** RC25 est un candidat de recette, pas une mise en production. Les références V2.0 présentes dans les anciennes notes et les identifiants de stockage local sont historiques. Ils ne sont pas renommés aveuglément, pour ne pas casser la compatibilité des brouillons ou des exports. Le titre HTML, le pied de navigation et la version de l'API passent à V3.0 RC25.

## Livrable RC25

- Reprise intacte de RC24 : historique Sage 2023–2026 (10 380 lignes, 109 comptes distincts, 238 références de pièce absentes), balances indicatives, relations par société, et séparation des brouillons et des écritures officielles. L'arrêté Sage 2026 reste au 30 septembre.
- Migration `database/migrations/018_sage_security_RC25.sql` après la migration 017 : deux tables, rôle dédié, politiques RLS sur sept tables, six vues historiques exécutées avec les droits de l'appelant, audit transactionnel de la sélection, protection contre TRUNCATE des historiques et journal d'audit. Les écritures officielles et leur vue de contreparties ne sont pas accessibles au rôle Sage.
- `accounting.sage_reader_scope` rattache un login PostgreSQL à une seule société (`session_user`, pas une variable modifiable par le client). Sans attribution, aucune ligne n'est visible. Il n'y a pas de droits d'écriture du lecteur, ni de droits sur les écritures officielles. Les utilisateurs du registre comptable officiel ne sont pas migrés par cette étape.
- `accounting.sage_selection_event` conserve l'ancien/nouveau lot, l'exercice, la société, la date et les identités de connexion/rôle. Une modification de lot, suppression de sélection ou nouvelle sélection produit un événement ; un no-op n'en produit pas. Les sélections préexistantes reçoivent un événement baseline. L'audit est transactionnel, ne représente pas un visa comptable et n'est pas inviolable face au propriétaire/superutilisateur ; une journalisation externe et des droits administratifs restreints restent nécessaires.
- Les six vues historiques sont `security_invoker` + `security_barrier`, disponibles à partir de PostgreSQL 15. Le choix technique fait évoluer le minimum de la recette normalisée de 14 à 15 ; PostgreSQL 16 est recommandé et déjà configuré dans CI. La recette vérifie la version et l'identité de la base avant toute installation.
- Pas de synchronisation automatique entre le pilote et PostgreSQL normalisé. Le rôle n'est pas attribué automatiquement aux collaborateurs DIAVIFIN. Pour une future connexion serveur, les logins dédiés devront être non privilégiés, sans propriété de table ni autres rôles donnant un accès inter-société ; ils ne devront jamais être partagés entre sociétés. L'attribution de scope doit rester administrative. Les administrateurs restent responsables des droits de connexion et de la rotation des comptes. Aucun identifiant ou mot de passe réel dans ce ZIP.

## Contrôles de recette

| Contrôle | Exécution |
|---|---|
| Reconstitution des quatre sources et des totaux exacts, références et doublons | Test SQLite en mémoire réussi (ne teste pas le DDL PostgreSQL) |
| Navigation et relations SQL, HTML générique et privé, ordinateur et mobile | Réussie |
| Nouvel onglet Recette V3.0, libellé de version et NO-GO | Réussie |
| Filtres, CSV, états indicatifs, rejet des écritures déséquilibrées, brouillons | Réussie sur HTML |
| Import privé serveur, nouveau dossier SQLite | Réussi, aucune écriture Sage postée |
| Régression du registre serveur RC22, partie double, contrepassation, période close et accès | Réussie sur pilote SQLite |
| Contrat API et import/export RC10 ; inventaire DDL et contrats RC12 | Réussis localement (compilation statique, pas exécution PostgreSQL) |
| Migration 018, politiques RLS avec deux sociétés et login sans périmètre, refus d'écriture et d'accès officiel | Test réel préparé, non exécuté |
| Audit PostgreSQL : changement de lot, retrait, non-duplication, rollback, protection contre altération | Test réel préparé, non exécuté |
| Concurrence : insertion de la dernière ligne avant scellement, scellement avant tentative d'insertion (deux connexions, observation du verrou) | Test réel préparé, non exécuté |

Le serveur PostgreSQL/psql et le pilote psycopg ne sont pas disponibles ici ; la tentative de récupération de paquets a échoué sur la résolution DNS. Aucun succès SQL PostgreSQL n'est revendiqué. La CI est configurée mais n'a pas été lancée sur GitHub.

## Exécuter la recette sur une instance isolée

La base doit être **neuve et jetable**, nom `diavifin_test_*`. La migration refuse les autres noms, le schéma pilote, et une version PostgreSQL inférieure à 15. Utiliser uniquement des fixtures synthétiques. Installer Python et `psql`, puis `python -m pip install -r backend/requirements-postgres.txt`. L'administrateur de recette doit pouvoir créer des rôles et installer le socle. Un compte applicatif de production ne doit pas avoir ces droits.

Exemple Linux, après lancement d'une instance PostgreSQL 16 locale et création d'une base vide. Fournir les valeurs adaptées à votre instance ; ne pas utiliser de mot de passe réel dans un script versionné.

```bash
export PGHOST=127.0.0.1 PGPORT=55432 PGUSER=diavifin_test
export PGDATABASE=diavifin_test_rc25
read -rsp 'Mot de passe de la recette : ' PGPASSWORD; echo; export PGPASSWORD
export DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST=1
bash database/recipe_sage_rc25.sh
unset PGPASSWORD DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST
```

La recette inclut les migrations précédentes, les tests d'intégrité RC24 puis RC25. Les données synthétiques immuables sont conservées dans la base jetable ; les logins temporaires sont retirés en fin de test. Pour une reprise MPI, utiliser une **autre instance privée, vide et autorisée**, et le script `private/mpi_rc24_load.sql` après installation du schéma complet ; ne jamais l'exécuter dans une CI publique. La reprise reste un chargement de recette, non la comptabilité réglementaire.

## Feuille de route vers le Go V3.0

| Candidat | Travail prioritaire | Critère de sortie |
|---|---|---|
| RC25 | Exécuter les migrations sur PostgreSQL 16, RLS multi-société, audit et concurrence ; reviewer DBA | Tests SQL réels verts, revue droits et restauration de recette |
| RC26 | Passerelle pilote → cible pour journal/journal_line, comptes, pièces et sources Sage ; choix de source de vérité ; API transactionnelles et idempotence | Un seul registre officiel, transfert vérifié, aucune écriture dupliquée, reprise testée |
| RC27 | Plan CGNC/PCSI et mapping validés, TVA, clôture, RAN, contrepassation, Bilan, CPC, ESG, ETIC, tableau de financement | Rapprochement aux états Sage signés, validation finance et fiscalité, documentation des écarts |
| RC28 | Relier clients/fournisseurs, ventes/achats, banque/lettrage, chèques, immobilier, titres fonciers, avances, Daam Sakane et notaire | Scénarios de bout en bout avec pièces et contreparties, sans double posting |
| RC29 | Financial Intelligence, trésorerie, immobilisations, risque, consolidation, budget/FP&A, Power BI | Chiffres rapprochés aux états validés, droits de diffusion et performance |
| RC30 | Mise en service : sécurité des collaborateurs, MFA/TLS, sauvegarde chiffrée, restauration réelle, charge, logs, formation, recette métier | Go/No-Go écrit signé par finance, IT et direction ; hébergement privé opérationnel |

**Aucun passage automatique en production.** Les gates existantes G01–G12 restent applicables. Les états reconstruits sont indicatifs ; le HTML autonome est un outil d'essai, pas un serveur sécurisé ni une base SQL. La version définitive sera nommée DIAVIFIN V3.0 uniquement après réception.
