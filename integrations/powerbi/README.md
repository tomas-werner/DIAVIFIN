## V4.0 RC8 — extraction opérationnelle

`Operational_Dataset.pq` : importer ensemble les 13 CSV exportés depuis `/operational-bi`. Paramètre `Operational_Folder`, requête `Operational_Dataset`. Les montants exacts restent en texte, colonnes numériques conservatrices suffixées `_number`. Voir `LISEZ_MOI_V4_RC8.md` pour les grains, relations et limites. Aucun accès direct à Neon ni actualisation Power BI Service validée.

# Connexion BI par fichiers — DIAVIFIN V0.9

1. Dans Reporting & BI > Export BI (ou Rapports figés), choisir les versions financières.
2. Exporter le CSV BI et le CSV sources du même rapport. Pour un résultat immuable, préférer une capture historisée. Remplacer les deux CSV ensemble pour un jeu de données courant ; ne pas concaténer les exports courants successifs. Les captures ont un préfixe Fait_ID propre, mais représentent des versions distinctes et ne doivent pas être sommées.
3. Dans Power BI Desktop > Transformer les données, créer les paramètres texte `KPI_Facts_Path` et `KPI_Sources_Path`. Indiquer les chemins locaux complets. Créer deux requêtes vides nommées `KPI_Facts` et `KPI_Sources`, puis coller le contenu des fichiers `.pq` respectifs dans l'éditeur avancé.
4. Vérifier le type numérique de Valeur et les dates. Le CSV emploie le séparateur point-virgule, l'encodage UTF-8 et des décimales avec point. Une valeur vide représente un résultat non calculable ; un zéro est un résultat calculé. La colonne amount des sources reste texte pour conserver sa représentation originale.
5. Créer une relation `KPI_Facts[Fait_ID]` (1) vers `KPI_Sources[fact_id]` (*) avec filtrage unidirectionnel. Si les faits sont dupliqués ou les sources orphelines, vérifier les fichiers et leurs captures avant de poursuivre.
6. Filtrer sur société, KPI, période et version. Pour Valeur, choisir « Ne pas résumer ». Ne pas sommer les ratios, les instantanés de bilan, les devises, les périodes superposées ou les révisions d'un même état. Contrôler Etat, Statut_version et Couverture. Le statut du workflow n'est pas une certification du calcul.

Exemple de mesure DAX de restitution d'un fait unique (pas un total financier) :

```dax
Valeur KPI sélectionnée =
IF(HASONEVALUE(KPI_Facts[Fait_ID]), SELECTEDVALUE(KPI_Facts[Valeur]), BLANK())
```

Les requêtes M sont des modèles non exécutés dans Power BI Desktop dans cet environnement. Ce n'est pas un connecteur direct, une publication Power BI Service ni une actualisation automatique : droits de fichier, passerelle, authentification et gouvernance des données restent à organiser. Ne pas publier de données confidentielles dans un espace public.

## Portefeuille multisociétés RC18

Le centre `/bi` permet de choisir au maximum six dossiers auxquels le compte a un accès complet. Dans chaque dossier, sélectionner explicitement un rapport serveur approuvé et une de ses périodes. Les rapports brouillons, anciens sans preuve, devenus obsolètes ou dont les sources ne sont pas approuvées ne sont pas exportés. L'export revalide les droits, les reçus et l'empreinte du jeu : si un dossier change, recalculer d'abord le portefeuille.

Créer le paramètre texte `Portfolio_KPI_Path` pointant vers `DIAVIFIN_Portefeuille_KPI.csv` et une requête `Portfolio_KPI` avec le fichier `Portfolio_KPI.pq`. Ce fichier contient une ligne par dossier / rapport / version financière / KPI. `fact_id` est un identifiant global de fait, distinct de `original_fact_id` (référence dans le rapport source). `workspace_id` doit rester dans le grain, car deux dossiers peuvent partager un identifiant société local. `dataset_digest` identifie l'export entier. Le rapport Power BI doit filtrer par dossier, période, devise, unité et version. Les KPI non calculables restent nuls ; les zéros restent numériques. Les montants et ratios sont restitués sans conversion et sans arrondi supplémentaire. Les champs textuels commençant par une formule potentielle sont échappés pour Excel. Les textes de réserves et les lignes comptables détaillées ne sont pas exportés : `report_partial`, `has_reserves`, `source_count` et les références permettent de revenir au rapport source.

Exemple DAX (table nommée `Portfolio_KPI`) :

```dax
Valeur KPI unique =
IF(HASONEVALUE(Portfolio_KPI[fact_id]), SELECTEDVALUE(Portfolio_KPI[value]), BLANK())
```

