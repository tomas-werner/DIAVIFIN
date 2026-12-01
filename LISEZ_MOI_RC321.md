# DIAVIFIN V3.0 — RC32.1 | SQL & Architecture Integration (lot 1)

**Candidat de recette uniquement — NO-GO production.** Le registre pilote reste maître. Le CGNC général et l'approche multisociété/multisectorielle sont conservés ; MPI reste une société privée de test.

## Nouveautés

- Écran collaboratif « Projection relationnelle PostgreSQL » : le contrôle commun présente les lignes actives hors périmètre, les occurrences de champs non projetées de la passerelle de base, les archives, les imports exclus et le blocage de la bascule. Il ne lance aucun transfert.
- Dans la transaction synthétique de projection commune, lecture indépendante des correspondances source/cible, des écritures, des lignes, de l'instantané, de son scellement et de la liaison société. Toute divergence détectée interrompt la transaction. Les lectures incluent toutes les révisions du dossier afin de rejeter les révisions inattendues.
- Un nouveau audit SQL en lecture seule (`database/RC321_reconciliation_audit.sql`) est intégré au profil PostgreSQL `unified`, après l'audit RC31.2 : contrôle de la preuve de relecture, des volumes physiques, des empreintes, des périmètres et de l'équilibre par écriture. Son exécution réelle reste à faire.

## Essai local et recette

Décompresser dans un dossier neuf. Ne pas écraser un environnement en service. Les procédures Windows/Linux de RC32.0 restent applicables : Python 3.11/3.12, Node.js 22, dépendances déclarées et configuration locale. Ouvrir `DIAVIFIN.html` pour les interfaces autonomes ; le diagnostic de projection exige le serveur collaboratif et un dossier de recette.

Depuis la racine extraite :

```sh
python -m tools.reception_v3 --report ../plan_rc321.json
```

Pour la livraison MPI confidentielle, ajouter `--private-mpi`. Le plan ne lance aucune recette. Pour exécuter les suites sur un poste isolé, ajouter `--execute` avec un nouveau fichier de rapport. Les prérequis PostgreSQL 16, Docker local, psql et psycopg sont nécessaires ; aucune base externe ou de production ne doit être utilisée. Ne pas exposer le serveur local sur Internet.

Pour exécuter uniquement le profil PostgreSQL de projection commune sur poste équipé :

```sh
python tools/recipe_postgres_rc301.py --execute --profile unified --report ../postgres_unified_rc321.json
```

## Résultats de cette livraison

Voir `docs/TEST_RESULTS_RC321.json`, `docs/AUDIT_RC321.json`, `docs/POSTGRES_STATUS_RC321.json`, `docs/RC321_ECARTS.json` et `docs/V30_RC321_RELEASE.md`.

Recette ciblée : 19 scripts distincts réussis dont 3 parcours navigateur ; 4 branches PostgreSQL explicitement ignorées. Sept corruptions injectées détectées et annulées sur adaptateur SQLite. Audit statique sans erreur. PostgreSQL réel : 0/22 profils, prérequis absents. Aucune bascule, aucune modification de données réelles. Les suites précédentes restent historiques, et aucun GO production n'est accordé.
