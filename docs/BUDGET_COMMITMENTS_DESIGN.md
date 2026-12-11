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
