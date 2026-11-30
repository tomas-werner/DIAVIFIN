# DIAVIFIN V1.0 RC11 — Intégration Sage contrôlée

**Version de recette, hors production.** Cette livraison reprend la RC10 et ajoute une passerelle de collecte vers les balances du dossier collaboratif. Elle ne remplace pas Sage et ne constitue pas une certification comptable. Les références aux versions antérieures dans les guides historiques restent valables pour ces versions.

## Installation et mise à niveau

1. Conserver une copie isolée et vérifiée de la RC10. Sauvegarder les données et les clés indépendamment. Ne pas utiliser une base active.
2. Décompresser dans un nouveau répertoire ; installer Python 3.11+, Node.js 22 et Tesseract. `python -m pip install -r backend/requirements.txt`.
3. Exécuter `python build.py`, puis `python -m backend.preflight --require-runtime`.
4. Exécuter `python tests/test_sage_intake_rc11.py`, `python tests/test_normalized_bridge.py`, puis la recette générale `python run_recipe.py`. Installer Playwright/Chromium pour `python tests/smoke_sage_intake_rc11.py`.
5. Démarrer `python -m backend.server`, sur 127.0.0.1:8080 par défaut. Utiliser le portail collaboratif et un compte nominatif habilité. Ne pas exposer directement le serveur sur Internet. Le HTML autonome conserve les fonctions individuelles ; le nouvel import contrôlé exige le serveur.
6. Aucune nouvelle table ni migration DDL n'est nécessaire pour RC11. Le reçu utilise les enregistrements existants `imports.batch`, et la balance les formulaires existants. Après création d'un reçu RC11, ne pas réutiliser une version antérieure en écriture : elle ne connaît pas la protection du reçu.

## Procédure Sage

Dans le dossier société, créer l'exercice, puis une période ouverte allant du premier jour de l'exercice jusqu'à la date d'arrêté voulue. La devise est celle du dossier et doit être confirmée. Le lien **Import Sage contrôlé** ouvre la nouvelle interface. Choisir un fichier TXT/TSV à neuf colonnes, sans en-tête : compte, date JJMMAA, journal, pièce, libellé, lettrage, débit, crédit, solde cumulé. Encodage CP850, UTF-8 ou Windows-1252 à sélectionner explicitement. Dates 2000–2099. Journal de reports à nouveau configurable (RAN proposé). Limites 8 Mio, 20 000 lignes physiques, 2 000 comptes, 4 décimales ; la division arbitraire du grand livre n'est pas une solution à une limite dépassée, car elle invaliderait les soldes cumulés et les reports à nouveau.

Le serveur vérifie le format, l'ordre des dates par compte, la couverture du premier jour, les dates des RAN, les montants et les soldes cumulés, les doublons potentiels et les équilibres globaux. Une case de montant vide est traitée comme zéro si l'autre côté est renseigné, selon la convention de cet export ; deux montants absents sont refusés. Un solde cumulé vide est accepté seulement quand le solde recalculé est nul. Les pièces absentes et les regroupements date/journal/pièce non équilibrés sont signalés ; ils ne sont pas utilisés pour inventer des écritures.

Confirmer la couverture et la convention RAN après contrôle avec la source. Les comptes existants sont rapprochés sur le code exact ; les comptes non reconnus peuvent être créés uniquement après autorisation explicite, sous forme de comptes provisoires non classés. Aucune nature CGNC n'est déduite. Le serveur relit le fichier et contrôle la révision du dossier avant d'enregistrer en transaction une nouvelle balance brouillon, ses lignes, les éventuels comptes et un reçu. Le fichier source n'est pas ajouté au grand livre historique ni conservé par cette API : archiver séparément le fichier original et vérifier son empreinte. Un même fichier exact est refusé pour un même exercice. Une nouvelle version financière n'écrase jamais les anciennes balances ; l'exhaustivité de la source reste à vérifier.

Le reçu stocke l'empreinte SHA-256, le périmètre, les contrôles, les conventions confirmées, les montants d'origine et les numéros physiques des lignes sources par compte. Son contenu est protégé par les routes applicatives. Les brouillons restent modifiables selon les droits : la lecture du reçu signale alors les écarts entre le manifeste d'origine et l'état courant. Ce contrôle n'est pas une signature externe ni un mécanisme de protection contre un administrateur ayant accès direct à la base. Les accès filtrés ne permettent pas d'utiliser l'import. La revue comptable et l'approbation restent distinctes.

## Passerelle PostgreSQL

Extension de la passerelle de préparation normalisée de cinq à huit tables : `core.company`, `core.fiscal_year`, `core.period`, `accounting.statement_snapshot`, `accounting.statement_line`, `accounting.account`, `accounting.balance_snapshot`, `accounting.balance_line`. Elle contrôle les références et la précision décimale et exclut les colonnes générées de solde de clôture. Le plan est vérifié sur SQLite et sur données fictives. L'application reste limitée à une base PostgreSQL jetable de recette, sous garde explicite ; le véritable transfert PostgreSQL n'a pas été exécuté dans cet environnement. Les autres tables et reçus ne sont pas transférés par cette passerelle. Pas de synchronisation en production.

## Validation et limites

Voir `TEST_RESULTS_RC11.md`. Les quatre exports réels ont servi exclusivement à un contrôle de format et d'équilibre en mémoire ; aucune écriture des données réelles dans la base de travail n'a été réalisée. Le ZIP ne contient ni les exports ni les résultats financiers détaillés MPI. Les tests API et navigateur sont synthétiques. Le plan comptable détaillé et le mapping CGNC, les rapprochements avec états officiels, PostgreSQL, l'audit indépendant, la sécurité sur infrastructure cible et la recette métier restent à valider. Ne pas déclarer la V1.0 définitive ni déployer collectivement sur cette base seule.
