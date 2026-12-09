# DIAVIFIN V5.0 RC04.1 — Poste de travail comptable

## Accès
Après démarrage du serveur pilote et authentification, ouvrir un dossier collaboratif puis **V5 — Poste de travail comptable**. Le centre des formulaires RC04 fournit également un raccourci.

Le poste de travail est accessible uniquement aux membres disposant de la lecture complète du dossier. Les lecteurs filtrés restent sur leur registre de lecture autorisé. Le poste de travail ne crée aucune écriture et ne modifie aucun droit.

## Fonctions
- Sélection de l'exercice, comptage des écritures contrôlées par état et par période ; identification des périodes déclarées fermées et des écritures historiques exclues.
- Totaux débit/crédit et balance (ouverture, mouvements, clôture) calculés avec le service `accounting_ledger.report` existant. Les brouillons, soumissions et contrôles ne sont pas inclus dans les totaux approuvés.
- Douze destinations existantes : saisie et contreparties, journal et workflow, grand livre, balance, analytique, référentiels, propositions, contrôles, revue de clôture, opérations de clôture, clôture annuelle et états financiers. Les cinq liens vers la fenêtre du journal transmettent l'exercice ; le retour au poste de travail le conserve. Les autres fenêtres conservent leur propre sélection et leurs propres permissions.
- Route GET `/api/collab/workspaces/{wid}/accounting-center?year_id=...`. Une lecture cohérente du registre pilote ; pas de CRUD générique ni de nouvelle table. Réponse `Cache-Control: no-store`.

## Recette
`python tests/test_accounting_center_rc041.py`

`python tests/smoke_accounting_center_rc041.py` (Chromium et Playwright nécessaires).

Consulter `docs/v5_rc04_1/RECETTE_LOCALE.json` pour la liste des tests exécutés. Le kit SQL RC03.4 reste inchangé.

## Limites et garde-fous
Périmètre du journal contrôlé historique pilote en MAD. Les totaux et écarts arithmétiques ne prouvent pas l'exhaustivité, le rapprochement des écritures historiques, ni la certification des comptes. L'absence d'écriture approuvée n'est pas un équilibre probant. La nouvelle interface est en lecture seule ; les mutations demeurent dans les services historiques. Les moteurs transactionnels normalisés RC02/RC03 n'ont pas été raccordés au serveur de production. Tests synthétiques SQLite et Chromium avec transport TestClient local (pas de serveur HTTP/TLS déployé). Le réseau direct Chromium est indisponible dans l'environnement de recette. Aucun accès Neon, aucune migration ni certification de production. Les autres fenêtres sont des liens, pas une nouvelle recette exhaustive de chaque workflow.
