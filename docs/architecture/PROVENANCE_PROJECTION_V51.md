# DIAVIFIN V5.1 — Provenance de la projection de recette

La projection unifiée conserve le statut actif explicite des tiers et le type de saisie initial des lignes de base qui possèdent une colonne source_type. Elle s’exécute sur une base PostgreSQL jetable, distincte du registre pilote. Le registre reste la référence. Aucune migration d’exploitation ou autorisation de production n’est fournie.

## Fonctionnement

Le contrôleur consulte le diagnostic en lecture seule. « Valeurs à conserver séparément » compte des valeurs renseignées hors colonnes métier. Un tiers peut en avoir deux. Les compteurs de tiers, de règlements et d’avoirs détaillent une partie du total. L’absence de statut ne vaut ni actif ni inactif. La préparation affiche seulement des quantités, sans identifiants ni valeurs individuelles.

La commande de recette applique les écritures dans une transaction unique. La table privée `pilot_bridge.source_provenance` relie chaque ligne à la clé du dossier et de la source, à la révision, à la société, à la table et à l’identifiant de destination. La table est créée seulement si des données sont présentes. Elle ne demande aucune permission supplémentaire aux lecteurs. Le statut original ne modifie ni les habilitations ni le statut de validation de l’objet importé.

Les origines manual, api, calculated et import sont conservées. La valeur matching_v4 est réservée aux affectations de règlement produites par le rapprochement assisté. Les colonnes métier gardent la provenance technique import. Les indicateurs de statut des tiers doivent être booléens. Toute valeur inconnue bloque la préparation.

Le filtre du tableau de diagnostic isole les formulaires dont des lignes actives restent hors projection. La dernière colonne propose un contrôle propre aux documents, aux deux référentiels, aux rapports, aux transactions intragroupe, aux rapprochements, à la source des analyses et aux deux historiques. Cette indication ne valide aucune de ces opérations.

## Vérification

1. Rejouer le profil PostgreSQL isolé unified sur données fictives avec les scripts de recette du dépôt. Le test tests/test_unified_projection_rc312.py contrôle les écritures, la tentative d’altération et l’annulation complète. Sans l’option --postgres, il teste uniquement l’adaptateur SQLite.
2. Exécuter le contrôle indépendant database/RC321_reconciliation_audit.sql du profil. Il rapproche le périmètre, les identités et les quantités avec le manifeste. La relecture backend.unified_read.read_verified avec la source figée compare aussi les valeurs. Une ancienne projection dépourvue des preuves requises doit être reconstruite sur une nouvelle base de recette.
3. Après restauration isolée, répéter ces deux contrôles avec le même instantané source. Les compteurs sous exact_readback.source_provenance mesurent les lignes et les valeurs relues. Les valeurs non couvertes par ce mécanisme restent dénombrées sous cutover.base_fields_without_preservation. Ce dernier compteur concerne uniquement les omissions du plan de base.
4. En cas de divergence, suspendre la réception de la copie et conserver le registre d’origine. Aucune correction manuelle des preuves, reprise de droits, validation historique ou écriture comptable officielle.

La conservation séparée ne rend pas le statut actif disponible dans les colonnes opérationnelles des tiers. Les formulaires soumis à une procédure dédiée, les autres métadonnées et les validations externes gardent leurs contrôles propres.
