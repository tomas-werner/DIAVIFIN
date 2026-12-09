# DIAVIFIN V5.0 RC02.2 — Recette détaillée des formulaires

Candidat cumulatif, non autorisé en production. Date de suivi : 8 décembre 2026. Le serveur historique reste 4.0-rc22.

## Livré
- Contrat déterministe des 115 formulaires et 1 645 champs, construit à partir du catalogue, des seeds historiques, de l'inventaire cumulatif SQL et des listes explicites de services.
- Diagnostic SQL en lecture seule par champ : cible, famille, métadonnées, type, nullable, lien de famille, extras. La requête ne lit aucune ligne métier et ne modifie aucun objet. 1 645 lignes attendues.
- Import et consolidation CSV par formulaire, rejet des rapports partiels, incohérents et mal identifiés; aucune attestation automatique de provenance.
- 19 formulaires de projection HTTP historique (146 champs de catalogue explicitement couverts); 25 formulaires liés à des services explicites; 8 formulaires de création de brouillons de recette (27 champs de catalogue). Ces chiffres ne mesurent pas la couverture de tous les moteurs spécialisés, ni les permissions réelles. Deux écarts historiques de `workflow.task` signalés, sans correction aveugle.
- Sept scripts locaux ciblés réussis, dont le nouveau test et les régressions du patrimoine, du catalogue, du SQL cumulatif et des références. Le rapport de test est conservé comme preuve de la recette ciblée sur la copie de travail, non comme attestation de la livraison signée. Les tests ne couvrent pas le PostgreSQL physique.

## Mode opératoire
Voir `integrations/neutral/v5_rc022_forms/LISEZ_MOI.md`. Ne pas exécuter d'installation en production. Le correctif historique des 8 définitions et 52 champs reste inchangé et doit être simulé puis recetté sur une branche jetable. Les 115 formulaires ne sont pas validés en exécution réelle. Le diagnostic ne confère pas d'accès ou de CRUD. Les écarts de type, contraintes et métadonnées doivent être examinés, y compris les personnalisations légitimes.

## Suivi et conservation
RC01 reste le seul lot officiellement clôturé (4/41); RC02 poursuit les contrôles physiques et RC04 la recette des interfaces. Aucune migration réelle de MPI, aucun déploiement GitHub/Neon, aucune connexion Cloudinary ou Sage. Le pré-audit ne remplace pas les 47 critères de réception. Ne pas modifier les règles du workflow sans arbitrage métier.
