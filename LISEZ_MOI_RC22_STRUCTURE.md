# DIAVIFIN V4.0 RC22 — consolidation structurelle des tableaux

**Candidat de recette — NO-GO production.** Cette livraison prolonge RC22 Moteur SQL Correction (manifeste source `1294662fb67db903a381439734b303595ba708993bd5d078633dbbdeb11a60bc`). Le registre pilote reste l'unique source opérationnelle. Aucun module métier, nouveau DDL, secret ou changement de `.env` ; aucune écriture normalisée ni bascule de production.

## Utilisation

1. Extraire dans un nouveau dossier de recette, préserver la version précédente et ses sauvegardes. Ne jamais écraser une base, les clés ou un `.env` existant. Utiliser uniquement des données synthétiques dans la recette.
2. `python -m tools.verify_release`, puis installer les dépendances et démarrer selon les guides RC22 existants. Le HTML `DIAVIFIN.html` permet aussi la démonstration locale hors connexion ; le registre serveur nécessite le backend collaboratif.
3. Dans un dossier collaboratif avec lecture complète, ouvrir un formulaire et choisir **Registre serveur**, ou le bouton **Registre SQL** de la barre partagée. Sélectionner le formulaire, le statut, l'exercice (si applicable), une colonne, l'opérateur et la valeur ; choisir le tri et 15, 30, 60 ou 100 lignes par page. Cliquer sur Filtrer. Le registre ne montre que les données sauvegardées ; il ne permet pas d'éditer ni de valider. Les 20 premières colonnes de la vue personnelle sont affichées. Les références sont filtrées par identifiant stocké et non par libellé. Montants : virgule ou point décimal sans séparateur de milliers. Dates : AAAA-MM-JJ ; datetime : ISO avec fuseau ; booléens : true/false. Zéro et false ne sont pas vides. Une révision périmée impose de revenir à la première page.
4. Dans la vue de saisie principale : **Colonnes**, sélectionner et déplacer les colonnes avec les flèches ; Appliquer ou Réinitialiser. La configuration reste locale (les préférences standard existantes sont conservées dans le navigateur en mode partagé). Le registre serveur utilise cette sélection.
5. **Dictionnaire des données** : 100 champs par page, recherche par code ou cible déclarée, export du filtre complet et indication des cinq alias historiques. Les champs personnalisés restent dans le pilote ; une définition de champ n'ajoute pas une colonne SQL. Une cible déclarée ne garantit ni migration ni écriture normalisée.

## Technique et sécurité

- `backend/grid_query.py`, `backend/collaboration.py` : nouveau POST de lecture `/api/collab/workspaces/{wid}/records/query` (en-tête CSRF existant). Corps JSON borné et validation des clés contre le catalogue du dossier. Les valeurs de filtre ne sont pas mises dans l'URL. Le GET historique reste compatible. Contrôle d'accès complet, verrou de dossier et vérification du registre existants, pagination par révision. Les utilisateurs à lecture filtrée doivent continuer à utiliser leur registre restreint. Aucun SQL libre, aucune modification des droits.
- SQL filtre le périmètre (dossier, formulaire, exercice, statut, archivage). Les comparaisons typées et le tri sur les valeurs du payload sont réalisés côté serveur Python, avec Decimal exact sur les valeurs conservées et 30 000 lignes candidates maximum. Les valeurs absentes ou invalides sont en fin de tri. En l'absence de filtre/tri de colonne, la pagination utilise directement SQL. Les égalités texte sont insensibles à la casse/aux accents, les identifiants et listes exacts. La précision perdue avant stockage ne peut pas être reconstituée ; aucun calcul comptable maître n'a été modifié.
- L'interface générique de saisie charge encore l'instantané complet ; le registre partagé renvoie une page, mais le backend vérifie toujours l'ensemble de l'index pour la cohérence. Ce lot ne constitue pas un chargement distant intégral ni une validation de performance de production. Une colonne de filtre et une colonne de tri sont prises en charge ; les combinaisons de filtres et les pivots restent à réaliser.
- Les préférences personnelles ne sont pas enregistrées sur Neon par cette livraison. Les quatre vues d'inspection du lot SQL Neon séparé ne sont pas requises par cette version et ne sont pas encore raccordées. Ce lot ne nécessite aucune migration SQL supplémentaire.

## Recette

```sh
python run_recipe.py --only test_grid_structure_v4rc22.py --report ../grid-api.json
python run_recipe.py --browser-only --only smoke_grid_structure_v4rc22.py --report ../grid-browser.json
python -m tools.verify_release
```

Les tests sont synthétiques. Les suites complètes et la recette physique PostgreSQL restent nécessaires. La recette locale inclut désormais un script API et un parcours navigateur supplémentaires. Utiliser le mécanisme de réception existant sur le manifeste exact ; aucune preuve d'une version précédente ne vaut preuve de cette livraison.

## Restant — ordre recommandé

1. Vérifier Neon sur branche de recette : diagnostic préalable du lot SQL séparé, simulation avec rollback, installation des quatre vues seulement si le modèle normalisé est complet. Ne pas appliquer le lot dans une base pilote seule.
2. Raccorder le dictionnaire aux vues d'inspection normalisées via API en lecture seule et droits d'administration. Compléter les métadonnées depuis le catalogue existant, sans doublons.
3. Optimiser le chargement des tableaux de saisie, avec contrat de pagination et de modification par version ; préserver les contrôles de relations et la saisie de masse. Ajouter les filtres combinés, largeur/colonnes figées et stockage serveur des préférences avec isolation par utilisateur et dossier.
4. Ajouter navigation maître-détail générique à partir des relations déclarées, agrégations et pivots avec grains définis et décimaux exacts ; tests d'exports, de permissions et de non-duplication.
5. Achever le moteur transactionnel normalisé, la migration exhaustive des historiques, droits, fichiers, arrêtés et écritures, le rapprochement source-cible et la bascule contrôlée à source unique. Ne pas remplacer le pilote avant validation.
6. Recette PostgreSQL physique (53 profils existants), charge, restauration et sécurité ; Neon/Cloudinary, Sage natif, Power BI Desktop/Service et recette métier sur données autorisées. Autorisation de direction/IT requise avant FINAL.
