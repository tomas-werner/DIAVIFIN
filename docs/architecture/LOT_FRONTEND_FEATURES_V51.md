# DIAVIFIN V5.1 — Frontend par fonctionnalité, lot 1

Base : 03afb23eb5d62eed0ba507347c371af73f9cb120. Migration progressive sans nouveau framework ni modification des API.

Le build charge onze sources réparties entre financial_analysis, treasury, fpa, reporting, risk et shared/domain. Les chemins racine historiques restent des miroirs transitoires strictement identiques. Le registre tools/frontend_sources.py refuse divergence, absence et lien symbolique. Aucune suppression des pages historiques.

Recette locale du lot précédent : 31 entrées du générateur comparées aux blobs Git de départ, build neutre identique octet pour octet, 115 formulaires et 1645 champs préservés, trois suites JavaScript et contrôle syntaxique réussis, cinq vues ouvertes sous Chromium sans erreur JavaScript. Les recettes navigateur complètes n'ont pas été confirmées à cause du délai d'exécution. CI du SHA exact reste requise.

Reste : migrer les autres studios, les consommateurs Node, les pages et le shell, puis retirer les miroirs après vérification des consommateurs et du patrimoine. Pas de modification MPI, main ou production. NO-GO exploitation.
