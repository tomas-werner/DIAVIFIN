# DIAVIFIN V1.0 RC1 — Risk, Compliance & Group Review

Version incrémentale de recette, à partir de V0.9. 18 modules métiers, 20 familles de données, 115 formulaires et 1 645 champs (2 nouveaux formulaires, 22 champs). Les moteurs FI, banque, planification et reporting des versions antérieures sont conservés. Aucun fichier financier réel, aucune base de données MPI, aucun compte de production livré.

## Démarrer et reprendre les dossiers

1. Décompresser dans un nouveau répertoire. Avant toute reprise, sauvegarder les données V0.9; pour le partage, voir `docs/PRODUCTION_GATE.md`. Ne pas remplacer ni partager directement le fichier de base actif.
2. Ouvrir `DIAVIFIN.html` dans Chrome ou Edge pour le mode individuel. Le stockage du navigateur dépend du contexte d'ouverture; utiliser l'export/import JSON si nécessaire, en protégeant la copie. Le démarrage est vide.
3. Pour le pilote collaboratif local : `INIT_ADMIN_WINDOWS.bat` uniquement pour une nouvelle base, puis `START_WINDOWS.bat`. Accéder à `http://127.0.0.1:8080/collaboration` sur la machine locale. Les écritures en partage sont enregistrées explicitement au serveur. Pour une base ancienne, faire d'abord une restauration isolée et vérifier le registre. Ne pas exposer le serveur au réseau.
4. Choisir société, exercice et créer/sélectionner une période comptable. Ouvrir **Risques, conformité & groupes** depuis le menu latéral ou les modules métiers correspondants.

## Les nouveaux écrans

| Écran | Fonction | Source |
|---|---|---|
| Cartographie | Matrices 5×5 brut et résiduel, exposition, appétence, détail par cellule, CSV | `risk.register` |
| Scoring | Modèles et critères pondérés, contrôle 100 %, export | `risk.scorecard`, `risk.score_criterion` |
| Contrôles & actions | Plans de mitigation, échéances, avancement, tests et liens incidents | `risk.*` existants |
| Échéances | Dates saisies de dépôt, paiement, conformité, suivi partiel, export | `tax.return_header`, `tax.tax_payment`, `legal.compliance_obligation` |
| Préconsolidation | Liasses équilibrées, périmètre, éliminations symétriques, solde intragroupe, export | `local.group_package`, `local.group_elimination` |
| Recette V1.0 | Conditions de mise en production et blocages | `docs/PRODUCTION_GATE.md` |

## Méthodes et limites métier

- Risque : probabilité et avancement saisis en fractions de 0 à 1. Probabilité répartie en 5 bandes de 20 points, niveau 1 incluant la probabilité zéro; impact entier 1 à 5. Score = niveau de probabilité × impact. Classes indicatives 1–4, 5–9, 10–15, 16–25. Exposition monétaire = probabilité × impact estimé dans la devise de la société. Comparaison de l'exposition résiduelle au seuil saisi. Zéro est distinct de N/D. Aucun risque résiduel déduit automatiquement d'un contrôle; aucune somme des expositions (risque de chevauchement). Pas de scoring de défaut réglementaire ou de provision automatique.
- Scoring : score saisi de 0 à 100; total pondéré seulement si tous les scores sont renseignés et la somme des poids vaut 1 à la tolérance d'affichage 1e-8. Le serveur refuse une augmentation de la somme au-delà de 1 et les nouveaux doublons. Les notes historiques ne sont pas converties automatiquement. Scores et seuils à valider par le responsable.
- Échéances : date d'analyse sélectionnable, échéance dans les 30 jours, dépôt/obligation en retard, état payé/partiel/excédent. Le paiement est un enregistrement distinct; si une échéance de paiement est saisie sur la déclaration sans paiement lié, elle apparaît comme à documenter. Le registre n'est pas un historique complet de tous les paiements antérieurs; ne pas interpréter un paiement absent comme zéro ou un dépôt comme preuve de paiement. Aucun calendrier légal ni taux fiscal préchargé. Le droit marocain, les régimes et les montants doivent être validés sur les justificatifs.
- Préconsolidation : chaque liasse contient 9 montants explicites (zéro autorisé), source/version, entité, période et code de périmètre. Total actif = passifs hors capitaux propres + capitaux propres, résultat inclus. Capitaux propres peuvent être négatifs; autres montants non négatifs. Les sources doivent être autorisées par l'organisation. Somme à 100 % en devise du dossier. Éliminations limitées à des montants intragroupe concordants, en deux sens : créances/dettes ou produits/charges. Un identifiant de référence unique et deux entités différentes sont exigés; cumul des éliminations plafonné par le montant déclaré de chaque entité. Résultat produits moins charges; bilan équilibré après éliminations. Restes intragroupe explicitement affichés. Aucun change, méthode de mise en équivalence, goodwill, minoritaires, élimination des titres et des marges sur stocks ni fiscalité différée. Limites provisoires : 200 liasses et 1 000 éliminations par périmètre/période, codes en majuscules, montants à 4 décimales dans la limite du moteur pilote. Pas d'accès transversal aux autres dossiers. Cette synthèse de gestion n'est pas un bilan consolidé statutaire.

