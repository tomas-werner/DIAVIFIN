# Intégration d'Avialux et chemin de migration

## Source

Dépôt public communiqué : https://github.com/tomas-werner/avialux. Le README décrit Atlas Finance v0.4 avec React, FastAPI, PostgreSQL, Alembic, 13 modules, fenêtres configurables, révisions et validations. Il précise aussi les limites des moteurs métier, de l'authentification, des connecteurs et des exports.

Le clonage depuis l'environnement de création a échoué (résolution DNS de github.com). Le dépôt visible ne présente pas de fichier LICENSE à la racine. La licence et les droits de réutilisation ne sont donc pas confirmés. Aucun fichier source Avialux n'a été incorporé, aucune migration de fusion n'a été exécutée, et le dépôt GitHub n'a pas été modifié. Le catalogue SQL DIAVIFIN précédemment généré a été effectivement réutilisé.

## Ordre d'intégration recommandé

1. Obtenir un ZIP autorisé du dépôt ou connecter GitHub avec les droits nécessaires. Fixer le commit de référence et vérifier la licence et les attributions de tous les composants. Ne pas réutiliser de code sans permission.
2. Lancer la version existante sans modification et ses tests ; inventorier composants UI, API, modèle SQL, migrations, versionnage, workflow et contraintes. Sauvegarder la base avant toute opération.
3. Cartographier les schémas de la base Avialux et du socle DIAVIFIN. Pour chaque objet : conserver, adapter, migrer ou créer. Choisir une seule source de vérité pour société, exercice, utilisateur et permissions. Ne pas appliquer le script de création DIAVIFIN dans une base Avialux existante.
4. Créer des migrations Alembic versionnées à partir du commit retenu, avec clés et références explicites. Tester les migrations sur une copie vide et une copie représentative anonymisée. Traiter les types monétaires décimaux, les contraintes d'organisation et le RLS/permissions.
5. Adapter l'interface React : importer le catalogue de formulaires en contrat de configuration, réutiliser légalement la navigation et les composants compatibles, conserver les fonctionnalités existantes. Reprendre les moteurs purs de saisie/import/calcul de ce prototype après tests et portage TypeScript.
6. Implémenter les API de persistance des 20 familles ; remplacer IndexedDB pour les données financières par la persistance serveur transactionnelle, avec révisions attendues, permissions par société, validations hiérarchiques et audit inviolable.
7. Raccorder le connecteur Sage (staging, détection d'encodage, contrôle, sélection de profil, idempotence, validation et publication), puis le service OCR avec limites, analyse structurée, contrôle humain, stockage documentaire et permissions. Les instantanés locaux sont des brouillons, pas des écritures officielles.
8. Compléter le mapping CGNC lorsque le plan comptable sera fourni ; vérifier comptes à 10 chiffres et subdivisions, reports à nouveau, signes, inventaire, clôture, CPC/Bilan/ESG et rapprochements. Versionner les formules, les sources et les seuils.
9. Achever les moteurs BFR, consolidation, risques, fiscalité, business plan, trésorerie, valorisation, FP&A, reporting et secteurs, avec jeux d'essai et critères d'acceptation par module.
10. Recette fonctionnelle et sécurité, puis publication dans un dépôt dédié et environnement web sécurisé. Aucun document réel dans Git. Configurer secrets, sauvegardes, isolation organisationnelle, chiffrement, authentification et journalisation avant ouverture aux utilisateurs.

## Contrat fonctionnel de migration

Chaque module conserve ses pages de saisie et de consultation, les modes essentiel/détaillé, les tableaux, la traçabilité et les possibilités de personnalisation. Les 107 définitions SQL existantes constituent le socle des écrans. Les 2 formulaires locaux supplémentaires (groupes et référentiel des secteurs) sont des propositions à rapprocher des tables `core.company_group` et `reference.sector` lors de la migration, pas de nouveaux objets SQL imposés. Les configurations personnalisées doivent être versionnées et validées par un administrateur ; les formules restent déterministes et ne doivent pas exécuter de code arbitraire.

Le mode local actuel ne constitue pas une architecture serveur multi-utilisateurs. L'objectif final reste React/TypeScript, FastAPI, PostgreSQL et déploiement local ou web sécurisé. L'interface autonome HTML/JS est une décision de livraison intermédiaire motivée par les contraintes d'accès au dépôt et par le besoin d'essayer immédiatement sur navigateur.
