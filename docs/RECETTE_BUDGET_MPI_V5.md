# DIAVIFIN V5 — dossier de recette budgétaire MPI

Statut : préparation de recette métier ; pas de GO production. Les données utilisées par les recettes automatisées sont synthétiques. Ne déposer dans ce dépôt public aucune pièce réelle MPI, identifiant nominatif, export Sage ni secret. Les preuves privées et signatures sont conservées dans le coffre autorisé de recette.

## Conditions d'entrée
- [ ] Environnement de recette isolé, sauvegarde vérifiée et restauration répétée.
- [ ] Révision Git exacte et recettes automatisées complètes enregistrées.
- [ ] Société MPI, exercice, projet et centres de coûts configurés ; périodes mensuelles sans chevauchement.
- [ ] Plan CGNC et plan tiers d'origine Sage : identifiants texte de 10 chiffres, zéros initiaux conservés, doublons et collisions contrôlés. Aucun renumérotage implicite.
- [ ] Imports de journaux rapprochés à la balance Sage ; contrôler nombre de lignes, débit/crédit, dates, pièces, axes analytiques. Ne pas traiter une absence comme zéro.
- [ ] Trois acteurs distincts avec habilitations de recette ; ne configurer que le circuit budget/forecast.
- [ ] Références de budget, coûts, marchés, décomptes, encours et soldes bancaires disponibles à la même date d'arrêté.

## Matrice de recette

| ID | Parcours | Résultat attendu / preuve | Statut métier |
|---|---|---|---|
| B01 | Import plan général/tiers | Codes texte exacts, rejets documentés, correspondances validées | À faire |
| B02 | Import journal/rapprochement | Totaux par période, compte, projet et centre égaux à Sage ; écart inexpliqué nul | À faire |
| B03 | Création budget mensuel | Grain unique, somme annuelle exacte, montants absents distincts du zéro | À faire |
| B04 | Réalisé/forecast | Réalisé contrôlé jusqu'à l'arrêté ; prévision après arrêté, écart signé et comparabilité | À faire |
| B05 | Révision indépendante | Ancienne version inchangée, nouveau brouillon, aucun transfert d'approbation | À faire |
| B06 | Marchés/décomptes | Quantités, prix, révisions, avances, retenues et justificatifs rapprochés | À faire |
| B07 | Engagements | Affectations exclusives ; réalisé net, reste et dépassements réconciliés ; hypothèses documentées | À faire |
| B08 | Coût analytique | Conservation des charges réparties, clés justifiées, stocks/CAPEX séparés | À faire |
| B09 | Coût à terminaison | Historique, acquisitions, reste à faire et budget de vie justifiés sans recouvrement ; marge HT conditionnelle | À faire |
| B10 | Trésorerie | Solde initial rapproché aux banques, échéances et paiements vérifiés, flux internes exclus, besoins calculés | À faire |
| B11 | Excel/BI | Totaux identiques au rapport ; codes texte, valeurs nulles et signes, import Power Query privé | À faire |
| B12 | Soumission | Scénario et toutes les lignes passent ensemble au statut soumis ; aucun changement financier dans la transition | À faire |
| B13 | Contrôle indépendant | Préparateur refusé comme contrôleur ; direction non habilitée au contrôle refusée | À faire |
| B14 | Retour et référence modifiée | Refus d'approbation si référence changée ; retour puis nouvelle soumission | À faire |
| B15 | Approbation et verrouillage | Direction distincte ; modifications des montants et nouvelles lignes refusées | À faire |
| B16 | Justificatif et traçabilité | Trois événements, acteurs distincts, mêmes empreintes et lignes ; export historique stable après révision | À faire |
| B17 | Documents | Dépôt chiffré, visibilité, retrait, sauvegarde et restauration Cloudinary effectivement vérifiée | À faire |
| B18 | Habilitations et isolation | Lecteur sans écriture, autre société sans accès, révocation contrôlée | À faire |

Pour chaque cas : indiquer révision Git, société/exercice/projet/période, références des données sources, résultat attendu calculé indépendamment, résultat observé, référence de preuve privée, écart, responsable et statut (réussi/échoué/bloqué/non applicable justifié). Un test synthétique réussi ne vaut pas validation MPI.

## Exemple de calcul fictif (MAD)
Budget total de vie 1 800 000 ; charges déjà encourues 800 000 ; reste engagé 600 000 ; coûts à engager 200 000 : coût à terminaison 1 600 000, écart EAC-budget -200 000 (favorable sur coûts). Recettes HT 2 000 000 : marge prévisionnelle 400 000, taux sur CA 20 %. Ces chiffres ne proviennent pas de MPI. Le disponible à engager, sous couverture complète et sans autres engagements, est 1 800 000 - 800 000 - 600 000 = 400 000. Trésorerie distincte : solde départ 100 000 + encaissements 250 000 - décaissements 300 000 = 50 000.

## Procès-verbal à compléter après essais
- Périmètre et version : ___
- Cas réussis / échoués / bloqués / non applicables justifiés : ___
- Anomalies bloquantes, réserves, preuves privées et échéances : ___
- Décision : non validé / validé avec réserves / validé pour le périmètre budgétaire uniquement.
- Analyste : ___ ; Responsable : ___ ; Direction : ___ ; Date : ___.

Ne pas signer ni présenter comme achevé tant que les tests métier, les sauvegardes, la sécurité et les écarts critiques ne sont pas traités. La validation budgétaire ne donne pas un GO production général ni validation des autres modules.
