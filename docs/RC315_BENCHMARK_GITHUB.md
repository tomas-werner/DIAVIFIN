# DIAVIFIN — benchmark GitHub RC31.5

Date de consultation : 1 décembre 2026. Documentation publique et dépôts consultés ; aucun dépôt tiers cloné ni aucun fragment de code tiers incorporé. Les fonctions RC31.5 sont écrites dans l'architecture Python/JavaScript existante. Les licences et notices devront être vérifiées sur le fichier et la révision exacts avant toute future incorporation ; ne pas assimiler publication sur GitHub à autorisation de copier.

| Projet public | Principe étudié | Adaptation DIAVIFIN | Situation |
|---|---|---|---|
| [Odoo](https://github.com/odoo/odoo) — [Import et identifiants externes](https://www.odoo.com/documentation/17.0/applications/general/export_import_data.html) | Identité stable et import en masse | Identité externe explicite, précontrôle et refus d'ambiguïté ; pas d'upsert automatique des pièces | Livré localement |
| [ERPNext](https://github.com/frappe/erpnext) / [Frappe RFC #39176](https://github.com/frappe/frappe/issues/39176) | Précontrôle des liens et diagnostic par ligne proposé dans le RFC (proposition, pas fonction livrée par ce RFC) | Prévisualisation complète de 1 à 50 événements ; erreurs de relation avant réception | Livré localement |
| [Apache Camel](https://github.com/apache/camel) — [Idempotent Consumer](https://camel.apache.org/components/4.18.x/eips/idempotentConsumer-eip.html) | Identité de message, déduplication et échec transactionnel | Rejeu strict, reçu immutable, rollback de l'ensemble du lot | Livré localement |
| [Airbyte](https://github.com/airbytehq/airbyte) — [Incremental Append + Deduped](https://github.com/airbytehq/airbyte/blob/master/docs/platform/using-airbyte/core-concepts/sync-modes/incremental-append-deduped.md) | Identifiants, curseurs, reprises et déduplication | Versions externes existantes, reprise d'un lot déjà reçu sans création de doublons ; pas de curseur natif | Partiel ; synchronisation incrémentale réelle à réaliser selon API |

ERPNext affiche GPL-3.0 et Apache Camel affiche Apache-2.0 dans leurs dépôts. Les obligations exactes de toute réutilisation future (y compris composants, dépendances, notices, compatibilité du projet) doivent être évaluées avant incorporation. Aucune licence générale de DIAVIFIN n'est présumée. Pas d'ajout de dépendance tierce, ni publication GitHub, ni exposition de données MPI. Le module n'introduit aucune IA.

## Backlog de benchmark à étudier après les blocages P0

- Odoo : import relationnel par identifiant stable, correspondances documentées, journal d'erreurs. Conserver la séparation des validations.
- ERPNext : rapprochements documentés, axes analytiques et états multi-entités. Ne pas importer de traitements comptables étrangers au CGNC sans validation.
- Camel : file de quarantaine persistante, reprises après échec, supervision. Ne pas réessayer automatiquement une écriture dont l'accusé de réception est ambigu.
- Airbyte : point de reprise par flux, pagination, fenêtres de chevauchement, rapprochement du delta. Attendre la documentation des sources réelles ; aucun curseur artificiel présenté comme preuve de complétude.
