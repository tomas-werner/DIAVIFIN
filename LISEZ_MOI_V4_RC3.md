# DIAVIFIN V4.0 RC3 — Import commercial

**Build 4.0-rc3 · NO-GO production.**

La RC3 conserve les imports Sage, tiers et relevés bancaires des versions précédentes. Le centre des importations reçoit deux nouvelles sources CSV explicites : factures et règlements. Aucune nouvelle table, migration ou variable d'environnement n'est requise. Le registre pilote reste la source active ; le modèle normalisé reste une cible de projection en recette.

## Utilisation

1. Sauvegarder les données, la configuration locale et les clés de chiffrement. Ne pas les publier sur GitHub.
2. Installer la RC3 dans un environnement de recette avec les dépendances existantes. Ouvrir le dossier société et le Centre des importations.
3. Importer ou vérifier d'abord les fiches clients/fournisseurs, les comptes comptables et les comptes bancaires/caisses nécessaires.
4. Sélectionner le type de source, l'exercice et une période ouverte. Télécharger le modèle CSV dans l'interface. Enregistrer le CSV en UTF-8, séparateur point-virgule, dates AAAA-MM-JJ. Conserver les identifiants et numéros de chèque comme texte dans Excel.
5. Prévisualiser, comparer avec le document source, confirmer. Les identifiants des factures sont générés côté serveur, les lignes et échéances y sont liées dans la même transaction. Les reçus restent immuables et les fichiers déjà importés sont détectés.
6. Ouvrir les formulaires depuis les liens de résultat. Valider les pièces dans le circuit existant. Les factures et leurs détails/échéances doivent être approuvés pour entrer dans les encours. Un règlement doit être déclaré effectif, approuvé et affecté par le circuit existant avant de réduire un encours.

## Formats pris en charge

### Factures ordinaires : une ligne CSV par détail

```csv
direction;party_code;invoice_number;invoice_date;due_date;invoice_total;line_number;label;quantity;unit_price;discount_rate;tax_rate;account_code
sale;C001;F001;2026-02-10;2026-03-10;1200;1;Produit;2;400;0;0.2;
sale;C001;F001;2026-02-10;2026-03-10;1200;2;Service;1;200;0;0.2;
purchase;F001;A001;2026-02-11;2026-03-15;500;1;Achat;1;500;0;0;
```

Exemple fictif : les codes tiers doivent déjà exister et avoir la qualité requise. Répéter les champs d'en-tête à l'identique. Le TTC déclaré est comparé au total calculé selon les formules du modèle SQL à quatre décimales. Taux de remise et de TVA entre 0 et 1, sans détermination automatique du taux applicable. Compte de ligne facultatif et explicitement référencé. Une échéance intégrale par facture, à la date fournie. Les avoirs et échéanciers multiples ne sont pas couverts par cet import.

### Règlements

```csv
payment_reference;party_code;direction;payment_date;method;treasury_code;amount;cheque_number
R001;C001;incoming;2026-02-15;cheque;BQ1;200;000012
R002;F001;outgoing;2026-02-16;cash;CS1;100;
```

Les comptes de banque/caisse et tiers doivent exister. Références de règlement uniques par dossier pour cette importation. Le numéro de chèque est requis pour les chèques. Les règlements sont importés en attente, sans affectation, sans rapprochement automatique ni écriture définitive.

## Architecture et sécurité

Le nouveau module `backend/commercial_import.py` réutilise la prévisualisation, le verrou de révision, la transaction de `backend/import_center.py`, l'analyse commerciale existante et les règles d'accès du registre pilote. Il réutilise les formulaires `operations.invoice`, `operations.invoice_line`, `operations.invoice_due`, `treasury.payment`. Les liens de navigation directe du frontend ont été étendus à ces formulaires. Les reçus RC2 restent compatibles. L'audit statique vérifie 18 références du centre d'importation, y compris les relations d'affectation déjà existantes, et leur clé composée par société dans le SQL cible.

## Tests et limites

Onze scripts ciblés réussis, dont deux tests Chromium. Le scénario synthétique crée deux factures, trois détails, deux échéances et deux règlements ; les factures approuvées apparaissent dans les encours (1200 et 500 MAD). Test de restauration isolée, refus des doublons et des références invalides. Voir `docs/V4_RC3_TEST_RESULTS.json` et `docs/V4_RC3_AUDIT.json`. Aucun fichier Sage réel du client, compte Neon, Cloudinary, ni serveur PostgreSQL réel n'a été utilisé dans cette étape. Le plafond CSV reste 2000 lignes et 750000 octets, les pièces sont dans la devise de base, sans conversion. Pas d'import XLSX/PDF natif, de source brute Cloudinary, de comptabilisation ni d'affectation automatique. Les références présentes et les fichiers identiques sont contrôlés, mais les sources modifiées ou les identifiants métier changés nécessitent une revue humaine. Les exemples ne déterminent pas la fiscalité applicable.
