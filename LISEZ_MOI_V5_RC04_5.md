# DIAVIFIN V5.0 RC04.5 — Espace de travail personnel

Dans Dossiers, ouvrir **V5 — Mon espace de travail**. Les quatre postes métier et le centre des formulaires donnent aussi accès au nouvel espace. Le changement de société repasse par la liste des dossiers autorisés.

- 37 fenêtres métier enregistrées, 115 formulaires standards, 20 familles ; catalogue personnalisé du dossier inclus si disponible. Recherche insensible aux accents et à la casse ; raccourci `/`. Six profils d'affichage et vue Tous les modules : ils n'ajoutent aucun droit.
- Jusqu'à 20 favoris de fenêtres, ajout/retrait et ordre personnalisé ; huit fenêtres récemment ouvertes depuis cet espace. Apparence Clair/Sombre/Système, densité Confort/Compact. Ces réglages s'appliquent au nouveau poste, pas globalement aux fenêtres historiques. Réinitialisation possible.
- Exercice explicite pour les liens de registre qui l'exigent. Il n'est pas persisté ; les fenêtres spécialisées gardent leurs sélecteurs et contrôles. Filtres famille et saisie autorisée selon le contrat historique. Les tris, colonnes et vues historiques restent accessibles dans les registres. Pas de nouveau constructeur de formulaire ni de fenêtres flottantes.

## Contrat
`GET /api/collab/workspaces/{wid}/workbench` utilise `remote_grid.schema` et renvoie seulement le catalogue, les exercices, les capacités de saisie et les métadonnées de navigation. Accès complet au dossier requis ; les lecteurs filtrés gardent `/read`. API et page non mises en cache. Les destinations conservent leurs propres contrôles. Retour depuis arrière-cache, visibilité et bouton Actualiser déclenchent une nouvelle vérification des droits ; les API métier restent l'autorité en cas de révocation entre actualisations.

Namespace local dérivé côté serveur du compte, du dossier et de la société ; ce n'est ni un secret ni une barrière de sécurité. Seuls les identifiants des fenêtres standard, profil et réglages d'affichage sont persistés ; aucune donnée métier, nom, exercice, identité brute, valeur de filtre, jeton. Validation par liste blanche. Un utilisateur disposant des outils du navigateur partagé peut inspecter ce stockage non chiffré. La synchronisation entre appareils et le stockage SQL des préférences restent à réaliser. Aucun changement DDL, aucune nouvelle route d'écriture métier.

## Recette
`python tests/test_workbench_rc045.py` et `python tests/smoke_workbench_rc045.py`. Voir `docs/v5_rc04_5/RECETTE_LOCALE.json`. SQLite synthétique, Chromium avec transport TestClient et stockage local simulé : la navigation réseau a été bloquée par l'environnement de recette. La persistance native et les échanges entre appareils ne sont pas certifiés. Aucun accès Neon, Sage réel ni déploiement. Build HTTP historique 4.0-rc22 conservé. Kit SQL RC03.4 inchangé. Production NO-GO.

## Suite
RC05 : raccorder les moteurs normalisés et flux entre référentiels, comptabilité, commerce, trésorerie, budget, coûts de revient, stocks, marges et FP&A ; contrôler parité et transactions avant migration.
