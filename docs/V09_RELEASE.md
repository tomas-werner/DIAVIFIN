# DIAVIFIN V0.9 — Reporting & BI Center

Version incrémentale du pilote V0.8. Les 18 modules métiers, 20 familles et moteurs précédents sont conservés. Catalogue : 113 formulaires, 1 623 champs, dont un nouveau registre de modèles de tableaux de bord et quatre champs. Aucun fichier réel, donnée MPI, compte ou base de production livré. Les captures d'écran montrent des données fictives.

## 1. Démarrer et reprendre les données

- Sauvegarder les données V0.8 (export JSON autonome, sauvegarde serveur pour le dossier partagé) et tester la restauration sur une copie. Ne pas faire tourner deux versions sur la même base. Le chemin du fichier HTML peut influer sur le stockage du navigateur.
- Ouvrir DIAVIFIN.html dans Chrome/Edge pour le mode autonome. En mode collaboratif de recette, suivre les scripts INIT_ADMIN_WINDOWS.bat (nouvelle base seulement) et START_WINDOWS.bat ; accéder à http://127.0.0.1:8080/collaboration. Enregistrer au serveur les changements du dossier. Ne pas exposer le serveur sur le réseau.
- Sélectionner la société, l'exercice et le nouvel espace « Reporting & BI ». Choisir explicitement les versions financières de chaque période dans l'interface. Les rubriques et formules FI existantes alimentent les analyses ; utiliser Financial Intelligence pour compléter leurs associations. Vérifier la devise et le périmètre.
- Le registre pilote réutilise ses tables transactionnelles et son contrôle d'accès existants. Aucun changement de schéma nécessaire sur la base pilote. La migration PostgreSQL cible `database/migrations/009_reporting_dashboard.sql` est une proposition non exécutée qui étend le socle métier normalisé, sans le connecter au pilote.

## 2. Les sept espaces

| Espace | Fonction |
|---|---|
| Dashboard | KPI, valeurs par version, écarts comparables, tableaux, graphiques et détail source |
| KPI & modèles | Choix et ordre de 1 à 12 KPI, création de 8 KPI personnalisés maximum, révisions de modèles |
| Rapport Builder | Titre, commentaires, sources, export et capture figée |
| Rapports figés | Versions historiques, consultation, workflow et exports |
| Export BI | Faits KPI, rubriques sources, matrice et formats de restitution |
| Portefeuille | Vue des volumes d'activité et dossiers visibles localement, sans consolider les comptes |
| Secteurs | Accès aux formulaires sectoriels et outils de personnalisation existants |

## 3. Calculs et traçabilité

Le moteur RP 0.9.1 utilise FI 0.6.1 (50 rubriques sources, 54 formules). Le KPI personnalisé est une expression arithmétique bornée à 250 caractères sur les codes de la bibliothèque FI, sans évaluation de code arbitraire. Les valeurs monétaires utilisées par la formule sont exprimées dans la devise, et non en unités internes de 1/10 000. L'utilisateur doit vérifier la dimension/unité de son expression. Pas de dépendances entre KPI personnalisés. Les calculs impossibles restent N/D (valeur JSON null et CSV vide), les zéros explicites restent zéro. La comparaison est inhibée pour des périodes calendaires non comparables ; elle ne prouve pas l'identité du périmètre économique. Les barres représentent la magnitude absolue, le signe négatif est identifié par couleur et montant. Maximum huit versions sélectionnées (une par exercice récent).

Les modèles sont propres à une société. En partage, seul le contrôleur enregistre un modèle versionné. La capture historique est créée en brouillon dans reporting.report_snapshot, ancrée dans l'exercice courant et identifiée par une révision. Elle contient les valeurs, méthodes, sources, associations et manifeste des rubriques de toutes les versions retenues. Le contrôle serveur compare l'ensemble des rubriques, leurs valeurs et versions à l'état courant lors de l'enregistrement, y compris les rubriques non utilisées par un KPI. Une source ajoutée, modifiée ou retirée impose un nouveau calcul. Le contenu d'une capture ou d'un modèle enregistré ne peut pas être réécrit ni supprimé via l'API pilote ; créer une nouvelle révision. Le workflow reprend les règles de séparation des rôles du pilote. Le serveur ne recalcule pas les formules du navigateur et n'est pas un moteur de certification des résultats : le contrôle métier reste indispensable. Les captures archivées gardent le statut des sources à la date du calcul.

## 4. Exports et Power BI

- CSV BI : grain société / version financière / KPI ; faits uniques dans chaque export. Les captures ont un identifiant de fait préfixé par l'identifiant de capture. CSV sources : relation 1:N par Fait_ID (facts) et fact_id (sources). Remplacer ensemble les deux fichiers d'un rapport courant ; ne pas cumuler les révisions. Ne pas sommer les ratios ni les valeurs de périodes et devises différentes.
- CSV matriciel, JSON documenté, HTML imprimable en PDF depuis le navigateur ; formats Excel, Word, PowerPoint via l'API locale existante.
- Voir `integrations/powerbi/README.md`, `KPI_Facts.pq` et `KPI_Sources.pq` pour le modèle Power Query M et l'exemple de mesure DAX. Les scripts ne sont pas testés dans Power BI Desktop : il s'agit d'un flux de fichiers, pas d'un connecteur direct ni d'une actualisation planifiée.

## 5. Recette de cette livraison

- `tests/smoke_reporting.py` : réussi sur Chromium, données fictives. Sélection des versions, KPI personnalisé, modèle, détail source, valeurs manquantes, période intermédiaire, capture immuable, workflow local, exports CSV/HTML, portefeuille et secteurs. Le payload issu du navigateur a été contrôlé par le validateur serveur.
- `tests/test_reporting_transactions.py` : réussi avec FastAPI TestClient et SQLite. Permissions, versions concurrentes, refus des modifications d'un rapport/modèle figé, manifeste périmé (incluant ajout de rubrique), conservation historique et workflow.
- Régression réussie : tests collaboration, registre, contrôle de saisie, transactions bancaires, transactions de prévision, OCR, API et exports Office, moteurs FI/banque/planification ; recettes navigateur banque, finance, planification et studio. Le script missions a imprimé son message OK sans erreur de page, mais la commande globale de régression a expiré avant de confirmer sa terminaison. La recette collaborative réseau/charge, la migration réelle PostgreSQL, les scripts M dans Power BI et les calculs sur les états officiels MPI ne sont pas validés.

## 6. Limites et critères V1.0

Le pilote V0.9 ne doit pas être exposé en production. Il faut encore connecter et tester PostgreSQL réel et le schéma financier normalisé, valider le mapping CGNC et les référentiels métier, intégrer les moteurs de consolidation, fiscalité et risque avancé, calculer et approuver les résultats côté serveur, préparer le stockage documentaire protégé, contrôler les droits aux exports, durcir la sécurité, les sauvegardes, la restauration et les performances. Le portefeuille est une vue des volumes du dossier local, pas une consolidation inter-dossiers. Les secteurs sont des raccourcis vers les formulaires existants, pas des règles réglementaires certifiées. La fusion avec Avialux et le déploiement réel restent à réaliser. V1.0 devra franchir les critères de recette métier et technique, sans déclarer ces travaux terminés sur la seule base des maquettes.
