# DIAVIFIN V5.1 - Plan de mise en production

Le suivi courant sur `main` figure dans [Reprise et contrôles applicatifs](REPRISE_CONTROLES_V51.md). Le plan historique ci-dessous conserve les critères et les références de départ.

## Situation historique du 13 décembre 2026

La branche envisagée à cette date était `v5.1/engineering-standard`.
Dernier commit GitHub confirmé dans les échanges : `165602ac06fa1dd3f21123d80ffbcd2dfc827f34`.
Ce document est un plan de clôture proposé, pas un PV de recette, une autorisation de production ou un audit exhaustif. Les cases non cochées exigent des preuves. Les 47 critères de `docs/V5.0_CHECKLIST.md` restent applicables, sous réserve d'actualisation du candidat exact. Le modèle normalisé cible compte 162 tables; les registres historiques de 19 et 20 tables ne sont pas interchangeables avec cette cible. Les nombres de référence de la réception historique ne sont pas réattribués au candidat V5.1.

## Phase 0 - Conservation et reprise
- [x] Branche V5.1 distincte de main créée; premiers commits de modularisation du budget, des marchés et des règles comptables publiés.
- [ ] Récupérer le HEAD actuel et vérifier qu'il correspond au candidat attendu avant application du correctif local; ne jamais écraser des modifications concurrentes.
- [ ] Conserver le manifeste source et les archives privées; inventorier les dépendances, imports dynamiques, chemins de build, scripts, migrations, droits et preuves.
- [ ] Valider les 20 modules fonctionnels et la cartographie des 115 formulaires et 1 645 champs, sans supprimer une fonctionnalité lors du refactoring.

## Phase 1 - Architecture et nettoyage (développement)
- [ ] Appliquer et tester le correctif des adaptateurs Cloudinary/Backblaze; vérifier les imports historiques et les scripts CLI.
- [ ] Ajouter les fichiers des couches V5.1 à l'inventaire obligatoire du packaging et exécuter le runner de recette.
- [ ] Identifier les fichiers d'amorçage, binaires générés, duplications et configurations périmées; analyser les références avant tout retrait. Archiver les guides nécessaires à la traçabilité, ne pas supprimer l'historique de migrations ni les pièces métier. Les kits SQL de distribution restent distincts des sources canoniques.
- [ ] Migrer progressivement comptabilité, trésorerie, achats, ventes, immobilier, fiscalité, FP&A, risques, reporting, identité et documents vers des modules à frontières explicites; extraire ports, repositories, cas d'utilisation et unité de travail selon le besoin. Préserver les contrats, exactitude monétaire, contrôles et transactions.
- [ ] Organiser le frontend par fonctionnalité; vérifier les imports, URLs, build et les 115 formulaires. Aucune migration React/NestJS obligatoire.
- [ ] Vérifier code et configurations, absence de cycles, absence de dépendances fournisseur dans le domaine, protection contre la publication de secrets et données privées.

## Phase 2 - Données et comptabilité (développement / DBA / finance)
- [ ] Choisir et documenter la source transactionnelle unique et l'ordre des migrations; conserver les sources historiques jusqu'à réconciliation et décision de bascule.
- [ ] Préparer Neon isolé; contrôler schéma, contraintes, index, migrations, RLS et rôles de service non propriétaires; tester restaurations et charge.
- [ ] Reprendre identités, sociétés, référentiels, historiques, pièces, préférences, statuts et relations; établir les correspondances; importer de façon idempotente et transactionnelle.
- [ ] Reconnecter les 115 formulaires à la cible par opérations autorisées, avec pagination, filtres, contrôle de concurrence et audit.
- [ ] Vérifier les comptes généraux et tiers texte de 10 chiffres, les échanges Sage, le grand livre, la balance, lettrage, rapprochements, contrepassations, clôtures et à-nouveaux, bilan/CPC/ESG/CAF/ETIC.
- [ ] Réconcilier comptages, clés, montants, soldes et documents avec des preuves indépendantes; aucune divergence inexpliquée.

## Phase 3 - Budget et intégrations (finance / IT)
- [ ] Recette métier budgétaire MPI B01-B18 avec données autorisées, trois acteurs, approbation et verrouillage du budget, import des réalisés sans modifier la version approuvée, justification des écarts. Seul ce circuit est validé pendant la conception; les autres circuits sont validés à la réception générale.
- [ ] Vérifier Sage i7 : import/export en bac à sable, plan, tiers, journaux, pièces et axes, rejets et reprise.
- [ ] Vérifier Power BI : actualisation réelle, vues dédiées, RLS, confidentialité et rapprochement des mesures.
- [ ] Vérifier Cloudinary : miroir chiffré, accès autorisé, contrôle des empreintes et restauration des pièces; aucune clé dans le navigateur.
- [ ] Vérifier Backblaze : bucket privé, accès minimal, sauvegarde chiffrée, contrôle d'intégrité et restauration indépendante; quotas, rétention, RPO/RTO approuvés. Ne jamais activer un transfert réel de données par un test de recette.

