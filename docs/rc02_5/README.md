# DIAVIFIN V5.0 RC02.5 — Soumission et validation des brouillons commerciaux

## Périmètre et décisions

Cette livraison cumulative étend RC02.4 par `backend.normalized_commercial_workflow.transition`. Elle réutilise la relecture complète de la source RC02.3, le contrôle d'accès analyste et la relecture exacte du brouillon RC02.4. Elle suit la convention de numérotation V5A historique (recette uniquement) et le principe Cloud4 de séparation auteur/relecteur. Les fonctions PostgreSQL historiques de soumission créent une nouvelle écriture et ne transportent pas toutes les métadonnées commerciales : elles ne sont donc pas invoquées directement.

| Action | Acteur | Version | Statut | Posting |
|---|---|---|---|---|
| Brouillon initial RC02.4 | Analyste | 1 | draft | draft |
| Soumettre | Auteur analyste | 2 | submitted | draft |
| Approuver | Reviewer/director distinct | 3 | validated | posted (fixture) |
| Refuser | Reviewer/director distinct | 3 | rejected | draft |

- Identifiant d'écriture, identifiants et contenu des lignes, axes projet/centre de coûts, tiers, référence et chèque conservés. Un événement de recette par transition, avec motif et empreinte source. Les liens ne sont pas modifiés.
- Attribution V5A à la soumission par société/journal/période, y compris les numéros rejetés ou supprimés dans la recherche du maximum. Période mensuelle unique ouverte. Pas de numérotation officielle certifiée.
- Relecture source, entête, lignes et événements avant/après mutation. Contrôle optimiste sur version. Savepoint et transaction physique externe. Une erreur annule la mutation complète. Le caller de confiance gère le commit externe.
- Un refus est terminal et motivé ; pas de réactivation automatique ou de réutilisation du numéro. Les demandes répétées sont rejetées (pas de rejeu des décisions). Une source/référence modifiée ou période fermée bloque même le refus ; la résolution des conflits doit être définie par le métier.

## Recette

Depuis la racine : `python tests/test_normalized_commercial_workflow_rc025.py`. Voir `RECETTE_LOCALE.json` pour les résultats exécutés. Base SQLite en mémoire avec schémas attachés et identités fictives. Deux écritures approuvées et une refusée. Le journal de décisions est protégé contre UPDATE/DELETE ordinaires dans la fixture. Ce n'est pas une garantie d'inaltérabilité face à un administrateur de base. Aucune connexion externe, aucun secret.

## PostgreSQL / mise en production

Le fichier `integrations/neutral/v5_rc025_commercial_workflow/00_CONTRAT_CANDIDAT_ROLLBACK.sql` reprend le candidat RC02.4 et propose une structure d'événements complémentaire. Exécution seulement sur une base Cloud4 jetable, dédiée et vide. Il termine par ROLLBACK et n'accorde aucun droit d'écriture. Il ne contient pas de service PostgreSQL de soumission/approbation et n'a pas été exécuté physiquement. Ne pas remplacer ROLLBACK par COMMIT. Les tables candidates ne modifient pas le modèle officiel 162 tables/778 relations.

Le futur service PG doit vérifier les rôles réels, la révision source, les références et toutes les colonnes métier pertinentes (dont les champs absents de la fixture), préserver la traçabilité, partager le verrou société Cloud4 et tester la concurrence intersessions, la numérotation et le rollback physique. Il doit ensuite être raccordé aux routes authentifiées, au frontend, au grand livre et aux états financiers. Les règles de clôture et de refus/reprise doivent être validées, de même que les habilitations et la numérotation CGNC. Aucune production autorisée.

Prochain lot : affectation des paiements aux factures et avances, contrôle des soldes, plafonds et doublons ; puis réconciliation avec écritures et reporting.
