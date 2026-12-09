# DIAVIFIN V5.0 RC06.1 — Cartographie et diagnostic de migration

**NO-GO production.** Le registre collaboratif pilote demeure la source de vérité. Le nouveau lot ne migre aucune donnée, n'active aucun formulaire, ne change aucun schéma SQL et ne contacte pas Neon. Le build HTTP historique demeure 4.0-rc22.

## Livrables et méthode

- `docs/v5_rc06_1/CARTOGRAPHIE.html` : cartographie consultable sans serveur, avec filtres des formulaires, champs et relations SQL.
- `docs/v5_rc06_1/CARTOGRAPHIE.json` : contrat statique complet dérivé du catalogue, des migrations ordonnées et des chemins de projection existants. 115 formulaires, 1 645 champs, 162 tables, 2 507 colonnes, 778 clés étrangères et 365 formes de clés uniques déclarées. Les champs sont cartographiés vers leur **colonne déclarée** ; la valeur réellement transférée n'est pas certifiée.
- 104 formulaires disposent d'une projection conditionnelle, 2 (écriture et ligne de journal) d'une projection limitée au sous-ensemble approuvé vers `ledger_projection.entry` et `ledger_projection.line`, **pas le journal officiel**. Neuf formulaires nécessitent une recette distincte. Les formulaires, colonnes et métadonnées sont des inventaires différents.
- Le seed SQL historique contient 107 définitions et 1 593 champs : 8 définitions et 52 champs restent à vérifier sur la cible. Aucun rétablissement de métadonnées n'est lancé.
- Le graphe des clés étrangères contient 161 groupes connexes fortement liés (composantes fortement connexes), dont huit cycliques ou autoréférents, sur 12 niveaux. Le graphe condensé ordonne les parents avant leurs enfants hors cycle, **pas** les insertions réelles. Aucun mécanisme ne désactive les contraintes pour contourner les cycles.
- Toutes les 19 tables du registre pilote disposent d'une disposition de conservation. Les sessions ne sont pas rejouées lors de la restauration. Les pièces chiffrées, politiques d'accès, historiques, preuves, personnalisations, identités et clés doivent être préservés séparément.

## Parcours spécifiques (neuf formulaires hors projection unifiée)

| Formulaire | Traitement |
|---|---|
| reference.exchange_rate | Référentiels globaux |
| reference.economic_observation | Référentiels globaux |
| workflow.work_log | Historique lié aux identités |
| documents.document | Métadonnées seulement ; conservation du coffre et des ACL indispensable |
| workflow.review_event | Historique de revue, pas de rejeu des approbations |
| sector.intercompany_transaction | Recette intersociétés distincte |
| reporting.report_snapshot | Historique figé, pas de recalcul silencieux |
| accounting.analysis_basis | Sélection synthétique, pas de migration de sélection officielle |
| treasury.reconciliation | Recette de brouillons avec rollback, pas de reprise bancaire officielle |

## Reproduire sur une copie synthétique hors ligne

Depuis la racine du projet, avec ses dépendances installées :

```bash
python -m tools.v5_rc061_migration map --output /CHEMIN/NOUVEAU/cartographie.json
python -m tools.v5_rc061_report --output /CHEMIN/NOUVEAU/cartographie.html
python tests/test_migration_map_rc061.py
python tests/smoke_migration_map_rc061.py
```

Pour une copie **figée, autorisée, privée, non utilisée par le serveur**, et seulement dans un environnement de recette isolé :

```bash
python -m tools.v5_rc061_migration diagnose \
  --source /CHEMIN/PRIVE/frozen.sqlite3 \
  --output /CHEMIN/PRIVE/diagnostic.json \
  --offline-copy
```

Sous Linux, les répertoires source et sortie sont privés (0700) et les copies privées (0600). Sous Windows, appliquer des ACL équivalentes. Les clés historiques de coffre doivent être disponibles pour vérifier les pièces et identités chiffrées. Ne jamais utiliser la base active ni un fichier avec journal/WAL non vide. L'outil ne charge pas la configuration `.env`, ne crée aucune clé et n'écrit jamais dans la source. Les chemins réels sont à fournir à l'opérateur. Le rapport est créé exclusivement, sans écrasement, et contient des compteurs et l'empreinte de la source, pas les noms ni les valeurs des lignes. Il doit rester privé. Une sortie réussie signifie que le diagnostic a pu être produit, même si certains dossiers sont bloqués. Ce diagnostic ne remplace pas une archive chiffrée vérifiée ni une recette de restauration.

Le diagnostic emploie les contrôles historiques d'intégrité du registre et de ses révisions, puis les plans de projection existants. Un dossier non projetable reste classé pour conservation ; il n'est pas supprimé. Aucun identifiant de ligne n'est réutilisé entre deux dossiers. Les nombres de lignes candidates dépendent des données réelles, non du nombre de formulaires dans le catalogue.

## SQL de diagnostic (pas d'installation)

Les trois fichiers SQL du dossier RC06.1 réutilisent les générateurs existants : structure cumulative, droits/RLS déclarés, métadonnées du catalogue. Ils sont en transaction de lecture, terminée par ROLLBACK. Le troisième possède la garde historique de base de recette normalisée nommée `diavifin_test_*`. Ne pas contourner cette garde. Exécuter seulement sur une cible de recette autorisée et vérifiée par l'opérateur, pas sur la production. Aucun résultat physique PostgreSQL n'est fourni ; un catalogue accessible ne prouve pas le fonctionnement des politiques RLS. Le kit cumulatif RC03.4 reste inchangé et le kit RC05.4 reste exclusivement local.

## Contrôles et correction historique

Consulter `docs/v5_rc06_1/RECETTE_LOCALE.json`. 48 contrôles de cartographie/diagnostic et 12 contrôles Chromium sur un rapport statique. Le fixture contient 3 dossiers fictifs (2 plans préparés, 1 dossier vide bloqué), 45 lignes : 34 candidates, 9 lignes/écritures du journal exclues, 2 autres non projetées. Ces données ne proviennent pas de MPI. Les 8 scripts historiques sélectionnés ont réussi après correction du classificateur RC02 : le script de rôle RC05.4 était compté à tort comme une 18e étape Alpha. Il est désormais recensé séparément avec obligation de ne pas modifier le nombre de tables, colonnes ou FK. Aucun test historique n'a été désactivé ou modifié.

## Suite proposée

RC06.2 : plan de transfert des valeurs et des identifiants sur une copie isolée (relations, champs omis, personnalisations, doublons, preuves et soldes). RC06.3 : recette des neuf parcours distincts et vérification complète de la conservation. RC06.4 : migration synthétique PostgreSQL avec readback exhaustif, droits/RLS et rollback. RC06.5 : répétition générale de gel, delta, sauvegarde/restauration et décision de bascule signée. L'exécution physique et l'autorisation de mise en production restent des prérequis. Ne pas présenter la couverture statique comme un taux de migration réelle.