Pour comparer, utiliser un tableau ou une matrice avec la société/dossier en ligne, le KPI en colonne et cette mesure dans les valeurs. `candidate_comparison_key` est identique uniquement pour les KPI standards de même définition, moteur, unité, devise et période exacte (couverture identique). Ce n'est pas une certification de comparabilité comptable. Les KPI personnalisés n'ont pas de clé de comparaison commune. Désactiver les totaux et sous-totaux, ne pas additionner des captures ou devises. Contrôler les réserves, les dates et les méthodes comptables. Les rapports partiels ne sont pas des états certifiés.

Actualisation manuelle par remplacement du CSV complet. Les requêtes M et DAX sont des modèles non exécutés dans Power BI Desktop/Service ici. Aucun connecteur OAuth, passerelle, actualisation programmée ou RLS Power BI ne sont fournis. Les CSV déjà exportés ne sont pas révoqués si les droits changent ; contrôler l'accès et le partage des fichiers dans votre infrastructure. Ne jamais utiliser Publier sur le web pour les données confidentielles.

## Reporting de direction RC29.4

Utiliser le ZIP CSV de `/management-reporting`, extraire ensemble les six tables et le manifeste dans un répertoire privé. Voir `Management_Dataset.pq` et `docs/V30_RC294_RELEASE.md` pour le paramètre `Management_Folder`, les types, les relations et les limites. Aucun total automatique ni connecteur direct. Le modèle M n’a pas été exécuté dans Power BI Desktop.

## Budget analytique / réalisé RC32.1E

Exporter `DIAVIFIN_budget_analytique.csv` depuis `/workspace/{workspace_id}/analytic-budget`. Créer le paramètre texte `Analytic_Budget_Path` et une requête vide avec `Analytic_Budget.pq`. Le CSV est limité à une révision, un scénario, une période et un type de plan. Le grain inclut `workspace_id`, `company_id`, `scenario_id`, `scenario_version`, `period_id`, `plan_type`, `budget_scope`, `account_id`, `project_id`, `cost_center_id` et `digest`. Ne pas additionner différents scénarios, versions ou périodes superposées. Les axes établissement sont agrégés. Les budgets de travail ne constituent pas un budget approuvé. Le réalisé est partiel : seulement les écritures contrôlées approuvées des classes 6 et 7. Les cellules numériques vides restent nulles. Le type monétaire décimal fixe peut signaler un dépassement de capacité ; les chaînes exactes restent disponibles dans le CSV. Le modèle M est fourni à titre de préparation et n'a pas été exécuté dans Power BI Desktop. Aucun connecteur direct ni actualisation automatique.

## Cockpit de direction RC32.4F

Depuis `/direction-cockpit`, sélectionner jusqu'à six dossiers autorisés, un reçu RC15 par dossier, et éventuellement un scénario budgétaire approuvé de même période. Choisir la date de suivi fiscal. Exporter le ZIP et extraire **ensemble** ses cinq CSV et son manifeste dans un dossier local sécurisé. Créer le paramètre texte `Cockpit_Folder` et la requête vide `Direction_Cockpit`, puis coller `Direction_Cockpit.pq` dans l'éditeur avancé. Créer cinq requêtes de référence (`= Direction_Cockpit[Sources]`, etc.). Relier `Sources[source_id]` (1) aux quatre tables enfants (*) en filtrage unidirectionnel. Vérifier les lignes, les empreintes communes et les clés. L'empreinte est un identifiant de cohérence d'extraction, pas une signature de fichier.

Les colonnes décimales restent textuelles (null lorsque la source est absente) ; créer des colonnes numériques après vérification des plages et de la précision requise. Ne jamais agréger par défaut les KPI, périodes, devises, bases RC15/journal ou obligations fiscales. Le calendrier fiscal n'est pas un historique ni une preuve de conformité. Le modèle M n'a pas été exécuté dans Power BI Desktop/Service ; import, actualisation, gouvernance des accès et réconciliation métier restent à valider.


## V5 — Coûts et prévisions de projet

Depuis l'écran Coûts de revient, exporter le calcul courant, la prévision courante, une version historique ou la comparaison de deux versions en XLSX ou ZIP CSV. Les exports courants sont recalculés côté serveur et liés à leur empreinte ; les exports historiques sont liés aux reçus immuables. Extraire un seul ZIP dans un dossier privé. Créer le paramètre texte `Forecast_Export_Folder`, puis une requête `Project_Forecast_Dataset` avec le fichier `Project_Forecast_Dataset.pq`. Créer les requêtes de référence nécessaires (ex. `= Project_Forecast_Dataset[ForecastTotals]`). Les tables disponibles dépendent du type d'export. Conserver les décimales exactes en texte et créer des colonnes numériques après contrôle de précision. Les vides restent nuls. Ne pas additionner les niveaux projet, biens, immeubles, marchés et catégories, ni plusieurs versions d'une simulation. Les écarts de taux sont exprimés en points. L'empreinte commune et les comptes de lignes sont contrôlés au chargement ; les empreintes des fichiers sont disponibles dans le manifeste, sans vérification cryptographique dans M. Aucune connexion directe, publication, actualisation automatique ou exécution de Power BI Desktop n'est validée. Les accès aux fichiers exportés doivent être gérés indépendamment des droits DIAVIFIN.


