# DIAVIFIN V4.0 RC22 - Rapprochement structurel de tableaux

**Candidat de recette, NO-GO production.** Ce lot prolonge Ergonomie & Exports. Le registre pilote reste maitre. Aucun module metier, aucune nouvelle table, aucun changement DDL, aucun secret supplementaire. Ce moteur est un controle documentaire et non un lettrage comptable, un rapprochement bancaire officiel ou une affectation automatique.

## Utilisation

Depuis un dossier collaboratif de recette, ouvrir un formulaire rattache a la societe, puis **Registre serveur > Rapprochement**. Choisir un second formulaire de la meme societe, 1 a 3 paires de champs cles (texte, liste, relation ou date), l'exercice pour les formulaires periodiques et, si besoin, deux mesures numeriques de meme type et une tolerance absolue. La comparaison A-B conserve les decimales exactes du registre. Pour les montants, choisir explicitement une colonne de devise de chaque cote, correspondant a la mesure comparee (currency_code, currency ou foreign_currency_code). Seuls les codes identiques de trois lettres majuscules sont comparables; le controle ne certifie pas la denomination choisie ni la validite ISO du code. Pas de conversion ni de devise implicite. Les formulaires permanents couvrent toutes les lignes actives de la societe, y compris d'eventuelles lignes historiques portant un exercice. Les deux formulaires periodiques utilisent le meme exercice actif. Le bouton ne compare pas des dossiers ou societes distincts.

Les cles textuelles sont comparees exactement, sans supprimer les espaces, convertir les zeros initiaux, ignorer la casse ni transformer des identifiants en nombres. Une cle vide ou invalide (y compris une valeur de plus de 200 caracteres) est isolee par ligne. Les relations comparent les identifiants stockes, jamais les libelles, et ne prouvent pas que les deux references representent la meme entite. Les groupes dupliques ne sont pas apparies arbitrairement; les absences, ecarts, valeurs invalides et devises incompatibles ont leur propre statut. Aucun montant n'est remplace par zero. Une correspondance de cle seule n'est pas une validation des autres champs.

A herite des filtres et du statut appliques au registre, B a son propre statut; l'API permet aussi des filtres B (jusqu'a 8 par cote). Les archives sont exclues. Une confirmation humaine des cles, du grain, de l'unite et du perimetre est necessaire. Les compteurs portent sur les groupes de comparaison, pas le nombre de lignes validees. Chaque page contient jusqu'a 100 groupes (50 dans l'interface) et affiche au plus 5 identifiants par cote et par groupe; les compteurs indiquent les effectifs complets. Limites: 30 000 lignes candidates par cote, 60 000 groupes, traitement en memoire backend sur l'index pilote verifie; chaque page recalcule la comparaison sur la meme revision. Aucun changement de donnees metier. L'index peut etre initialise par le mecanisme de reprise existant.

L'export JSON concerne uniquement la page courante. Il reverifie les droits et la revision et refuse un resultat different. Les valeurs de filtres ne sont pas incluses, donc l'export ne permet pas de reproduire a lui seul la selection exacte. Les cles/identifiants et decimales restent textuels. Les exports contiennent des donnees potentiellement confidentielles. Les utilisateurs en lecture filtree ou hors dossier sont refuses.

## Recette ciblee

```
python -m tools.verify_release
python run_recipe.py --only test_grid_reconciliation_v4rc22.py --only test_grid_structure_v4rc22.py --only test_grid_analysis_v4rc22.py --report ../rapprochement-api.json
python run_recipe.py --browser-only --only smoke_grid_reconciliation_v4rc22.py --only smoke_grid_analysis_v4rc22.py --report ../rapprochement-ui.json
```

Les tests utilisent des bases SQLite synthetiques. Le parcours Chromium utilise FastAPI TestClient avec transport et stockage navigateur simules, capture le contenu remis au telechargement et teste le refus d'un export devenu obsolete; il ne teste pas le telechargement physique ni la navigation reseau. PostgreSQL reel, Neon et la reception exhaustive restent obligatoires.

## Neon et suite

Le lot SQL Structure et le controle des preferences deja livres sont inchanges. Le diagnostic Neon doit distinguer la base pilote (19 tables) de la cible normalisee (150 tables) avant toute ecriture de preferences. Ne pas ajouter de structure parallele ou inventer de correspondance des identites. Les vues nommees restent locales; leur persistance serveur, les correspondances approuvees d'identites et les droits normalises restent a realiser. La grille de saisie principale reste basee sur l'instantane du dossier; ne pas confondre pagination du registre et saisie distante. Le moteur normalise, la migration complete, la recette PostgreSQL physique, la securite, les integrations et la bascule restent les portes de production. Voir docs/V4_RC22_PRODUCTION_GATES.md.
