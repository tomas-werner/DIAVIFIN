# Engagements et budget disponible — V5 conception

Périmètre : un projet, un scénario de budget mensuel, un arrêté sur l’horizon de l’exercice, MAD, charges de classe 6. Réemploi des comparatifs de journal contrôlé et des lignes natives du pilote, sans nouvelle table ni écriture. Vue authentifiée depuis le poste contrôle de gestion.

- Budget : somme des lignes mensuelles sélectionnées, selon périmètre travail ou approuvé.
- Réalisé : écritures contrôlées approuvées, du début de l’horizon jusqu’à l’arrêté, affectées explicitement au projet. Les axes non affectés et les sources exclues ne sont pas implicitement intégrés.
- Marchés : inventaire courant des contrats d’achat approuvés du projet, toutes dates. Le montant enregistré n'a pas de base HT/TTC confirmée. Date de début ne vaut pas date de signature. Les décomptes, factures, règlements ne sont pas des charges supplémentaires à additionner.
- Saisir pour chaque marché un coût engagé restant à reconnaître sur le seul horizon, net du réalisé déjà inclus, avec justification ; zéro explicite uniquement s'il est justifié. Ajouter séparément les autres engagements hors marchés sans chevauchement.
- Disponible signé = budget - réalisé - engagements restants. Disponible à engager = max(0, disponible signé). Dépassement = max(0, -disponible signé).
- Ne calculer le disponible que si budget et réalisé sont présents et si l’opérateur confirme la couverture et la comparabilité. Les montants partiels et l’attestation ne constituent pas une certification ; une absence n'est pas zéro.
- Le calcul reste une simulation non persistée, liée au digest des sources et à la révision. Aucun workflow d’approbation nouveau, aucun droit de dépense.

Restant : contrats HT/TTC explicites, avenants, calendrier d'engagement, décomptes périodiques/cumulatifs, rattachement des factures et écritures, traçabilité des hypothèses et recettes ; classes de bilan/stocks/CAPEX dans leurs moteurs distincts. Aucune migration Neon ni production.

## Raccordement documentaire

La vue des engagements présente les pièces explicitement liées au marché, séparées par base HT/TTC. Les montants des factures et avoirs éligibles sont recalculés par le moteur du cycle commercial ; seuls les règlements affectés et approuvés à l'arrêté sont retenus. Les décomptes historiques demeurent affichés individuellement (base périodique/cumulative non établie). Les montants documentaires sont non additifs avec le réalisé comptable, et les totaux partiels ne certifient pas l'exhaustivité. Le moteur détaillé RC07.3 et ses propositions SQL restent réservés à la recette, sans activation sur Neon.

## Simulation détaillée du marché

Le calculateur RC07.3 est accessible en simulation depuis le marché du projet sélectionné. L'opérateur fournit un historique JSON explicite : bordereaux complets et révisions, quantités de période, ajustements, avances et références locales. Le serveur rattache la simulation au périmètre et au digest de la source, contrôle les dates, puis appelle le moteur exact existant. Les résultats incluent HT/TVA/TTC, cumuls, variations d'avenants, retenues, récupérations d'avances, pénalités, autres ajustements, net théorique à payer et quantités restant à exécuter valorisées au dernier bordereau. Les factures et règlements issus du registre restent affichés séparément. Le statut technique `validated` requis par le moteur pur est une convention interne du calcul hypothétique, non une validation métier. Aucun lien avec les pièces réelles ni historique certifié, aucune approbation, persistance, affectation budgétaire automatique ou activation du routeur PostgreSQL RC07.3. Format JSON intermédiaire : une saisie tabulaire et la reprise SQL restent à réaliser.

## Saisie tabulaire de conception

Les formulaires de la simulation permettent de renseigner la référence, les versions complètes du bordereau, les avances, les décomptes de période et les ajustements. Ajout/suppression de lignes, décimaux conservés sous forme de chaînes, identifiants entiers locaux et champs optionnels explicitement nuls. Le brouillon JSON est généré en lecture seule et peut être exporté/réimporté ; l'import refuse les structures inconnues, sans supprimer silencieusement les champs. Le serveur reste l'autorité des contrôles métier. Le brouillon est éphémère : l'exporter avant de changer de périmètre. Aucun changement de tables, d'autorisations ou de workflow de validation. Les contrôles navigateur sont ajoutés à la recette.

## Persistance versionnée — proposition PostgreSQL de recette

Le fichier `docs/v5_rc073/10_PERSISTANCE_SIMULATION_PROPOSITION.sql` prépare une table de brouillons append-only distincte des marchés et décomptes validés, avec clés société/marché/scénario/arrêté/version, auteur, versions sources et empreintes. L'append sérialise par marché et refuse les versions obsolètes, les auteurs hors société et les modifications d'historique. La proposition vérifie la structure de premier niveau du JSON, pas les calculs ni les pièces ; l'adaptateur serveur devra appliquer Snapshot et le moteur RC07.3 avant enregistrement. Aucun droit applicatif, aucune installation sur Neon, aucune lecture serveur des brouillons intégrée. Recette PostgreSQL isolée avec ROLLBACK et cas négatifs ; résultat à contrôler sur le commit livré.

## Historique et adaptateur de persistance (recette)

Le contexte SQL est désormais partagé entre sauvegarde, liste paginée et reprise d'une version. Il recontrôle et verrouille les habilitations et les sources normalisées ; son empreinte porte sur les versions et le périmètre, pas sur la complétude comptable. Une version historique reste inchangée et signale une source modifiée ; son empreinte est vérifiée à la reprise. `backend/market_draft_recipe.py` prépare les données via le modèle Snapshot, recalcule les montants RC07.3 et appelle les fonctions SQL paramétrées. Le test de recette ajoute un aller-retour Python/PostgreSQL dans une transaction annulée, sur base locale jetable uniquement. Aucun routeur monté, aucune habilitation SQL de production, aucun mapping UUID/identifiants normalisés implicite. La reprise des marchés supprimés ou devenus non autorisés est refusée par le contexte actuel ; une politique d'archives distincte reste à définir. Les identifiants de pièces restent locaux aux hypothèses.

## Projection des marchés dans la passerelle unifiée

La nouvelle extension market_projection couvre les contrats documentaires valides, le tiers, le projet, les dates, le montant enregistré sans présomption HT/TTC et les conditions. Les références de société sont celles de la projection existante, avec provenance et empreinte source. Les liens facture/marché explicites sont conservés seulement si le tiers, le sens, la devise, le projet et les dates sont cohérents ; les autres liens restent à résoudre dans le registre source. La transaction de recette et la relecture indépendante incluent ces données. Les métadonnées, pièces non projetées, contrats incompatibles et exercice source restent inventoriés ; aucune approbation n'est transférée. Les tests de la nouvelle extension restent à confirmer. Cette projection en brouillon ne permet pas à elle seule d'activer le service de décomptes validés, ni de déduire une identité d'utilisateur. Pas d'installation sur Neon.

**Correction d'architecture :** `analysis_projection` demeure la projection documentaire de référence pour les contrats et dépendances. `market_projection` réutilise ses lignes et ajoute seulement les liens factures/contrats cohérents. Les règles existantes d'exclusion documentaire, les statuts brouillon et les contrôles de provenance sont préservés.
