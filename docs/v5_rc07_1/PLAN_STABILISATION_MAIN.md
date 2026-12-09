# DIAVIFIN V5.0 RC07.2 — plan de stabilisation de main

Date : 2026-12-09. Base de travail : main, fusion 82cc442.
**NO-GO production** : dépôt principal consolidé, recette complète non validée.

## P0 — Bloquants techniques
- [x] Fusion de la PR 1 et conservation de l'historique.
- [x] Correctifs sauvegarde PostgreSQL, fermeture SQLite et contrôle de projection publiés.
- [x] Deux recettes infrastructure/HTTPS réussies sur la fusion 82cc442.
- [x] Isoler le test de migration normalisée dans une base synthétique distincte ; preuve CI à obtenir.
- [x] Ajouter les positions de traceback sans messages/DSN ; preuve CI à obtenir.
- [x] Déclencher Cloud8 aussi sur main ; preuve CI à obtenir.
- [ ] Restaurer les trois CSV neutres exacts (hashes contrôlés dans l'archive RC06.5).
- [ ] Distinguer recette publique et package complet privé ; préserver le registre Excel historique.
- [ ] Réconcilier le manifeste Alpha original avec les évolutions autorisées, sans écraser sa référence.
- [ ] Corriger le test Cloud4/Cloud8 en échec sur PostgreSQL réel, sans neutraliser les assertions.
- [ ] Obtenir tous les workflows requis sur le même commit, puis exécuter final-reception.
- [ ] Retirer node_modules du suivi Git après vérification de package-lock ; conserver la reproductibilité.
- [ ] Vérifier absence de secrets et données privées dans les fichiers suivis et l'historique ; révoquer les secrets exposés si nécessaire.

## P1 — Base de données, documents, migration
- [ ] Environnement Neon de recette séparé de production ; aucun écrasement de neondb.
- [ ] Vérifier contrat des 162 tables, 2507 colonnes, 778 FK, 28 vues et 12 politiques RLS observées en recette ; contrôler types, contraintes, index et rôles.
- [ ] Vérifier les 115 formulaires / 1645 champs et les différences de métadonnées historiques ; relier lecture, saisie, droits et validation.
- [ ] Rôles applicatifs non propriétaires, restrictions intersociétés, audit, concurrence, isolation.
- [ ] Cloudinary : stockage authentifié/chiffré, noms et permissions, intégrité, inventaire et récupération.
- [ ] Sauvegarde/restauration PostgreSQL et documents dans une cible isolée ; clés hors dépôt ; politique de rétention, RPO/RTO et automatisation.
- [ ] Migration synthétique puis copie métier autorisée ; réconciliation par société, exercice, module, montant et pièce ; plan de retour arrière.

## P2 — Recette métier et intégrations
- [ ] CGNC/PCSI selon secteur : journaux, écritures, balance, grand livre, états financiers, clôtures.
- [ ] Achats, marchés, décomptes, stocks, ventes immobilières, avances, banque et rapprochements.
- [ ] Analyse financière, fiscalité marocaine validée par responsables, risques, stratégie, budgets/FP&A, coûts et reporting.
- [ ] Sage : importer/exporter sur bac à sable et rapprochement ; Power BI : modèles/actualisation/RLS ; Avialux : périmètre et tests.
- [ ] Profils, MFA, validation humaine, préférences, responsive, FR/EN/AR, modes clair/sombre.
- [ ] Dossier MPI autorisé et second secteur ; acceptation utilisateurs et support.

## P3 — Déploiement
- [ ] Choisir hébergement et domaine, séparer frontend/backend, secrets et environnements.
- [ ] Recette de charge, sécurité et supervision, procédures de restauration et exploitation.
- [ ] PV de réception technique et métier, commit et manifeste exacts, GO explicite.
- [ ] Bascule contrôlée, vérifications et support post-démarrage.

La référence complète des critères reste docs/V5.0_CHECKLIST.md. Cette liste indique les interventions, pas une attestation de conformité. Les cases cochées concernant du code ne valent pas validation CI.
