# DIAVIFIN V3.0 — Réception RC32.0

**NO-GO production.** Le périmètre demeure généraliste, indépendant de MPI, sans IA. La version officielle ne doit être publiée qu'après réception technique, comptable et métier. Les 16 écarts du registre `RC320_ECARTS.json` restent ouverts (8 P0, 8 P1). Une nouvelle version ne clôture pas automatiquement un écart.

## Réalisé dans cette livraison

- Trois papiers de travail financiers : CAF indicative, DSCR contractuel, ROIC analytique, avec compléments déclarés, sources RC15 revalidées, export CSV et invalidation des résultats. Voir `V30_RC320_RELEASE.md` pour les conventions et réserves.
- Correction des six parcours qui exigeaient la fixture MPI même dans la recette publique ; tests réussis dans les deux configurations.
- 47 cas ciblés sur 41 scripts, tous réussis, dont 19 cas navigateur ; une branche PostgreSQL non exécutée. Audit statique réussi (147 tables/717 FK, 168 routes, 34 pages, 62 fichiers Python, 60 contrôles JS). 0/22 profils PostgreSQL réels. Pas de nouvelle validation générale exhaustive ni de réseau navigateur réel.

## Ordre de finalisation et critères de réception

| Lot | Travail encore nécessaire | Preuve/condition de réception |
|---|---|---|
| SQL et données (P0) | Achever lecteurs/écritures normalisés, relations et migration intégrale ; exécuter migrations et contraintes PostgreSQL, vérifier RLS/index/plans, préparer bascule et retour arrière | PostgreSQL 16 de recette isolé ; 22 profils réels ; réconciliation ligne à ligne ; autorité des données validée |
| CGNC et secteurs (P0) | Plans comptables complets et mappings validés par société/exercice ; modèles sectoriels applicables ; balances et états de synthèse | Jeux métiers et références officielles validés, MPI seulement un exemple de test |
| Comptabilité (P1) | Affectations et cessions complexes, ETIC, tableau de financement, clôture réglementaire globale | États rapprochés, preuves et réception comptable |
| Fiscalité (P1) | TVA exigible/déductibilité complète, IS, déclarations, échéances | Règles datées et cas représentatifs approuvés |
| Finance (P1) | Ventiler et réconcilier automatiquement les compléments des trois ratios, validation métier, délais de rotation, consolidation réglementaire (titres/minoritaires/marges internes/change), rolling forecast | Données comptables/financières détaillées, rapprochements et méthode de consolidation approuvée |
| Sécurité et workflows (P0/P1) | Étendre les circuits, seuils et droits à tous les modules ; audit indépendant ; tests de révocation/isolation | Organigramme, profils, contrôle de séparation et validation IT |
| Sage / Avialux (P0) | Connecteurs natifs, mapping, idempotence, journal des conflits et réconciliation aller-retour | Version et interface Sage, accès de recette ; source et licence Avialux autorisées ; aucun accès de production par défaut |
| BI (P1) | Valider Power Query M et Power BI Desktop ; données et ratios approuvés, exports réconciliés | Poste BI équipé, règles de périmètre et tests de refresh |
| Infrastructure (P0) | Hébergement hybride, TLS/MFA, charge réseau, sauvegarde hors site, PRA/PCA, RPO/RTO | Nombre de sociétés, utilisateurs simultanés, volumétrie et infrastructure cible |
| Réception (P0) | Recette représentative, formation, documentation et support | PV Finance/IT/direction, autorisation formelle après traitement des blocages |

Priorité absolue : exécuter la recette PostgreSQL et traiter les échecs réels ; en parallèle poursuivre les états de synthèse, la fiscalité et l'intégration transactionnelle. Le registre actuel ne devient pas automatiquement la base SQL normalisée. Les versions antérieures et leurs preuves restent dans le projet pour traçabilité. Les tests locaux ne constituent pas une autorisation de production.
