# DIAVIFIN V5.0 RC07.2 — plan de stabilisation de main

Date : 2026-12-09. Base de travail : main, fusion 82cc442.
**NO-GO production** : dépôt principal consolidé, recette complète non validée.

## P0 — Bloquants techniques
- [x] Fusion de la PR 1 et conservation de l'historique.
- [x] Correctifs sauvegarde PostgreSQL, fermeture SQLite et contrôle de projection publiés.
- [x] Deux recettes infrastructure/HTTPS réussies sur la fusion 82cc442.
- [x] Isoler le test de migration normalisée : recette PostgreSQL réussie sur c9d4fe2 et d3c32f4.
- [x] Ajouter les positions de traceback sans messages/DSN ; preuve CI à obtenir.
- [x] Déclencher Cloud8 aussi sur main ; preuve CI à obtenir.
- [x] Restaurer les trois CSV neutres exacts (hashes contrôlés dans l'archive RC06.5 ; génération en CI).
- [x] Distinguer recette publique et package complet privé ; préserver le registre Excel historique. Vérification du package public : 1562 fichiers, CI d3c32f4. Recette complète privée encore requise.
- [ ] Réconcilier le manifeste Alpha original avec les évolutions autorisées, sans écraser sa référence.
- [ ] Corriger le test Cloud4/Cloud8 en échec sur PostgreSQL réel, sans neutraliser les assertions. Artefact 16329566700 (b203821) : SQLSTATE 42501, accès direct psycopg réussi, échec à l'ouverture de transaction SQLAlchemy. Désactivation ciblée de la découverte HSTORE inutilisée et sondes supplémentaires en lecture seule ; tests hors ligne réussis, confirmation CI requise.
- [ ] Confirmer en CI la compatibilité des dépendances FastAPI 0.128.2, Starlette 0.50.0, Pydantic 2.13.5 et SQLAlchemy 2.0.50 ; auditer les vulnérabilités avant production. L'audit local couvre 270 routes, dont 204 protégées, et 84 contrôles JS.
- [ ] Obtenir tous les workflows requis sur le même commit, puis exécuter final-reception.
- [x] Retirer node_modules du suivi Git : 1359 fichiers et 86 sous-dossiers ; package-lock v3 conserve 33 dépendances résolues avec intégrité. Réinstallation npm ci à vérifier en environnement connecté.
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
