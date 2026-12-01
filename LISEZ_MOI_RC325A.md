# DIAVIFIN V3.0 RC32.5A — Matrice des habilitations

**Recette locale synthétique, NO-GO production.** Base RC32.4F, empreintes de l'archive source vérifiées.

## Utilisation

1. Démarrer le serveur FastAPI conformément au README du pilote.
2. Ouvrir `/collaboration`, se connecter comme administrateur et affecter un collaborateur au dossier avec l'un des trois rôles existants (`viewer`, `editor`, `reviewer`).
3. Ouvrir `/access-matrix` (liens depuis le portail, la lecture et l'écriture). Sélectionner société et collaborateur. Les réserves et plafonds génériques actuels sont affichés.
4. Choisir la lecture complète ou filtrée. En mode filtré sélectionner les champs et, facultativement, les exercices autorisés. La sélection par exercice ne retourne que les lignes dont `fiscal_year_id` correspond ; les lignes sans exercice sont exclues. Une lecture complète couvre tous les exercices du dossier et n'accepte pas `years`.
5. Configurer les actions par famille et les actions spéciales. Une sauvegarde impose une politique d'écriture explicite, restrictive. En cas d'ancienne politique d'écriture implicite non restreinte, les cases de configuration sont initialement vides. Les points verts signalent le plafond générique actuel, pas une autorisation de valider une opération.
6. Confirmer puis enregistrer. L'empreinte doit correspondre au contexte actuel (dossier, révision, affectation, statut du compte, politiques brutes, réglages obligatoires). En cas de conflit, actualiser. La transaction écrit les deux politiques et les événements d'administration ensemble. Aucune révision financière n'est créée.

## Contrats techniques

- GET `/api/collab/admin/workspaces/{wid}/access-matrix` : matrice administrative et catalogue, plafonds calculés, avertissements et empreinte.
- PUT `/api/collab/admin/workspaces/{wid}/members/{uid}/access-matrix` : `expected_digest`, `confirm: true`, `read` (`mode`, `forms`, `approved_only`, `edit_snapshot`, `years`), `write` (`families`, `special`). Le rôle est inchangé ; il est géré depuis le portail existant. La politique de lecture utilise les anciens contrats, avec `years` facultatif. En l'absence de `years`, les anciennes politiques conservent le même comportement. Un exercice inconnu est refusé. Un exercice devenu indisponible provoque un refus de consultation, pas un élargissement de périmètre.
- Le registre filtré utilise les prédicats SQL du registre pilote pour les lignes et la pagination. Les API complètes, le coffre et les rapports demeurent interdits au membre filtré. La saisie partielle RC7 reste limitée au brouillon explicitement désigné, à l'exercice et aux six champs autorisés ; ancien jeton invalide si la politique a changé.
- L'ancien endpoint de lecture ne peut effacer une restriction d'exercice en omettant `years`. Une suppression explicite (`years: null`) reste possible par administration. Les contrôles de rôles, de séparation de tâches, du métier et du workflow demeurent en vigueur. Aucune nouvelle capacité métier n'est accordée par la matrice.
- Les événements `read_policy_set`, `write_policy_set`, `access_matrix_set` enregistrent l'acteur et l'empreinte. Il ne s'agit pas d'une chaîne d'audit cryptographique inviolable ni d'un historique complet des anciennes politiques.
- Les 19 tables du pilote et les 44 fichiers `database/` restent inchangés. Les politiques sont conservées dans `pilot_read_policies` et `pilot_write_policies`. La restauration vérifie la syntaxe des nouveaux périmètres. Aucun RLS PostgreSQL supplémentaire n'a été déployé.

## Recette et réserves

19 scripts ciblés réussis (dont 5 Chromium et audit public), plus audit statique privé séparé. Scénario de deux exercices, échec transactionnel injecté lors de la deuxième écriture, conflit de révision/rôle/politique/statut, ancien jeton refusé, restauration locale. Les tests de non-régression des ACL, délégations, workflows, équipe, transfert et cockpit sont dans `docs/TEST_RESULTS_RC325A.json`. Le rapport structurel `docs/AUDIT_RC325A.json` n'est pas une certification de sécurité.

La portée par exercice ne concerne que les lignes du registre filtré et la saisie partielle associée ; elle ne cloisonne pas toutes les fonctionnalités du mode complet. Elle s'appuie sur le contexte enregistré de chaque ligne, et ne constitue pas un contrôle du contenu libre des champs. Les trois rôles existants sont conservés : aucun nouveau rôle ni modèle d'habilitation réutilisable par groupe. Les règles historiques restent disponibles, l'activation obligatoire globale n'est pas modifiée automatiquement. Les réglages de workflow restent à renforcer, la sécurité réseau et l'audit indépendant restent ouverts. PostgreSQL réel : 0/47 profils, prérequis absents. Seize écarts de réception ouverts.

Prochain lot RC32.5B : circuits de validation paramétrables, élargissement des opérations et contrôle de leur disponibilité.
