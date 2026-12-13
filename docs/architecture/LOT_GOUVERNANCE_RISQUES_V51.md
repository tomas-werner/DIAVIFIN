# DIAVIFIN V5.1 — Gouvernance, risques et reporting

Base : e16f391a7750fdcfae90f8120447d5c8b7221f75. Refactoring incrémental. NO-GO exploitation.

- governance/domain/workflow.py : validation de la configuration versionnée, empreinte et rapprochement de l'historique avec les événements d'audit, délégation bornée, routage conditionné par les habilitations existantes, verrouillage des pièces liées.
- risk/domain/review.py : agrégats, éliminations intragroupe, scoring indicatif, contrôles des références et échéances. Pas de certification de consolidation ni de changement de règles fiscales.
- reporting/domain/capture_rules.py : validation de modèles, immutabilité des captures, traçabilité et exhaustivité des sources.
- Adaptateurs historiques, contrôles d'accès, schémas, journal d'audit et données existants conservés. Le stockage général des événements reste dans le service historique.

Recette locale du lot précédent : cinq scripts ciblés annoncés réussis (test_governance_boundaries_v51, test_reporting_transactions, test_review_transactions, test_workflow_builder_rc302, test_workflow_cloud10). Recette complète sur le SHA final et validations PostgreSQL restent nécessaires. Aucune modification de données MPI ni de main.