## Recalcul et sécurité pilote

Le moteur JavaScript fonctionne en mode autonome. Le nouveau validateur Python `backend/review_controls.py` applique des contrôles ciblés à chaque transaction du dossier. Les scopes de groupe sont validés ensemble, y compris lors d'un changement ou d'une suppression qui invaliderait une élimination. Les risques et paiements nouveaux/modifiés sont contrôlés; les anciennes données restent lisibles, sans correction silencieuse. La validation historique de toutes les relations du socle reste à faire.

La route `GET /api/collab/workspaces/{wid}/review-summary?year_id=...&period_id=...&group_code=...` recalcule les risques et la préconsolidation sur la révision enregistrée; elle vérifie l'affectation et le contexte du dossier. L'interface partagée présente le résultat serveur séparément des brouillons locaux. Les calculs de groupage serveur utilisent des entiers à l'échelle 10 000. Le statut approuvé des lignes ne certifie pas les sources ni la conformité du rapport.

Le registre pilote reste en SQLAlchemy sur SQLite (testé). La proposition `database/migrations/010_group_review.sql` étend le modèle PostgreSQL normalisé; elle n'a pas été exécutée et ne branche pas le pilote sur le modèle métier. Les contrôles interlignes doivent encore être implantés dans le service transactionnel du modèle normalisé.

## Restauration

`python -m backend.restore_copy --source sauvegarde.sqlite3 --destination nouvelle_recette.sqlite3` crée une copie vérifiée, refuse l'écrasement d'un fichier existant, contrôle l'index et l'historique et révoque les sessions restaurées dans la copie. Voir les instructions de recette dans `docs/PRODUCTION_GATE.md`. Les tests ont utilisé une base fictive, pas une sauvegarde réelle de l'entreprise.

## Recette

- `tests/test_review_transactions.py` : succès sur FastAPI TestClient + SQLite (permissions, bilan déséquilibré, devise, duplication, surallocation, suppression liée, limites des scores, dates et paiements, recalcul serveur et isolation du dossier).
- `tests/smoke_review.py` : succès sur Chromium (saisie des risques, matrices, données absentes, scoring incomplet puis complet, calendrier, deux liasses, deux éliminations, export CSV, concordance des calculs navigateur/serveur). Première relance expirée, recette suivante terminée normalement.
- `tests/test_restore_copy.py` : succès (copie vérifiée, révocation des sessions, original intact, refus d'écrasement et rejet d'un registre logiquement incohérent).
- `run_recipe.py --timeout 30` : 13/13 scripts de recette rapide terminés avec succès (moteurs FI, banque et planification; collaboration, registre, saisie, banque, planification, reporting, revue et restauration; OCR et API/exports Office). `smoke_browser.py` et `smoke_reporting.py` terminés avec succès sur la RC1, ainsi que la dernière relance de `smoke_review.py`. La suite navigateur complète et les essais réseau et de charge ne sont pas reconfirmés. `run_recipe.py` organise les tests indépendants et signale chaque échec/délai. `.github/workflows/recipe.yml` fournit une proposition de recette continue locale et PostgreSQL jetable, non exécutée sur GitHub.

## Critères de production

Voir `docs/PRODUCTION_GATE.md`. La RC1 reste une version locale de recette : PostgreSQL réel, modèle financier normalisé, sécurité réseau et droits fins, archivage documentaire protégé, calculs financiers réglementaires, référentiels CGNC/fiscalité, validation sur les états officiels MPI, performance, portage React/TypeScript, intégration Avialux et Power BI direct restent non finalisés. La livraison ne constitue pas un feu vert de déploiement collectif.
