# DIAVIFIN V4.0 RC22 — consolidation des tableaux et analyse documentaire

**Candidat de recette — NO-GO production.** Extension de RC22 Structure Tableaux, sans modification de schéma SQL, de données métier, de configuration `.env` ou de circuit de validation. Le registre pilote reste la source de vérité. Pas de nouveau module métier.

## Utiliser les nouveaux composants

Dans un dossier partagé de recette, ouvrir un formulaire puis Registre serveur, ou Registre SQL depuis la barre de collaboration. Lecture complète requise. Seules les lignes déjà sauvegardées sont utilisées. Le tableau principal de saisie reste un écran distinct.

- **Filtres composés :** choisir jusqu'à huit colonnes/critères (un premier et sept supplémentaires). Choisir ET ou OU, puis Filtrer. Le mode OU ne s'applique qu'aux critères des colonnes : le dossier, le formulaire, le statut, l'exercice, la corbeille et les droits restent imposés séparément. Pas de groupes imbriqués. La pagination et le tri conservent les critères et la révision. Les champs de relation sont comparés par identifiant exact.
- **Tableau croisé documentaire :** après filtrage d'un formulaire actif, cliquer Tableau croisé. Choisir un axe lignes et éventuellement un axe colonnes, ainsi que comptage, somme, minimum ou maximum. Pour une mesure numérique, confirmer le grain et les unités comparables. Les axes sont textuels, dates, cases ou relations (identifiants stockés). Les catégories gardent leur représentation d'origine ; pas de fusion des variantes. Les chiffres manquants ou invalides ne sont pas transformés en zéro : compteurs séparés ; une cellule sans valeur numérique valide affiche un tiret. Les valeurs sont calculées côté serveur avec Decimal, renvoyées en chaînes exactes, sans arrondir ni convertir. Le taux et le ratio ne sont pas proposés comme mesure de type pourcentage ; un champ numérique générique peut toutefois représenter un taux, un prix unitaire ou une autre mesure non additive : à l'utilisateur de choisir une agrégation pertinente. Les devises différentes ou manquantes bloquent les montants lorsque la forme comporte une colonne de devise connue. Sans colonne de devise, l'unité n'est pas vérifiable automatiquement. Les formulaires périodiques exigent un exercice. Aucun résultat ne constitue un état financier officiel ; pas de total automatique entre grains ou scénarios. Limites : 30 000 candidats, 500 groupes, 200 modalités lignes et 30 colonnes ; affiner le filtre si dépassées. Pas de moyenne ou export de pivot à ce stade.
- **Relations :** cliquer Liens sur une ligne active du registre. Parents et enfants sont résolus avec une liste de 39 liens explicites sur 16 formulaires sources, à l'intérieur du même dossier et de la même société. Le statut et l'exercice sont indiqués ; liens entre exercices visibles. Les références absentes, archivées ou non résolues ne sont pas inventées. Le nombre de lignes liées est calculé sur le périmètre admissible, 25 lignes résumées maximum par lien. On peut suivre un parent ou un enfant, puis revenir au registre. Ce n'est pas un explorateur de toutes les 727 FK physiques du modèle normalisé. Pas de création de liens ou d'écriture.
- **Vues personnelles :** enregistrer la disposition actuellement utilisée (colonnes, tri, taille de page) sous un nom, jusqu'à 12 vues par formulaire. Appliquer une vue réinitialise les filtres de colonnes. Les valeurs des filtres ne sont pas enregistrées. Retirer supprime la préférence locale uniquement. Le stockage est localStorage, isolé par identifiant de compte, dossier et formulaire ; aucun secret, ni donnée financière de ligne, ni nouvelle table. Une vue locale n'est pas une règle de sécurité ; elle n'est pas synchronisée entre ordinateurs. Les noms des vues ne doivent contenir aucune donnée confidentielle. Largeurs/fixation des colonnes restent à faire.

## Contrats API

- POST `/api/collab/workspaces/{wid}/records/query` : champs `filters` (8 éléments max, `field`, `operator`, `value`) et `filter_mode` (`all` ou `any`). Ancien filtre unique toujours compatible ; ne pas mélanger les deux contrats. Tri, pagination, statut et révision inchangés.
- POST `/api/collab/workspaces/{wid}/records/pivot` : `form_code`, `row_field`, `column_field` facultatif, `metric`, `measure` facultatif, `confirm_comparable`, `year_id` selon contexte, `status`, `filters`, `filter_mode`, `expected_workspace_revision` obligatoire.
- POST `/api/collab/workspaces/{wid}/records/related` : `record_id`, `expected_workspace_revision` obligatoire. Retour de résumés, pas de payload intégral.
- Les trois opérations utilisent la protection CSRF existante, l'accès complet et le contrôle de révision sous verrou. Aucun SQL libre. Le code SQL restreint le périmètre, le traitement des valeurs JSON est réalisé par Python. Les lectures continuent de vérifier l'index transactionnel du dossier. Les habilitations filtrées restent servies par leur registre spécifique ; aucune ouverture de permissions.

## Neon

Aucune migration nouvelle dans cette livraison. Réutiliser le lot séparé DIAVIFIN_RC22_Neon_Structure.zip : diagnostic préalable, simulation/rollback, installation des quatre vues de cartographie dans une cible normalisée complète de recette uniquement, vérification. Ne pas installer dans la base pilote seule ou une base mixte. Ne pas recopier les préférences locales avec des identifiants pilote dans configuration.form_preference sans remappage approuvé et API autorisée. La synchronisation des vues est encore à réaliser. Les vues SQL de cartographie n'ont pas été raccordées au backend dans cette livraison.

## Recette et restant

Exécuter sur des données fictives et une base de recette :

```
python -m tools.verify_release
python run_recipe.py --only test_grid_structure_v4rc22.py --only test_grid_analysis_v4rc22.py --report ../tableaux-api.json
python run_recipe.py --browser-only --only smoke_grid_structure_v4rc22.py --only smoke_grid_analysis_v4rc22.py --report ../tableaux-ui.json
```

Le nouveau smoke utilise Chromium, le transport FastAPI TestClient et un double mémoire de localStorage (pas de navigation réseau autorisée dans l'environnement de livraison). Il ne prouve pas la persistance navigateur réelle. Tests PostgreSQL physiques, charge et réception exhaustive à exécuter sur le manifeste exact de ce ZIP. Ne pas considérer un test SQLite comme une recette Neon.

Ordre recommandé : (1) largeur et colonnes figées, contrôles d'affichage et export sûr des pivots ; (2) raccordement des métadonnées SQL autorisé et préférences serveur après remappage des identités, sans multiplier les sources maîtresses ; (3) grille de saisie distante et contrôles transactionnels ; (4) rapprochement transversal par clés et contrôles de grain ; (5) migration des historiques, droits et pièces, rapprochement intégral, moteur normalisé et bascule unique ; (6) recette PostgreSQL, sécurité/charge, sauvegarde/restauration, intégrations Neon, Cloudinary, Sage et Power BI, recette utilisateurs et autorisation IT/direction. Ne jamais lever les garde-fous de recette avant ces preuves.
