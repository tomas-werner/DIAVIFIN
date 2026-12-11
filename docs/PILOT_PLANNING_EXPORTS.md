# Reporting budget et trésorerie — Excel et Power BI

Deux exports indépendants depuis les écrans Budget / Rolling forecast et Trésorerie prévisionnelle. Le serveur recalcule la sélection et contrôle l'empreinte du rapport et la révision du dossier ; un export de rapport devenu obsolète est refusé. Mêmes droits de lecture du registre, aucune écriture. Excel : classeur avec notice, tables structurées, filtres, volets figés, formats de nombres et dates, codes texte, colonnes numériques et décimales exactes en texte. ZIP Power BI : CSV UTF-8 à séparateur point-virgule, manifeste JSON des types, nombres de lignes, relations et SHA-256 de chaque CSV.

## Modèle budget
- Source : société, dossier, révision, scénarios, arrêté, empreintes.
- Periods : dimension mensuelle.
- BudgetDetail : un grain période / compte / projet / centre ; budget, réalisé, forecast et rolling signés débit moins crédit, écarts et références.
- ActualLinks : provenance des écritures, pas de montant à agréger.
- MonthlySummary et Totals : synthèses par nature, montants saisis et compteurs de couverture. Les produits y sont affichés en signe économique ; les écarts restent signés débit moins crédit. Ne pas cumuler détail, synthèse et totaux, ni Horizon et YTD.
- Exclusions : contrôles signalés dans le comparatif.

## Modèle trésorerie
- Periods : mois futurs.
- CashFlows : flux natifs, éligibilité et références documentaires.
- CashMonthly : trajectoire conditionnelle et couverture.
- OpenItems : échéances ouvertes TTC, comparatif indépendant ; ne jamais ajouter leur montant aux flux prévisionnels.
- CashTotals : solde initial, hypothèse de minimum, flux totaux et besoin maximal. Ne pas sommer les soldes mensuels.
- Exclusions : périmètres écartés.

## Chargement Power BI Desktop / Power Query
1. Télécharger le ZIP depuis DIAVIFIN et l'extraire dans un dossier privé. Ne jamais déposer les exports réels dans le GitHub public.
2. Importer les CSV nécessaires comme sources Texte/CSV, encodage UTF-8, délimiteur point-virgule, sans détection automatique des types.
3. Dans Power Query, conserver les codes de comptes généraux et tiers, identifiants et empreintes en Texte. Appliquer les types du manifeste : les décimales ont un point (culture en-US), les dates sont ISO. Les cellules vides sont nulles, jamais zéro. La conversion numérique BI peut arrondir ; le CSV conserve les chaînes décimales sources.
4. Filtrer un dataset_digest unique avant de créer les relations du manifeste, à sens unique de la dimension vers les faits. Pour plusieurs jeux de données, construire des clés composites dataset_digest + identifiant ; ne pas rapprocher deux révisions silencieusement.
5. Contrôler les totaux du tableau de bord, les lignes manquantes, les signes et les relations ; vérifier les valeurs exactes séparément. N'utiliser qu'un grain de faits par mesure.
6. Publier uniquement dans un espace privé autorisé, avec politiques de sécurité et accès validés. La publication Power BI Service, passerelle, actualisation automatique et accès SQL direct ne sont pas activés par ces exports.

Les CSV protègent les textes susceptibles d'être interprétés comme des formules ; les nombres signés légitimes ne sont pas altérés. Excel conserve les codes en texte et fournit des colonnes exactes complémentaires pour les décimales, car sa précision numérique est limitée. Tests ciblés et API préparés ; aucune exécution réelle de Power BI Desktop/Service, aucune migration Neon, aucune autorisation de production.