## Phase 4 - Réception générale (QA / IT / finance)
- [ ] Figer le candidat Git et manifeste; CI complète sur ce SHA : tests unitaires, intégration, navigateur, PostgreSQL physique, sécurité, packaging et non-régression. Toute correction impose de réexaminer les preuves.
- [ ] Recette de tous les modules à la fin de la conception : CGNC, fiscalité, opérationnel, budget, risques, états et reporting, sur MPI autorisé et un autre secteur.
- [ ] Vérifier MFA, RBAC, RLS, délégations, séparation des tâches, audit, révocation, isolation intersociétés, accès aux documents, chiffrement et secrets; audit de sécurité indépendant.
- [ ] Exécuter les tests de charge, les scénarios d'échec et le rétablissement après incident; restaurer ensemble base et documents sur environnement isolé.
- [ ] Mettre à jour guides utilisateur et IT, catalogue SQL, architecture, procédures, support et formation; clôturer les anomalies critiques et majeures.

## Phase 5 - Préproduction et décision (IT / direction)
- [ ] Choisir l'hébergement du backend, séparer les environnements, configurer DNS/HTTPS, proxy, processus, secrets, surveillance et alertes.
- [ ] Préparer un profil de production dédié et éprouvé; ne pas transformer un profil de recette en profil réel. Configurer les accès et sauvegardes sans secrets dans Git.
- [ ] Répéter la migration complète sur copie autorisée; chronométrer gel, reprise des deltas et retour arrière y compris les opérations post-bascule.
- [ ] Signer les PV métier et technique, confirmer les 47 critères applicables et le GO formel sur le commit/manifeste exact. Maintenir le NO-GO si un critère bloquant reste ouvert.

## Phase 6 - Bascule et suivi (IT / finance / direction)
- [ ] Sauvegarde fraîche restaurable, gel contrôlé des écritures, migration finale, vérifications et bascule à source unique.
- [ ] Vérifier les soldes, identités, droits, documents, parcours essentiels et tableaux de bord avant ouverture.
- [ ] Ouvrir aux utilisateurs autorisés, surveiller erreurs, performances, sauvegardes et accès; appliquer les critères de retour arrière si nécessaire.
- [ ] PV post-bascule, archive finale, transfert au support et plan de maintenance.

## Preuves locales de ce lot (pas une réception du SHA GitHub)
- Reconstruction locale des séparations V5.1 à partir du ZIP de référence 287df0a : ce n'est pas un checkout du HEAD distant.
- 32 tests de contrat budgétaire réussis; scripts de calcul de décomptes, workflow relationnel et source PostgreSQL synthétique réussis; test Backblaze simulé réussi; 2 tests de miroir Cloudinary réussis; contrôles d'alias et dépendances réussis.
- La suite d'import HTTP Excel a été interrompue par une limite de temps lors de l'exécution combinée, résultat non établi. Aucun test de Neon réel ni sauvegarde vers les fournisseurs réels; aucune donnée MPI modifiée.
- Le connecteur GitHub a expiré; le patch local reste à appliquer sur la branche et à valider en CI. Ne pas fusionner main ni ouvrir la production sur cette seule preuve.

Sources internes : `docs/V5.0_CHECKLIST.md`, `docs/V5.0_PRODUCTION_HANDOFF.md`, `docs/RECETTE_BUDGET_MPI_V5.md`, `docs/reception_2026-12-13/BILAN_V5.md`. Le document historique de réception date du 13 décembre 2026.

## Phase supplementaire - Distribution hybride Windows et serveur (15 decembre 2026)

- [x] Architecture a moteur serveur unique, client Windows HTTPS et sources de l'installateur integres dans le candidat.
- [ ] W01 : CI Windows sur le SHA exact, artefacts et empreintes verifies.
- [ ] W02-W03 : recette Windows reelle sur serveur prive autorise, equivalence navigateur, MFA, droits, exports, TLS et securite.
- [ ] W04-W05 : signature Authenticode, distribution privee, mises a jour signees et rollback, installation et support IT.
- [ ] W06 : recette serveur/metier et GO formel, aucun contournement des gardes de production.

Voir [ADR-002](ADR-002-WINDOWS-SERVER.md). Aucun certificat, secret, domaine reel ni donnees MPI dans les artefacts de recette. Les nouvelles portes completent et ne remplacent pas les 47 criteres existants.
