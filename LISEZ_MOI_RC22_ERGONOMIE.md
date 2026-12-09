# DIAVIFIN V4.0 RC22 — ergonomie du registre et exports documentaires

**NO-GO production.** Le pilote reste la source opérationnelle. Aucun DDL, nouveau secret ou changement de workflow. Ce lot complète la livraison Analyse Tableaux & Relations.

## Fonctionnement

- Dans un dossier collaboratif de recette, ouvrir un formulaire puis Registre serveur. La disposition des 20 premières colonnes visibles peut être réglée entre 90 et 420 pixels par colonne. Les 0 à 3 premières colonnes (formulaire, enregistrement, première colonne métier) peuvent être figées ; sur petits écrans, la fixation horizontale est désactivée. L'ordre des colonnes est géré par les mécanismes de vue existants. Les dispositions et vues nommées restent locales, isolées par utilisateur, dossier et formulaire ; aucune valeur de filtre sauvegardée. Les noms de vues ne doivent contenir aucune information confidentielle.
- Activer les alertes de qualité : absence d'une valeur obligatoire, absence facultative, ou type invalide détecté côté serveur. Les zéros et `false` ne sont pas des valeurs vides. Ce diagnostic ne valide ni les références physiques ni les règles métier, et ne certifie pas les données. Aucun changement de données.
- Calculer un tableau croisé documentaire, puis exporter en CSV ou JSON. Le serveur recalcule avec les mêmes critères et la même révision en vérifiant à nouveau les droits ; une révision différente, un accès révoqué ou un résultat différent bloquent l'export. Changer un critère désactive l'export jusqu'au nouveau calcul. Les exports contiennent des données potentiellement confidentielles : stockage et partage contrôlés. Les valeurs de filtres ne sont pas incluses dans le contexte exporté : ce fichier ne permet pas de reproduire le filtre exact à lui seul.
- JSON : nombres décimaux exacts sous forme de chaînes, compteurs et modalités distinctes. CSV : table longue, UTF-8 BOM, séparateur point-virgule, guillemets et protection des champs textuels commençant par des caractères de formule. Les textes neutralisés peuvent porter une apostrophe supplémentaire ; utiliser le JSON pour les libellés d'origine. Importer `value_exact` et les identifiants en texte dans Power Query, ne pas ouvrir simplement dans Excel si une précision supérieure à 15 chiffres doit être conservée. Les exports représentent un agrégat documentaire, pas un état financier certifié.

## Recette ciblée

```
python -m tools.verify_release
python run_recipe.py --only test_grid_structure_v4rc22.py --only test_grid_analysis_v4rc22.py --report ../ergonomie-api.json
python run_recipe.py --browser-only --only smoke_grid_structure_v4rc22.py --only smoke_grid_analysis_v4rc22.py --report ../ergonomie-ui.json
```

Le parcours navigateur utilise Chromium, FastAPI TestClient et des doubles de stockage navigateur/téléchargement ; il contrôle le contenu transmis à la fonction de téléchargement, pas l'écriture réelle par le navigateur. Il teste aussi l'échec d'un export après modification de la révision. PostgreSQL et la réception exhaustive restent à exécuter sur le manifeste final.

## Neon et préférences serveur : pas de bascule prématurée

Le pilote exige exactement 19 tables dans sa base PostgreSQL de recette. La cible relationnelle séparée contient déjà `configuration.form_preference` (clé unique société, formulaire, utilisateur ; JSONB `preferences`). Ne pas ajouter une vingtième table au pilote ou y installer les schémas normalisés. Ne pas utiliser le nom, le login ou le code société pour inventer une correspondance d'identité. La persistance serveur exige une correspondance approuvée et vérifiée des identités pilote vers `core.app_user`, des dossiers vers `core.company`, puis une autorisation `core.company_access` et `core.organization_member` active. Vérifier aussi la définition du formulaire (y compris les alias), préserver les namespaces JSON existants, borner les données, contrôler les révisions de préférence et la révocation des accès. Le lot SQL Structure livré séparément reste applicable à une cible normalisée complète de recette ; la requête de contrôle des préférences est également fournie séparément en lecture seule. Aucun enregistrement automatique des vues sur Neon par cette version.

## Restant dans l'ordre

1. Vérifier Neon sur une branche de recette et les correspondances explicites d'identités ; raccorder les métadonnées SQL et préférences au backend avec tests de droits, concurrence et sauvegarde.
2. Grille principale de saisie distante (pagination/filtrage serveur, saisie ligne par ligne et contrôle des lots, maintien des validations et du contrôle de révision).
3. Rapprochement universel sur clés, écart exact et détection des doublons, sans affectation ni écriture automatique ; étendre les relations explicites aux liens validés.
4. Orchestration de migration de toutes les sociétés, référentiels, pièces et historiques, correspondance des identités/droits, reprise des approbations et écritures officielles ; moteur transactionnel normalisé et preuve de rapprochement.
5. Recette PostgreSQL physique, chaîne complète CI, tests de charge et sécurité, restauration testée, intégrations Sage/Power BI/Cloudinary/Neon ; recette utilisateurs puis décision écrite IT/direction et bascule unique réversible.

La couverture technique des formulaires ne constitue pas une migration effective. Ne renommer en FINAL qu'après les preuves décrites dans `docs/V4_RC22_PRODUCTION_GATES.md`.
