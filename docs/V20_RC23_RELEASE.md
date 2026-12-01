# DIAVIFIN V2.0 RC23 — Comptabilité générale et reprise Sage MPI

**Candidat de recette, non certifié, non déployé en production.** La livraison privée contient des écritures réelles. Elle ne doit pas être publiée dans un dépôt public, une page statique publique ou un service de prévisualisation externe. Aucun envoi vers un service tiers n'est effectué.

## Démarrage rapide

- `DIAVIFIN_MPI.html` : double-cliquer ou ouvrir dans Chrome/Edge. Le dossier MY PROMOTION IMMOBILIÈRE (MPI), devise MAD, et les exercices 2023–2026 sont préchargés. Le volet Comptabilité générale s'ouvre automatiquement, exercice 2026. Sélectionner l'exercice dans la barre supérieure. Naviguer entre Vue d'ensemble, Saisie, Journal & contreparties, États comptables, Contrôles Sage, Plan & journaux. Les boutons Grand livre et Balance ouvrent les vues existantes du projet. Si le navigateur empêche l'ouverture locale, servir le fichier en boucle locale (par ex. `python -m http.server 8765 --bind 127.0.0.1` dans le dossier, puis `http://127.0.0.1:8765/DIAVIFIN_MPI.html`). Ce serveur est uniquement destiné à un essai individuel sur ordinateur.
- `DIAVIFIN.html` : version générique sans extraction MPI. La simulation fictive est accessible via Comptabilité générale > Simulation du circuit. Seule cette version (sans données réelles) peut servir à une démonstration publique. Pas d'authentification dans le HTML statique.
- Saisie locale : les brouillons sont séparés de Sage, enregistrés dans IndexedDB si accessible, exportables et modifiables. Sauvegarder le JSON et les CSV avant de fermer, notamment en mode navigation privée. La simulation du circuit de contrôle est distincte. Ne pas traiter la saisie locale comme un journal officiel.

## Données privées intégrées

Sources `private/mpi 2023.txt`, `mpi 2024.txt`, `mpi 2025.txt`, `mpi 2026.txt`, format Sage i7 CP850 neuf colonnes tabulées. Une version par exercice. Les montants, numéros de comptes, libellés, dates, pièces, lettrages, soldes cumulés et numéros de ligne source sont préservés (espaces périphériques normalisés). Les identifiants de fichiers sont SHA-256. Aucun solde ni libellé de compte manquant n'est inventé.

| Exercice | Lignes | Total débit = crédit MAD | RAN | Pièces absentes | Dernière date |
|---|---:|---:|---:|---:|---|
| 2023 | 104 | 28 147 082,90 | 6 | 21 | 31/12/2023 |
| 2024 | 549 | 1 143 783 472,15 | 16 | 57 | 31/12/2024 |
| 2025 | 4 218 | 3 351 075 156,63 | 80 | 97 | 31/12/2025 |
| 2026 | 5 509 | 1 910 567 277,77 | 3 254 | 63 | 30/09/2026 |

10 380 lignes, 109 numéros de compte distincts, 238 lignes sans pièce. Aucun doublon exact ni solde cumulé discordant détecté selon le parseur. Les totaux incluent les RAN et ne représentent pas du chiffre d'affaires. Les dates des exercices sont paramétrées en années civiles ; aucun statut de clôture officielle n'a été déduit. Les informations légales non fournies restent vides.

## Comptabilité et contrôles

- Saisie composée, pièce obligatoire, journal, compte mouvementable, date d'exercice, montants positifs à deux décimales, une seule colonne par ligne, au moins deux comptes distincts, équilibre exact, contrôle de doublon de numéro de journal, périodes fermées, RAN classes 1–5 au premier jour. Aucun taux fiscal calculé.
- Journal historique : filtre exercice / journal / recherche / état ; regroupements candidats par date + journal + pièce. Les comptes du sens opposé sont des contreparties possibles uniquement si le groupe est équilibré, distinct et non nul. Une référence peut regrouper plusieurs écritures ; pas de rapprochement certain ni de réimputation. Pièces manquantes, RAN et groupes déséquilibrés non appariés.
- Grand livre brut et balance Sage : ouverture nette par compte, mouvements bruts hors RAN, soldes de clôture ; états et historique ne sont pas modifiés par les brouillons.
- Bilan synthétique et CPC + extrait ESG comparatifs indicatifs par préfixes CGNC/PCSI. Pour la trésorerie, les soldes de chaque compte 5141/5541 sont classés selon leur signe ; c'est une proposition de reclassement, sans écriture comptable. Les états sont calculés à partir des imports actifs, et sont distincts des états officiels saisis. Les dates observées ne prouvent pas la clôture. Les balances sont rapprochées arithmétiquement ; les résultats ne sont pas des états certifiés. Le plan réel complet et les subdivisions PCSI/TVA doivent être validés. ETIC, tableau de financement, ESG détaillé et déclarations fiscales non établis automatiquement.
- Contrôles : continuité N-1 / RAN N, pièces manquantes, soldes cumulés, doublons potentiels et groupes de pièces. Vérifier les écarts d'affectation de résultat et les reclassements avec les pièces source.

Référentiels : loi 9-88 relative aux obligations comptables des commerçants, articles 1 et 2 (https://amdie.gov.ma/wp-content/uploads/2024/01/Obligations-comptables-commercants.pdf) ; plan comptable du secteur immobilier (https://www.finances.gov.ma/Publication/depp/2022/Plan%20comptable%20du%20secteur%20Immobilier.pdf). Le CGNC/PCSI complet et les intitulés des sous-comptes Sage ne sont pas fournis dans les TXT.

## Mode collaboratif — intégration réelle dans un nouveau dossier de recette

1. Installer et démarrer le serveur conformément au README RC22 (port 8080 par défaut), créer un administrateur et configurer MFA selon les règles de réception.
2. À la racine, dans l'environnement Python du projet : `python tools/load_mpi_workspace_rc23.py --login VOTRE_LOGIN`. Le script demande confirmation et mot de passe/MFA sans les enregistrer. Il crée un nouveau dossier par l'API authentifiée sur la boucle locale, jamais un écrasement. Attribuer explicitement les droits aux collaborateurs autorisés.
3. Le dossier contient les historiques et le référentiel provisoire. Le registre contrôlé serveur réutilise la transaction RC22 et les rôles distincts de soumission/contrôle/comptabilisation. Les 10 380 lignes historiques restent des imports, pas des écritures contrôlées postées. La balance des nouvelles écritures postées est consultable séparément ; aucune fusion automatique avec Sage. Éviter les doublons en cas de réimport ultérieur. Ne pas effectuer de saisie officielle avant validation de la reprise, des périodes ouvertes et du plan.
4. Reconstitution : `python tools/prepare_mpi_rc23.py` puis `python build.py --mpi`. `python build.py` produit seulement le HTML générique. Les fichiers privés sont exclus par `.gitignore` ; le ZIP de livraison privé contient volontairement les données réelles et doit rester en accès restreint.

Architecture : le DDL PostgreSQL et les mécanismes transactionnels RC22 sont conservés sans nouvelle migration. Test du nouveau chargement par API dans SQLite isolée ; PostgreSQL réel, déploiement extérieur, recette de production, sécurité de l'hébergement et test de navigation sur appareil final restent à réaliser.
