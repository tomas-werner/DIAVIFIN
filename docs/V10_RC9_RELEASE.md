# DIAVIFIN V1.0 RC9 — Customization & UX

**Version de recette, hors production.** RC9 reprend le ZIP RC8 intégral et conserve les 18 modules métiers, le registre collaboratif, les moteurs financiers, les contrôles d'accès et le coffre. Aucun DDL supplémentaire : la configuration reste incluse dans les instantanés versionnés du dossier, les préférences personnelles sont distinctes. Sauvegarder la base et les clés avant mise à niveau ; tester sur une copie fictive.

## Installation et utilisation

Suivre le guide RC8 et les procédures de démarrage RC4/RC5 dans le README. Installer Python, Node.js 22 et les dépendances ; conserver les clés existantes et ne jamais écraser une base active. Démarrer le serveur via les scripts START_LINUX.sh ou START_WINDOWS.bat. Le HTML autonome permet la navigation, le catalogue, les formulaires et les imports texte ; l'accès aux dossiers partagés et les validations serveur nécessitent FastAPI.

### Centre de navigation

- Le nouveau menu Centre de navigation (raccourci Ctrl+K / Cmd+K hors boîte de dialogue) recherche les outils, formulaires et modules par libellé, code ou famille. Filtrer Outils, Modules, Formulaires, ou seulement favoris. Au-delà de 180 résultats affichés, affiner la recherche.
- Épingler jusqu'à douze destinations standard avec l'étoile. Les favoris apparaissent aussi sur l'accueil. Les objets personnalisés sont recherchables, mais ne peuvent pas être épinglés dans ce pilote.
- Les préférences partagées sont **locales au navigateur**, isolées par identifiant utilisateur et dossier : thème, densité, mode de saisie, mode de fenêtre, navigation, KPI d'accueil, favoris standard, colonnes standard. Pas de synchronisation interappareils ; pas de valeurs financières, de titres personnalisés ni de token de session dans ces préférences. Le serveur continue d'effacer prefs et views des instantanés partagés. Si le stockage navigateur est indisponible, les préférences restent en mémoire pour la session. Le mode autonome conserve son IndexedDB historique. Le partage d'un compte ou d'un profil navigateur n'est pas recommandé.
- Les onglets et le dialogue central/latéral existants restent utilisables. Les nouveaux écrans s'adaptent à une fenêtre étroite. Ce n'est pas un portage React/TypeScript, une conformité d'accessibilité certifiée ni un redesign de toutes les pages.

### Catalogue no-code

Dans Customization Studio, les compteurs et le registre distinguent modules personnalisés, formulaires, extensions de champs et formules manuelles. Créer un module avec des familles standard, créer un formulaire société/exercice, ajouter des champs facultatifs ou prévisualiser une définition. Exemple :

```text
x_reference | Référence | text | oui
x_amount | Montant | amount | non
x_date | Date | date | non
```

Les nouveaux codes de champs commencent par `x_` ; chaque ligne comporte exactement quatre colonnes, `oui` ou `non`. Types autorisés : text, textarea, amount, number, date, checkbox. Les extensions d'un formulaire existant sont toujours facultatives. Une nouvelle définition ne peut pas reprendre un code déjà utilisé dans les valeurs historiques. Les types, codes, contexte société/exercice et famille d'un formulaire existant ne peuvent pas être modifiés ; seuls son libellé et, pour un module personnalisé, son libellé et ses familles de navigation peuvent être reconfigurés. Pas de suppression de définition dans un dossier partagé : préserver les historiques, préparer une migration explicite pour toute modification structurelle.

Sur dossier partagé, seul un contrôleur doté de l'autorisation de configuration (si politique restreinte) peut enregistrer le catalogue. L'interface prépare les changements localement ; cliquer Enregistrer au serveur, comme pour les autres données. Un conflit de révision est rejeté. Le serveur vérifie les nouvelles définitions, refuse les collisions avec le catalogue standard, impose les types simples et contrôle les valeurs des nouveaux champs préfixés x_ à la création, modification et transition. Les anciennes définitions peuvent rester inchangées ; ne pas assimiler cette validation ciblée à une migration générale ou au contrôle exhaustif de tous les champs existants. Des valeurs héritées incompatibles nécessitent une correction administrateur. Limites : 80 modules, 100 formulaires, 50 champs de base par nouveau formulaire, 50 extensions par formulaire, 150 groupes d'extensions, 100 formules. Le registre des versions mentionne les changements de configuration. Une définition personnalisée n'accorde aucun droit d'accès supplémentaire ni ne crée de table SQL spécialisée.

Les formules manuelles sont bornées : 500 caractères, 200 tokens, 32 variables numériques finies ; le serveur vérifie la grammaire arithmétique et les identifiants, sans évaluer la bibliothèque manuelle. Tester les valeurs dans Formula Builder ; les KPI de reporting continuent de suivre leur moteur dédié. Les résultats calculés ne sont pas automatiquement des champs persistés ou des calculs comptables validés. Le circuit de validation partagé n'est pas modifiable depuis le constructeur.

### Correspondance d'import

Ouvrir le formulaire, puis Saisie en masse. Coller les en-têtes et les lignes ou choisir un fichier compatible. Dans Correspondances explicites, écrire une association par ligne :

```text
Pièce | x_reference
Montant source | x_amount
```

Le bouton Contrôler affiche la correspondance source/destination, les lignes valides/rejetées et les colonnes ignorées. Une correspondance explicite prévaut sur la reconnaissance automatique. Refus des en-têtes dupliqués, des correspondances invalides et des destinations en double. Les en-têtes ambigus nécessitent un choix explicite. Toute modification des données, du séparateur ou des correspondances invalide la prévisualisation. Les résultats d'une lecture asynchrone obsolète ne sont pas appliqués. Les lignes valides deviennent des brouillons ; le serveur conserve les contrôles métiers et de droits lors de l'enregistrement. Il ne s'agit pas d'un connecteur Sage direct ni d'un profil d'import partagé et réutilisable. Les correspondances de la session ne sont pas persistées. Vérifier les colonnes ignorées et les valeurs avant import.

## Compatibilité, sécurité, tests

Aucune nouvelle table. Les données et définitions RC8 existantes ne sont pas supprimées ni converties automatiquement. La réponse authentifiée GET du dossier complet ajoute `user_id` (identifiant du compte courant) pour isoler les préférences navigateur ; aucune autre donnée d'identité ajoutée. Les tests RC5 et RC6 ont été adaptés respectivement à la validation de métadonnées nouvelles et à la présence de cet identifiant personnel. L'API garde les mêmes règles de droits, d'historique et de lecture filtrée.

Les tests rapides et la recette navigateur synthétique sont détaillés dans `TEST_RESULTS_RC9.md`. Le pont de test utilise l'API FastAPI réelle via TestClient ; la navigation HTTP a été bloquée par le navigateur de cet environnement. Les tests de persistance de préférences simulent le stockage d'origine, et non la persistance réelle sur le poste cible. PostgreSQL, la sécurité réseau, les permissions exhaustives de lecture/écriture partielle, l'audit indépendant, les référentiels CGNC et fiscaux, les états officiels MPI et l'intégration normalisée complète restent non validés.

## Prochaine étape RC10 — Quality Assurance

Réaliser une recette transversale avec grille par module/transaction, essais PostgreSQL et infrastructure cible sur une base jetable, tests de charge réalistes, rapprochement avec les états financiers officiels et validation IT/métier. Tester la reprise des sauvegardes avec les clés, la configuration des droits et la formation. Ne pas passer en production avant réception signée.
