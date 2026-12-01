# DIAVIFIN V4.0 RC2 — Centre d'importation multisource

**Build 4.0-rc2 | Candidat de recette | NO-GO production.**

Cette version reprend exactement la V4.0 RC1 et conserve son import Sage i7 contrôlé. Elle ajoute un centre d'importation serveur avec deux contrats CSV explicites, sans nouveau modèle de données concurrent, sans modification de `.env` ni migration SQL supplémentaire.

## Installation et accès

1. Sauvegarder le projet, la base, les documents et les clés existantes. Travailler avec une copie de recette, sans données réelles.
2. Installer la RC2 avec les scripts existants (`INSTALL_WINDOWS.bat` si nécessaire, puis `START_WINDOWS.bat`). Ne pas remplacer `.env` ni les clés.
3. Se connecter au portail `/collaboration`, sélectionner le dossier, puis **Centre des importations V4.0**. Le lien existe également dans la barre du dossier partagé.
4. Sélectionner un exercice ouvert et une source. Télécharger le modèle CSV correspondant ou coller un CSV UTF-8 à séparateur point-virgule.
5. Prévisualiser, vérifier les références, confirmer la source et créer le lot. Utiliser les liens des modules réellement alimentés. Les lignes sont des brouillons soumis aux droits et à la validation habituels.

## Contrats d'importation

### Référentiel clients / fournisseurs

```csv
code;legal_name;is_customer;is_supplier;ice;account_code
C001;Client fictif;1;0;001234567890123;
F001;Fournisseur fictif;0;1;;
```

- `code`, `legal_name` : obligatoires ; au moins une qualité client/fournisseur, les deux indicateurs valent 0 ou 1.
- `ice` facultatif, conservé comme texte, sans validation officielle de l'ICE. `account_code` facultatif, exact et préexistant dans la société. Aucun compte n'est déduit du nom ou de l'ICE.
- Les tiers existants strictement identiques sur les champs importés sont conservés ; un conflit ou un code ambigu/archivé bloque tout le lot. Aucune mise à jour automatique.
- Les tiers sont des référentiels permanents de la société, non dupliqués par exercice. L'exercice sélectionné fixe le contexte du reçu.

### Relevés bancaires

Prérequis : exercice et période ouverts, compte bancaire existant dans la devise de base, bornes du relevé et soldes réels saisis explicitement. Pour l'exemple ci-dessous, ouverture 1000, clôture 1140, période du 01/02/2026 au 28/02/2026.

```csv
operation_date;value_date;original_label;bank_reference;cheque_number;debit;credit;reported_balance;party_code
2026-02-01;2026-02-02;Cheque 000012;REF-A;000012;50;0;950;F001
2026-02-03;;Virement recu;REF-B;;0;200;1150;C001
2026-02-03;;Frais;REF-C;;10;0;1140;
```

- Dates ISO AAAA-MM-JJ ; libellé requis. Débit bancaire = sortie ; crédit = entrée. Un seul montant strictement positif par ligne, jusqu'à quatre décimales, sans séparateur de milliers. Virgule ou point décimal accepté.
- Les lignes suivent l'ordre chronologique. Les soldes intermédiaires fournis et le solde final sont contrôlés exactement avec `Decimal`, sans arrondi silencieux. Les montants doivent respecter les limites du pilote.
- La date de valeur, la référence, le numéro de chèque, le solde intermédiaire et le code tiers sont facultatifs. Le code tiers doit exister et être non ambigu ; aucune attribution automatique à partir du libellé. Les zéros des références textuelles sont préservés si présents dans le CSV original.
- Une seule transaction SQL pilote crée le relevé et toutes ses lignes, liées à leur parent. La réimportation de la même source, un chevauchement avec un relevé ou un reçu historique ou une période clôturée bloque le lot. Aucun rapprochement ni mouvement comptable n'est inventé.
- Pour éviter qu'Excel transforme les codes/numéros de chèques, conserver les colonnes d'identifiants au format texte avant export CSV UTF-8. Les fichiers `.xlsx`, PDF ou OCR directs ne sont pas intégrés à ce nouveau parcours.

