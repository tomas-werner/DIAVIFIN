# DIAVIFIN V4.0 — conditions de mise en production

**Décision actuelle : NO-GO.** Ce document est une feuille de route et ne vaut pas autorisation. Périmètre fonctionnel gelé ; aucune nouvelle version fonctionnelle majeure nécessaire pour lever ces écarts. Ne pas renommer le ZIP en FINAL avant fermeture des conditions.

## 1. Développement et migration (bloquant)

- Les 115 formulaires ont un parcours technique : 106 candidats au moteur de projection unifié, 8 recettes conditionnelles distinctes, 1 sélection officielle testée avec approbations exclusivement synthétiques. 114/115 est une couverture de parcours conditionnels, **pas** un taux de données migrées ou de préparation globale.
- Phase 1 : 6 tables de recette sur une projection par société scellée. Phase 2 : 4 tables de recette sur des rattachements multisociété synthétiques communs. Phase 3 : les dix tables coexistent dans un même SAVEPOINT de recette, avec réutilisation de la correspondance scellée de la société principale et rattachements secondaires synthétiques. Les insertions sont annulées. Phase 4 : inventaire de la sélection officielle sur la révision scellée et refus d'une cible déjà occupée ; deux sélections exclusivement synthétiques sont testées avec les dix tables dans le même savepoint. La sélection historique réelle et le moteur opérationnel définitif restent à réaliser.
- Le service SQL Cloud4 de recette dispose maintenant de la correction versionnee d'une ecriture soumise, avant decision. Les contraintes sur l'auteur, les lignes et les liens sont codees et les controles d'entree locaux passent. Recette PostgreSQL physique `cloud-journal` obligatoire, puis adaptation du service a une architecture de production avec authentification, habilitations fines, API, audit et cloisonnement. Aucune route HTTP normalisee ni bascule active par ce changement.
- Construire une reprise des données de chaque dossier vers les vrais identifiants SQL, avec correspondances explicites entre sociétés et utilisateurs, ordre des dépendances, idempotence, verrouillage, gestion des révisions et relecture de toutes les lignes. Inclure les référentiels globaux et rapports dans cette orchestration ; conserver le moteur de préservation pour toutes les exclusions et conserver les originaux. Définir la gestion des conflits et la validation explicite de leur résolution. Exiger un rapprochement exhaustif : comptages, sommes, soldes, empreintes, statuts et journal d'écarts.
- Reprendre le journal comptable, les numéros, contrepassations, validations et arrêtés sur des preuves autorisées. Les approbations synthétiques ne doivent jamais être transférées. La sélection officielle et le rapprochement doivent être vérifiés sur les véritables écritures et arrêtés, pas sur des brouillons de recette. Implémenter et vérifier les écritures et lectures du moteur applicatif normalisé (API, contrôles transactionnels, audit, droits, concurrence, annulations). Le pilote reste maître tant que ces preuves ne sont pas produites.
- Reprendre les documents physiques chiffrés, empreintes, politiques d'accès, retraits et historique de consultation. Reprendre ou provisionner explicitement les identités, membres, rôles, droits et règles de séparation des tâches sans recopier de secrets. Vérifier les droits intersociétés et le comportement des comptes désactivés. Ne pas confondre correspondance d'identité actuelle et preuve d'habilitation historique.
- Préparer la répétition de migration en préproduction sur une copie autorisée et chiffrée. Vérifier les 150 tables cibles, relations et contraintes réelles, réconcilier les données, tester la charge et la restauration. Plan de gel des écritures, sauvegarde vérifiée, bascule vers une seule source de vérité, validation post-bascule et procédure de retour arrière. Définir et tester le traitement des écritures effectuées après bascule avant d'autoriser un retour au pilote. Aucun double moteur maître.

## 2. Recette technique (bloquant)

Sur le même commit et le même manifeste de livraison, exécuter la chaîne GitHub Actions `DIAVIFIN V4 final technical reception (no deployment)` (156 scripts locaux, 88 parcours navigateur dont le réseau, 53 profils PostgreSQL). Contrôler toutes les étapes, les omissions autorisées et la fusion des rapports ; conserver les preuves. Le rapport structurel n'autorise pas la production. Les tests SQLite ne certifient pas PostgreSQL. Exécuter le profil `v4-migration`, notamment les transactions communes et les sélections synthétiques intégrées à la recette fédérée, en plus du contrôle SQL autonome. Vérifier les FK, triggers, RLS, contraintes différées, concurrence, rôles de service et performances ; corriger tout échec sur un nouveau manifeste et répéter les recettes pertinentes, puis la recette complète.

## 3. Intégrations, sécurité, hébergement (responsable IT)

| Porte | Preuve attendue avant GO |
|---|---|
| Neon | Branche de recette dédiée, PostgreSQL et TLS vérifiés, permissions minimales, connexion et pool, restauration testée ; séparation recette/production. |
| Cloudinary | Chiffrement avant envoi, intégrité au téléchargement et restauration hors site, contrôle des accès, rétention, rotation des clés et test de récupération. |
| Sage | Édition, version et interfaces confirmées ; synchronisation réelle entrante/sortante contrôlée, doublons, idempotence, erreurs, rapprochement et validation comptable. |
| Power BI | Actualisation Desktop et Service, jeu de données, filtres, accès intersociétés, concordance des totaux et confidentialité. |
| Sécurité | Audit indépendant, droits et séparation des tâches, MFA, secrets, sauvegardes, journaux, tests de cloisonnement et revues des dépendances. |
| Infrastructure | Serveur retenu, domaine, HTTPS, configuration de production sans secrets dans le dépôt, supervision, alertes, capacité, sauvegardes, RPO/RTO fixés et vérifiés. |

## 4. Recette métier (responsables finance, comptabilité, direction)

- Sur des dossiers autorisés de différents secteurs, contrôler le CGNC et les plans adaptés, les balances et états financiers, écritures et contreparties, déclarations et règles fiscales applicables, rapprochements bancaires, imports, avances immobilières, analyses, budgets et simulations. Tester OCR assisté avec validation humaine, volumes réels et règlements multi-factures selon le périmètre requis. Validation métier formalisée, avec liste des écarts et critères d'acceptation.
- Fixer les seuils de performance, la durée d'indisponibilité acceptable et les objectifs de récupération avec IT. Former les collaborateurs, réaliser la recette utilisateurs et documenter exploitation, support et maintenance corrective.

## 5. Mise en service (direction + IT)

Autorisation écrite sur le commit/manifeste exact ; sauvegarde et restauration prouvées ; plan de reprise et fenêtre de bascule approuvés ; gel et contrôle des révisions ; exécution par l'équipe autorisée ; rapprochement post-bascule et vérification des accès, sauvegardes, intégrations et alertes. Déclencher le retour arrière si un critère critique échoue. Ne livrer `DIAVIFIN_V4.0_FINAL.zip` qu'après fermeture documentée des portes. Après FINAL : correctifs, sécurité et conformité réglementaire uniquement selon la politique du projet.

## Commandes de vérification du paquet (sans déploiement)

```sh
python -m tools.verify_release
python run_recipe.py --only test_federated_transaction_rehearsal_v4rc22.py
python -m tools.final_reception plan --commit COMMIT_GITHUB_40_CARACTERES --report /chemin/hors/projet/plan.json
```

Le ZIP ne contient pas de `.env` opérationnel, d'identifiants réels ni de données privées MPI. Utiliser les modèles existants et un coffre de secrets. Exécuter la réception avec des données synthétiques isolées ; utiliser des copies autorisées pour la recette métier, jamais le registre de production. Ce plan est à compléter par les responsables de validation et leurs preuves.
