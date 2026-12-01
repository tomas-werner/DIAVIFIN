# DIAVIFIN V4.0 RC7 — Imports XLSX et PDF structurés

**Build `4.0-rc7` — NO-GO production.** Cette version conserve les circuits de validation existants. Elle ne crée pas une deuxième base d'import ni une nouvelle écriture comptable définitive.

## Installation et utilisation

1. Sauvegarder le dossier applicatif, la base et les clés de chiffrement. Ne pas écraser `.env` ni les clés existantes. Les dépendances `openpyxl`, `defusedxml` et `PyMuPDF` figurent déjà dans les exigences du backend.
2. Démarrer avec le lanceur habituel. Ouvrir le dossier collaboratif de la société, puis **Centre des importations V4.0**.
3. Choisir le type de lot, l'exercice et, lorsqu'elle est nécessaire, la période. Pour un relevé bancaire, choisir le compte existant et renseigner ses dates et soldes source exacts.
4. Charger le CSV habituel ou un fichier XLSX/PDF. Pour XLSX, sélectionner la feuille visible, la ligne d'en-tête et éventuellement la dernière ligne. Pour PDF, sélectionner une page et un tableau structuré. Examiner les titres et l'échantillon de données.
5. Associer chaque champ obligatoire à une seule colonne. Les titres exacts du modèle CSV sont présélectionnés ; vérifier explicitement les autres correspondances. Convertir. Les données normalisées sont visibles en lecture seule ; changer la sélection ou le mapping impose une nouvelle conversion.
6. Facultativement cocher l'archivage de l'original. Ce choix exige les droits de dépôt documentaire et la clé du coffre existante. Prévisualiser, vérifier la totalité des données et confirmer la source, le périmètre et les montants. Les lignes sont enregistrées en brouillon ; ouvrir leurs modules via les liens du résultat. Les fichiers sources archivés restent téléchargeables dans le coffre.

## Formats pris en charge

- XLSX : les six lots du centre existant — tiers, banque, factures, règlements, immobilisations et mouvements d'immobilisations. Les données doivent respecter les modèles et référentiels métier. Les cellules Excel de type date sont converties en ISO, ainsi que les dates textuelles JJ/MM/AAAA ; les taux Excel natifs sont acceptés sur les champs de taux. Les références sensibles numériques exigent un masque explicite de zéros ; le texte conserve les zéros initiaux. Les formules/erreurs dans les cellules utilisées, macros, liens externes, objets embarqués et fichiers non admissibles sont refusés. Aucune formule n'est évaluée.
- PDF : extraction de tableaux textuels délimités par des lignes, sur **une seule page et un seul tableau sélectionnés par lot**, uniquement pour le relevé bancaire. Les scans/OCR, mises en page non structurées et agrégation automatique multipage ne sont pas pris en charge. En cas de doute utiliser l'export bancaire CSV/XLSX. Un relevé complet multipage ne doit pas être fragmenté artificiellement pour contourner les contrôles de soldes et de chevauchement.
- CSV : parcours antérieur conservé. Le grand livre Sage reste traité par son import spécialisé.
- Limites : fichier original 2 Mio, XLSX décompressé 16 Mio, 80 colonnes, 2 000 lignes de données sélectionnées, PDF de 20 pages maximum, CSV normalisé 750 000 octets. Les colonnes manquantes obligatoires sont signalées ; les champs conditionnels restent soumis aux validateurs métier. La conversion ne devine ni catégories ni comptes, ni montants manquants. Les formats texte des codes sensibles doivent être conservés à la source : il est impossible de retrouver un zéro déjà perdu dans Excel.

## Architecture et sécurité

`backend/source_formats.py` : extraction bornée, mapping, conversion canonique. `backend/import_center.py` : contrôle des habilitations, planification des créations et validation de la preuve de source à la prévisualisation **et** à la confirmation. Le reçu conserve le SHA-256 du document original et du CSV normalisé, le nom, le format, le mapping, la plage et le lien documentaire éventuel ; il ne contient pas le fichier encodé. Les reçus CSV historiques restent compatibles.

L'archivage optionnel passe par le service commun `store_document` du coffre, avec chiffrement AES-GCM, quota, déduplication et droits. Le dépôt original et la création des lignes/reçu partagent une transaction SQL ; une erreur de clé ou de quota annule tout le lot. Le miroir Cloudinary est tenté **après** validation de cette transaction, uniquement si configuré. Une erreur du miroir ne supprime pas l'original chiffré en base. Le statut cloud est affiché et la resynchronisation documentaire existante reste disponible. Le document est lié au reçu par `record_id`, contrôlé applicativement dans le dossier ; le lien n'est pas une nouvelle FK physique vers le registre. Pour respecter `pilot_vault_documents.media_type VARCHAR(64)`, le XLSX est enregistré comme `application/octet-stream` (le type MIME standard XLSX mesure 65 caractères) ; son extension et sa preuve de format restent conservées. Le téléchargement est une pièce jointe, jamais exécutée côté serveur.

`restore_copy.py` : vérifie le document lié et sa preuve, déchiffre et reconvertit l'original archivé pour comparer le SHA-256 du CSV normalisé. La vérification historique des reçus et les contrôles d'intégrité du coffre sont maintenus. `deployment.py` limite également les requêtes de source/import en mode local. Aucune nouvelle migration SQL ni variable `.env` obligatoire.

## Recette réalisée

14 contrôles ciblés réussis, comprenant 13 scripts Python (dont deux scénarios Chromium) et l'audit statique SQL. Le nouveau scénario serveur vérifie deux tiers XLSX, une tête de relevé et deux mouvements PDF, le chèque `000012`, la preuve SHA-256, le rejet des formules/mappings ambigus et des accès non autorisés, le rejet de soldes divergents, l'annulation atomique si la clé manque et la restauration de deux originaux. Le navigateur a vérifié le mapping sur mobile et la création réellement persistante. Les tests précédents Sage, CSV, rapprochements, immobilisations, fiscalité, coffre, restauration, schéma et HTTPS local ont également été rejoués.

Audit statique : 150 tables normalisées, 727 clés étrangères, 304 index déclarés, 230 définitions de routes. Zéro erreur statique détectée. Le stockage actif demeure le registre pilote ; le schéma comptable normalisé est la cible. Le PostgreSQL réel, Neon, Cloudinary et les documents réels de l'utilisateur n'ont pas été testés. Les tests de schéma comprennent la compilation PostgreSQL, mais pas son exécution. Les PDF de recette sont synthétiques.

## Prochaine priorité

Contrôler les exports directs vers Power BI et la fraîcheur des données entre comptabilité, trésorerie, fiscalité et analyse financière ; puis recetter la persistance et le déploiement sur PostgreSQL réel. Les sources PDF non structurées, les relevés multipages, les échéanciers multiples et les traitements avancés doivent faire l'objet de recettes séparées.