Limites : 2 000 lignes et 750 000 octets UTF-8 par lot. Le relevé doit être fourni en entier et ne doit pas être divisé en fragments de périodes qui se chevauchent. Si un fichier diverge, corriger la source puis refaire la prévisualisation. Les brouillons restent modifiables dans les écrans existants ; le reçu d'origine ne change pas. Pour corriger un lot, utiliser les procédures de correction contrôlées, ne pas forcer un deuxième import.

## Architecture et contrôle SQL

```text
CSV tiers / CSV banque / import Sage existant
  -> contrat, prévisualisation et empreinte
  -> habilitations, verrou de dossier, révision et confirmation
  -> commit_workspace (transaction unique)
  -> registre pilote + index pilot_records + historique + imports.batch
  -> formulaires métier et reçu immuable
```

Le moteur RC2 réutilise `operations.party`, `treasury.bank_statement`, `treasury.bank_transaction` et `imports.batch` comme types de données du registre pilote. Il ne crée pas de journal officiel et n'écrit pas directement dans les tables normalisées cibles. Le manifeste du reçu contient l'empreinte SHA-256 du texte CSV reçu, le contexte, la révision source, les identifiants créés et leur empreinte au moment de la création. Il n'archive pas le fichier source brut dans Cloudinary ; conserver le justificatif original dans le coffre prévu à cet effet. L'historique et la restauration SQLite vérifient les créations contre leurs révisions historiques. Le reçu ne certifie pas la qualité du document source ni l'exhaustivité des lignes. Les transactions génériques conservent leurs contrôles ; les reçus RC2 ne peuvent être fabriqués ni modifiés par ces routes.

Les six relations composites du modèle normalisé cible ont été vérifiées statiquement (avec `company_id`) :

| Source | Colonne de référence | Cible |
|---|---|---|
| operations.party | account_id | accounting.account |
| treasury.bank_statement | bank_account_id | treasury.bank_account |
| treasury.bank_statement | period_id | core.period |
| treasury.bank_transaction | statement_id | treasury.bank_statement |
| treasury.bank_transaction | party_id | operations.party |
| imports.batch | period_id | core.period |

Aucune migration SQL supplémentaire. L'audit statique recense 150 tables, 727 clés étrangères, 304 index explicites, 223 définitions de routes, 0 erreur détectée. Le registre pilote reste la source d'écriture, et le modèle normalisé reste une cible de migration. Le nettoyage mutualise la construction de l'index des enregistrements précédents dans le chemin transactionnel partagé, sans enlever de validateur.

## Recette et limites

- 14 scripts ciblés réussis dans cet environnement (SQLite/API, Chromium avec transport de test FastAPI, restauration, contrôles Sage RC1 et audit statique). Pas de recette exhaustive.
- Nouveau scénario : 3 fiches tiers (2 puis 1 nouvelle, 2 identiques conservées), 1 relevé et 3 opérations persistées/indexées, absence de facture ou journal inventé, contrôle des permissions, des doublons et des empreintes. Vérification des écrans de destination.
- Les deux nouvelles recettes sont intégrées à `run_recipe.py`. Voir `docs/V4_RC2_TEST_RESULTS.json` et `docs/V4_RC2_AUDIT.json`.
- PostgreSQL réel, Neon et Cloudinary réels, synchronisation native Sage et performances sur de gros dossiers restent à valider. Ne pas déployer en production. Aucune modification distante GitHub n'a été effectuée.
- La prochaine étape sera l'import explicite des factures, lignes et échéances, puis des règlements, des immobilisations et des propositions de rapprochement. Une écriture comptable n'est pas à elle seule une facture, un relevé bancaire ou une déclaration fiscale.