### Trésorerie quotidienne V5

Le même modèle `Project_Forecast_Dataset.pq` accepte un ZIP de trésorerie (`kind=cash`). Charger les tables `CashDaily`, `CashMonthly`, `CashTotals`, `CashFlows`, `Periods` et les comparatifs d'échéances selon les besoins. Relier `Periods[period_id]` à `CashDaily[period_id]` en 1:N, filtrage unidirectionnel ; ne pas sommer les soldes de plusieurs dates ni les mêmes flux à plusieurs grains. Les dates quotidiennes sont des dates de prévision, les tensions des fins de jour et non des minima intrajournaliers. Le seuil et le solde initial restent déclaratifs. Power BI Desktop/Service non validés.


### Historique et comparaison de trésorerie V5

Exporter une version enregistrée depuis l'écran trésorerie (XLSX ou ZIP CSV) ou comparer deux versions d'un même scénario, arrêté et statut du plan. `Project_Forecast_Dataset.pq` accepte les types `cash_history` et `cash_compare`. `HistoryReceipt` identifie la version et la révision source historiques ; ne pas assimiler cette révision à celle du dossier courant. `CashVersionComparison` présente les montants en MAD, `CashDateComparison` les dates de tension et `CashMonthComparison` les soldes par mois. Les écarts sont cible moins base, non additifs entre dates. Conserver un ZIP par extraction, dans un dossier privé ; modèle M non exécuté dans Power BI Desktop/Service.


### Budget multisociété V5

Le ZIP de type `group_budget` est produit par l'API /api/collab/group-budget/export et accepté par `Project_Forecast_Dataset.pq`. Charger Members, Periods, BudgetDetail et les synthèses nécessaires. Relations 1:N sur workspace_id et month_key, à sens unique ; les identifiants comptables locaux ne constituent pas des clés globales. Ne jamais cumuler les synthèses entre elles, ni interpréter une valeur manquante comme zéro. Agrégation brute en MAD sans élimination intragroupe ; modèle Power BI non exécuté.


## V5.1 - Comparaison budget / realise normalisee (recette uniquement)

Le ZIP CSV `diavifin.normalized_budget_comparison.recipe.v1` comporte Contexte, Comparaison et Justificatifs. Avant extraction, executer `python tools/verify_budget_bi.py <export.zip> --sha256 <empreinte ZIP> --fingerprint <empreinte rapport>` depuis le checkout DIAVIFIN verifie. Relever les empreintes independamment a la source autorisee. Le controle hors ligne reutilise le contrat Python du backend ; aucune base ni connexion cloud. Il refuse les archives incoherentes, les doublons, les liens orphelins et les montants incompatibles. Ce n'est pas une signature ni une preuve de couverture comptable.

Extraire ensemble les trois CSV dans un dossier prive. Creer les parametres texte `Budget_Comparison_Folder` et `Expected_Budget_Fingerprint`, puis la requete `Normalized_Budget_Comparison` avec le modele du meme nom. Creer les trois requetes de reference `= Normalized_Budget_Comparison[Contexte]`, `= Normalized_Budget_Comparison[Comparaison]`, `= Normalized_Budget_Comparison[Justificatifs]`. Relier Comparaison[comparison_row_id] (1) a Justificatifs[comparison_row_id] (*) a sens unique. Garder les comptes CGNC 6/7 a dix chiffres, identifiants et decimales en texte ; null et zero restent distincts. Ne pas additionner les pourcentages ni multiplier les montants par les justificatifs. Convertir en colonnes numeriques seulement apres controle de precision.

Le test `python tests/test_verify_budget_bi.py` genere un exemple fictif avec le vrai exporteur : 5 grains, 5 justificatifs, 3 comparables, 1 budget seul et 1 realise seul ; montants comparables signes (debit moins credit) en MAD : -100.00 budget, -120.00 realise, -20.00 ecart. Identifiants de test au-dela de la precision Excel ; aucune conversion flottante. Comparer les resultats apres import et rafraichissement complet dans Power BI Desktop sur un poste autorise. Le moteur M, Power BI Desktop/Service, les RLS BI, la passerelle et Sage i7 restent a recetter ; aucune autorisation de production. Pas de publication sur le web.
