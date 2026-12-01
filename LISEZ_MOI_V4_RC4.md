# DIAVIFIN V4.0 RC4 — Lettrage et rapprochement bancaire

**Build 4.0-rc4 · NO-GO production.**

Cette version conserve les imports des versions RC1 à RC3. Le nouveau moteur `backend/matching.py` exploite les données effectivement persistées du dossier collaboratif. Il ne crée pas de seconde comptabilité et ne modifie pas les écritures, les factures ou les règlements existants.

## Utilisation

1. Sauvegarder le projet, les données, le fichier `.env` et les clés existantes avant installation. Ne jamais les publier sur GitHub.
2. Installer cette version dans un environnement de recette. Aucun ajout de variable `.env`, de base Neon ou de clé Cloudinary n'est requis.
3. Importer les tiers, les factures et règlements, puis les relevés bancaires via le centre des importations. Le journal contrôlé reçoit les écritures détaillées (notamment depuis Sage), ensuite approuvées.
4. Valider les pièces et les relevés selon le circuit existant. Déclarer un règlement effectif seulement après contrôle de sa preuve et de sa date réelle.
5. Dans le centre des imports ou les encours clients/fournisseurs, ouvrir « Propositions de lettrage et rapprochement ». Sélectionner une date de coupure et d'affectation compatible avec un exercice ouvert.
6. Contrôler les propositions et sélectionner jusqu'à 100 brouillons. Confirmer et enregistrer. Les liens de destination ouvrent les formulaires de lettrage et rapprochement dans l'exercice concerné.
7. Soumettre les brouillons au circuit de validation indépendant. Un lettrage approuvé réduit l'encours ; un brouillon réserve la capacité sans le réduire.
8. Pour un chèque identifié, vérifier la ligne bancaire et le règlement concerné. Le moteur ne change ni le statut effectif, ni la date d'encaissement, ni la relation du règlement. Utiliser le parcours métier autorisé pour traiter le lien, sans éditer une pièce approuvée hors workflow.

## Règles exactes de correspondance

- Lettrage : facture et règlement effectif approuvés, même société, exercice, tiers, devise, sens et montant entier disponible, sans affectation active existante ; au plus une échéance. La facture est datée au plus tard à la date effective du règlement. Les dates doivent être compatibles avec la coupure. Aucun lettrage partiel ou groupé automatique.
- Banque/comptabilité : mouvement et relevé approuvés, ligne du journal contrôlé approuvé et comptabilisé, même société, exercice, compte comptable bancaire, sens et montant. Référence bancaire ou numéro de chèque renseignés et exactement concordants ; écart de date maximum de sept jours. Les à-nouveaux, contrepassations et écritures contrepassées sont exclus. La ligne et le mouvement ne doivent avoir aucun rapprochement actif.
- Chèques : même compte bancaire, exercice, sens, montant et numéro exact (zéros initiaux préservés) ; date bancaire comprise entre la date de règlement et les 90 jours suivants ; date de compensation déjà déclarée et tiers bancaire, s'ils existent, doivent être cohérents. Un règlement encore en attente peut être identifié. Pas de recherche approximative dans les libellés.
- Les groupes avec plusieurs candidats sont écartés : aucune sélection arbitraire. Les affectations actives futures, invalides ou non approuvées réservent leurs extrémités pour la sélection automatique. Les périodes fermées et exercices scellés bloquent les propositions de création.

## Architecture et SQL

Le frontend `frontend/matching.html` appelle `GET /api/collab/workspaces/{wid}/matching?as_of=AAAA-MM-JJ` et `POST .../matching/commit`. Le serveur recalcule les propositions sous verrou de dossier et vérifie la révision, les identifiants et les droits. Le commit réutilise `collaboration.commit_workspace`, `business_cycle`, `bank_controls` et les validateurs existants. Toute erreur annule le lot entier. Les lignes sont créées dans le registre pilote indexé, pas dans le journal SQL normalisé officiel. Le navigateur n'impose pas les montants ni les identifiants des pièces. L'identification des chèques est une consultation, non une mutation.

Relations SQL cibles contrôlées : `operations.payment_allocation` vers `operations.invoice`, `operations.invoice_due`, `treasury.payment` ; `treasury.payment` vers `treasury.bank_transaction` ; `treasury.reconciliation` vers `treasury.bank_transaction`, `accounting.journal_line` ; `treasury.bank_transaction` vers `treasury.bank_statement` ; `treasury.bank_statement` vers `treasury.bank_account` ; `treasury.bank_account` et `accounting.journal_line` vers `accounting.account` ; `accounting.journal_line` vers `accounting.journal_entry`. Les relations sont protégées par les clés composites `company_id`. Les contrôles historiques d'intégrité sont conservés. Aucune nouvelle table ou migration.

## Vérifications et limites

Exécuter `python tests/test_matching_v4rc4.py`, `python tests/smoke_matching_v4rc4.py` (Chromium et Playwright) et `python tools/audit_cloud7.py`. Les résultats ciblés sont consignés dans `docs/V4_RC4_TEST_RESULTS.json` ; l'audit statique des relations figure dans `docs/V4_RC4_AUDIT.json`.

Jeu de données fictif : facture, règlement effectif et mouvement bancaire de 1 200 MAD, chèque 000012 au 20/02/2026. Deux brouillons persistés, une identification de chèque. Encours 1 200 avant approbation, zéro après approbation. Refus des doublons, des groupes ambigus, des écritures hors société et des accès non autorisés. Les tests portent sur SQLite et le modèle SQL statique ; PostgreSQL réel, Neon, Cloudinary et Sage natif restent à recetter. Le projet conserve son verrou de production.

Le rapprochement ne couvre pas encore les règlements partiels, paiements groupés, montants différents, commissions, rapprochements interexercices, devises étrangères côté banque, libellés sans référence exacte ou numéros de chèque uniquement enfouis dans le texte. Les plafonds de recette sont 20 000 enregistrements par dossier analysé et 100 propositions par commit. Les performances sur gros volumes restent à mesurer. Les écritures et paiements importés non validés ne sont pas automatiquement comptabilisés. Les rapports et liens ne prouvent pas à eux seuls la réception des fonds.
