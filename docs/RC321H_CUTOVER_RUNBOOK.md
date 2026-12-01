# Runbook de pré-bascule DIAVIFIN RC32.1H

Statut : **NO-GO**. Ce protocole prépare une réception ; il ne fournit aucune commande de changement de source maître. Ne jamais exécuter la recette sur la production. MPI n'est qu'un exemple. Distinguer société, exercice et référentiel comptable applicable.

| Phase | Action / preuve attendue | Arrêt obligatoire si... |
|---|---|---|
| 0. Préparation | Identifier versions, sociétés, périmètre, responsable DBA, comptable, sécurité. Isoler les secrets et une cible PostgreSQL jetable. | Périmètre ou autorisations inconnus. |
| 1. Copie cohérente | Arrêter les écritures sur l'environnement de recette, créer une copie SQLite avec `backend.backup`, contrôler l'intégrité et l'absence de WAL/journal non vide. | Copie instable, clés indisponibles ou preuve incohérente. |
| 2. Inventaire | Exécuter `backend.cutover_readiness --offline-copy` selon le guide. Examiner chaque formulaire : candidats, exclusions, archives, lots, métadonnées et champs non transférés. | Plan bloqué ou perte de données non résolue. |
| 3. Repli local | Vérifier égalité du schéma et de toutes les tables hors sessions, réauthentification requise, copie temporaire supprimée, source inchangée. | Différence logique ou sessions restaurées. |
| 4. Recette PostgreSQL | Sur un poste/serveur isolé avec PostgreSQL 16, Docker, psql et psycopg : `python tools/recipe_postgres_rc301.py --execute --report ../pg_rc321h.json`. Vérifier 24/24 profils, exécution réelle, nettoyage. | Un profil manque, échoue, ou ne s'est pas connecté. |
| 5. Projection | Préparer et publier uniquement sur une cible de recette jetable selon RC32.1G. Lire avec `--verify-target`. Examiner révision, SHA-256, correspondances, équilibres, axes, budgets. | Cible périmée, divergence ou erreur de droits. |
| 6. Intégration transactionnelle | À développer/valider : écritures normalisées atomiques, workflows, métadonnées, clés de référence, invariants comptables et comportement concurrent. Rejouer les transactions et les erreurs. | Une écriture officielle non autorisée, une perte, un doublon ou une divergence. |
| 7. Reprise PostgreSQL | À valider sur environnement représentatif : sauvegarde PostgreSQL, restauration dans un nouvel environnement, vérification par société, RPO/RTO approuvés, clés, pièces, connecteurs et réconciliation. | Restauration incomplète ou objectifs non atteints. |
| 8. Recette métier | Comparer balances/journaux/états, taxes, droits, flux Sage/Avialux et exports Power BI ; validation indépendante de l'équipe financière et IT. | Écart non expliqué ou réception non signée. |
| 9. Autorisation | Décision formelle par les responsables après fermeture des écarts bloquants, plan de bascule et retour arrière approuvés. | Aucune autorisation écrite ou procédure de repli non testée. |

## Conditions supplémentaires pour une vraie bascule (non implémentées)

1. Définir un point de gel des écritures, un journal de delta et une stratégie d'idempotence. Identifier et suspendre les traitements périodiques, exports et synchronisations avant le gel.
2. Rejouer les deltas avec contrôles d'intégrité et comparer le dernier état accepté. Tester la séparation des rôles et des sociétés sur PostgreSQL réel (pas seulement via SQLite).
3. Ne choisir une source de référence qu'après preuve de couverture complète des données, métadonnées et documents ou décision de conservation/consultation formellement validée pour les exclusions.
4. Ne pas considérer les statuts de projection comme des approbations comptables officielles.
5. Préparer l'abandon de la bascule avant toute écriture cible : la source pilote reste maître, conserver la cible de recette pour diagnostic, rétablir les accès après contrôle.
6. Après la première écriture sur une future cible maître, le simple retour à une sauvegarde du pilote serait une perte de données. Un journal transactionnel de retour, une procédure de réconciliation inverse ou une restauration point-in-time complète doivent être développés et éprouvés avant GO. RC32.1H ne réalise pas ce retour arrière.

## Dossier de preuve

- Rapport pré-bascule généré sur la copie ; inventaire des exclusions et décisions de traitement.
- Rapport du lecteur commun ; rapports des tests locaux et PostgreSQL réel.
- Restauration PostgreSQL indépendante ; preuves de charge, habilitations, RLS et sécurité.
- PV de réconciliation comptable et fiscale et autorisations métier/informatique.
- Rapports privés sur volume restreint ; aucun secret, aucune pièce confidentielle ni données MPI dans Git public.

Les commandes actuelles ne déclenchent ni migration officielle, ni validation de journal, ni changement de configuration. Une restauration SQLite isolée réussie ne constitue pas un plan de retour arrière de production.
