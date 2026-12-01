# DIAVIFIN V2.0 RC22 — Comptabilité générale

Candidat de recette, pas de comptabilité officielle certifiée ni de déploiement définitif.

## Accès

- HTML autonome : accueil > Comptabilité générale, ou menu « Comptabilité · Saisie & journal ». Démonstration fictive en mémoire, non persistante. Ne pas saisir de données réelles dans cette démonstration.
- Mode serveur : démarrer selon le README, ouvrir le portail collaboratif, choisir le dossier, puis Comptabilité générale. Le menu principal du dossier ouvre également ce volet. Les données réelles doivent être saisies seulement après réception et validation de l'environnement.
- Configurer société MAD, exercice, périodes, comptes et journaux. Le responsable habilité peut installer 22 comptes indicatifs et six journaux (AC, VT, BQ, CA, OD, AN), puis 11 subdivisions PCSI facultatives. Les comptes existants ne sont pas écrasés. Pour le plan complet, utiliser le catalogue des comptes et son import, après validation comptable.

## Parcours

1. Choisir le journal, la date comptable et la période ouverte ; renseigner numéro, pièce justificative, libellé et date de pièce facultative.
2. Saisir au moins deux lignes, avec comptes mouvementables et montants positifs, une seule colonne par ligne. Le bouton Compléter la dernière ligne calcule le montant d'équilibrage ; il ne choisit pas le compte et ne déduit pas la fiscalité.
3. Enregistrer l'écriture complète en brouillon. Une écriture composée reste une transaction indivisible. Le serveur refuse le déséquilibre, les doublons, les dates invalides et les références incohérentes.
4. Soumettre, faire contrôler par un collaborateur distinct, puis comptabiliser selon les droits. Les brouillons et les écritures en validation ne sont pas des mouvements comptabilisés.
5. Consulter le journal, le grand livre par compte, le solde cumulé, la balance à six colonnes (ouverture, mouvements, clôture, débit/crédit). Export CSV de l'exercice. Les contreparties affichées sont tous les comptes du sens opposé de l'écriture ; aucune ventilation individuelle artificielle des écritures composées.
6. Pour corriger une écriture comptabilisée, créer une contrepassation dans une période ouverte et la faire approuver ; l'original reste visible. À-nouveaux distincts des mouvements, datés du premier jour d'exercice, classes de bilan 1 à 5.

Exemple fictif, montant de TVA fourni par l'utilisateur (pas de taux prescrit) : 3421 Clients au débit 1 200 MAD ; 7111 Ventes de marchandises au crédit 1 000 MAD ; 4455 TVA facturée au crédit 200 MAD. Total débit = crédit = 1 200 MAD. Une vente immobilière exige le compte PCSI et les conditions de reconnaissance applicables ; ne pas assimiler une avance à une vente définitive.

## Architecture et limites

Les formulaires et records accounting.journal_entry / accounting.journal_line sont réutilisés ; aucun nouveau DDL. Les routes spécialisées utilisent les transactions, révisions et droits du pilote. Le contrôle central empêche les modifications génériques des écritures contrôlées ; les références structurantes utilisées sont protégées. Les 18 tables pilotes restent canoniques. Les anciennes écritures non contrôlées restent distinctes et ne sont pas intégrées automatiquement dans le grand livre RC22. La balance RC22 ne garantit pas la complétude du grand livre et ne remplace pas un rapprochement officiel. Pas de transfert automatique dans Sage, pas de liaison automatique aux factures ni de génération RC15 depuis cette balance ; passerelle normalisée inchangée (19/132). PostgreSQL réel non exécuté. Saisie MAD, deux décimales, 2 à 200 lignes, numérotation manuelle. Le plan proposé est partiel, indicatif, doit être rapproché au plan réel et au PCSI applicable, y compris les subdivisions TVA (34552 notamment). Aucun taux ou exigibilité de TVA calculés automatiquement. La clôture réglementaire, les livres légaux, la reprise des soldes et l'intégration fiscale nécessitent la validation du responsable comptable.

Référentiels à consulter : loi marocaine 9-88 relative aux obligations comptables des commerçants (articles 1 et 2 : enregistrements chronologiques, pièce justificative, partie double, livre-journal et grand livre), CGNC tomes I/II, PCSI actualisé publié par le ministère de l'Économie et des Finances : https://www.finances.gov.ma/Publication/depp/2022/Plan%20comptable%20du%20secteur%20Immobilier.pdf . Les modèles de saisie sont des aides, et non une certification de conformité.

Les tests et captures emploient des données fictives. Aucun fichier confidentiel MPI, clé ou base de travail dans la livraison.
