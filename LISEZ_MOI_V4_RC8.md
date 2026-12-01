# DIAVIFIN V4.0 RC8 — données BI opérationnelles

Build `4.0-rc8`, recette uniquement. Aucun changement de schéma SQL, aucun nouveau secret ou paramètre `.env`. Les anciens outils BI, de direction et de préconsolidation sont conservés.

## Utilisation

1. Sauvegarder les données et conserver le `.env` et les clés de chiffrement. Démarrer le serveur collaboratif.
2. Depuis le centre d'importation ou le Reporting & BI Center, ouvrir **Données BI opérationnelles V4** (`/operational-bi`).
3. Choisir de un à six dossiers en accès complet, un exercice par dossier. Un reçu d'états financiers RC15 du même exercice est facultatif ; sa période propre figure dans Sources. Une source RC15 reste analytique, même si la balance d'origine est approuvée.
4. Vérifier et calculer, puis télécharger le ZIP. Si la révision a changé ou si les droits ont été révoqués, recalculer après rechargement : le serveur refuse l'ancien export. Les statuts sont ceux du registre actuel et ne sont pas reconstitués historiquement à la clôture.
5. Décompresser les 13 CSV et leur manifest ensemble dans un dossier protégé. Créer un paramètre texte `Operational_Folder` dans Power Query, puis une requête vide `Operational_Dataset` et coller le contenu de `integrations/powerbi/Operational_Dataset.pq` dans son éditeur avancé. Créer une requête de référence par table, par exemple `= Operational_Dataset[Journal]`. Actualiser après remplacement de l'intégralité du dossier par une nouvelle extraction ; ne jamais concaténer des instantanés.

## Grain et relations

| Table | Grain et limite |
| --- | --- |
| Sources | Une ligne par dossier/exercice, révision, devise, source RC15 facultative |
| Journal | Une ligne par ligne d'écriture contrôlée, avec statut et provenance Sage |
| Balance | Une ligne par compte mouvementé dans le journal approuvé ; exhaustivité non démontrée |
| Factures | Une pièce de l'exercice ; montants et encours distincts, nul si non éligible |
| Reglements | Un règlement de l'exercice, statut et affectation éligible |
| TVA | Une ligne documentaire de facture, distincte de l'exigibilité/déduction |
| Releves | Un relevé, solde déclaré et calculé, contrôle de concordance documentaire |
| Banque | Une opération du relevé, numéro de chèque conservé comme texte |
| Immobilisations | Une fiche permanente actuelle, pas une VNC historique |
| Imports | Un reçu d'import ; la reprise Sage peut partager l'empreinte d'un import antérieur |
| Indicateurs | Un indicateur RC15 (si reçu sélectionné et revérifié) |
| Etats | Une rubrique RC15 (Bilan, CPC, ESG, si reçu sélectionné et revérifié) |
| Alertes | Un constat documentaire ou une réserve |

Modèle Power BI : Sources[source_id] vers les tables de faits sur source_id (filtrage simple, un à plusieurs). Pour relier les factures aux lignes TVA, utiliser invoice_key ; pour les relevés aux mouvements, statement_key. Éviter les chemins actifs redondants : par exemple Sources -> Factures -> TVA plutôt que deux chemins actifs vers TVA ; même principe pour Banque. Ne jamais joindre des identifiants locaux seuls entre dossiers. Les valeurs exactes sont conservées en texte ; le script M crée des colonnes numériques suffixées `_number` seulement si la précision conservatrice est compatible (15 chiffres au maximum et quatre décimales). Les champs d'identité, dates et statuts sont conservés en texte dans la requête de base : typer les dates dans des requêtes de référence et filtrer les statuts avant mesure. Les valeurs absentes ne sont pas des zéros. Ne pas sommer des ratios, rubriques dérivées, montants de statuts incompatibles, soldes de relevés successifs ou sociétés différentes. Les avoirs ont un signe documentaire explicite dans TVA ; ne pas sommer le TTC des factures ordinaires et avoirs sans tenir compte du type.

Le manifeste contient les noms de colonnes, nombres de lignes, clés, relations et empreinte de l'extraction. Le serveur recalcule cette empreinte avant le téléchargement et vérifie les relations ; Power Query contrôle le schéma, les nombres, les clés et la cohérence des identifiants d'extraction, pas une signature cryptographique des fichiers locaux. L'exécution M dans Excel/Power BI Desktop et l'actualisation cloud ne sont pas testées ici.

## Architecture et sécurité

Une lecture cohérente utilise le verrou de dossier existant et la révision SQL pilote ; les droits sont vérifiés avant chaque extraction. Le moteur de journal construit la balance lors du même parcours. Le registre TVA, l'analyse commerciale, les reçus d'import, les immobilisations et RC15 réutilisent les validateurs existants. Pas de nouvelle table de stockage ni de double écriture. Le ZIP ne contient pas les fichiers sources bruts ni les clés de connexion. Les exports contiennent néanmoins des données sensibles et doivent rester protégés. Pas de connexion publique Power BI ni d'identifiants Neon en clair. L'export est limité à 30 000 lignes au total, dossiers de 30 000 enregistrements au plus, 500 immobilisations actives par dossier, devise de base MAD. Aucun recalcul fiscal légal, aucune certification des comptes, aucun total multisociétés. Les statuts actuels peuvent différer des statuts historiques à une date donnée.

## Recette

Consulter `docs/V4_RC8_TEST_RESULTS.json` et `docs/V4_RC8_AUDIT.json`. Les tests utilisent des données fictives, la base pilote locale et Chromium ; PostgreSQL réel, Neon, Cloudinary, Power BI Desktop et la production ne sont pas validés. Les tests de charge et l'optimisation des gros dossiers, le passage vers le SQL normalisé et la synchronisation Sage native restent nécessaires.
