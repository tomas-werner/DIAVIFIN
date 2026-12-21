# DIAVIFIN V5.1 • Reprise et contrôles applicatifs

État du 21 décembre 2026 sur la branche `main`. Le [guide utilisateur](../RECETTE_REGISTRE_V51.md) décrit les écrans. Cette note concerne des essais fictifs sur une copie isolée. Le serveur local, le registre de recette à 20 tables et le modèle normalisé PostgreSQL restent des périmètres distincts.

## Suivi des douze points

| Point | Fonction vérifiable dans cette version | Travail encore nécessaire |
|---|---|---|
| 1. PostgreSQL | Copie vers une base vide, relecture transactionnelle et contrôle du contenu avant validation | Basculer tous les parcours sur le modèle normalisé unique et valider la réversibilité |
| 2. Formulaires | Inventaire des 115 formulaires standard et contrôles des lignes actives sur 1 645 définitions de champs | Prouver les écritures normalisées et résoudre les huit contrats historiques protégés |
| 3. Reprise | Relecture des versions, des auteurs, du coffre et des habilitations sur la cible | Rapprocher chaque dossier autorisé et valider les correspondances d’identités et de documents |
| 4. Sage i7 | Contrôle en lecture seule des pièces du journal indépendant et des retours de lots | Qualifier l’interface native bidirectionnelle en environnement Sage de test, avec reprise après échec et prévention des doublons |
| 5. Comptabilité et analytique | Soldes, doublons, débit et crédit, références de comptes, projets et centres de coûts | Rapprocher les soldes et axes de MPI avec les états sources autorisés |
| 6. Analyse, stratégie, risques, fiscalité et valorisation | Références et bornes des champs numériques, pondérations, scénarios de test par domaine | Compléter les cas métier et les références de comparaison de chaque domaine |
| 7. Budgets consolidés | Migration additive, historique audité, réouverture, comparaison et export par version en recette | Vérifier le passage vers la cible retenue et effectuer la recette budgétaire B01 à B18 |
| 8. Calculs | Équations comptables, contrôles de cohérence de TVA et essais des états financiers | Comparer les résultats à des cas CGNC et fiscaux validés pour chaque période et régime |
| 9. Profil applicatif | Vérification des rôles, des politiques, des comptes avec MFA et des intervenants distincts pour le budget | Qualifier le profil d’exploitation et sa restauration sur la configuration cible |
| 10. Interfaces | Équipe et panneau de reprise en français, anglais et arabe, avec sens de lecture adapté | Relire l’ensemble des écrans et des exports dans les trois langues |
| 11. Charge | Huit sessions concurrentes sur 501 enregistrements, conflits, relecture et révisions périmées | Mesurer le volume et la concurrence cibles sur le réseau réel |
| 12. Documentation | Manuel et procédure de reprise, règles de calcul, modes de refus et tests | Actualiser les captures et les documents complets après stabilisation du périmètre |

Les huit codes protégés sont `local.group`, `local.sector`, `local.collaborator`, `workflow.mission`, `workflow.work_log`, `reporting.dashboard_template`, `local.group_package` et `local.group_elimination`. Leur présence en lecture n’accorde aucune nouvelle autorisation.

## Contrôler un dossier

La route authentifiée `POST /api/collab/workspaces/{wid}/form-center/review` attend la révision affichée dans `expected_revision`. Le serveur contrôle la session, l’accès complet, l’index et le dernier état sous le verrou du dossier. Les calculs utilisent ensuite cette copie. La pagination et les exports exigent aussi `expected_digest`, repris de `source_digest`. Le serveur refuse un accès filtré, une révision dépassée ou un index incohérent. Aucun contenu de cellule n’est recopié dans les constats.

Le contrôle utilise les liens explicites entre identifiants du pilote. Une balance est regroupée par instantané et une écriture par identifiant de pièce interne. Les sommes sont calculées en décimal. Les champs absents empêchent de conclure sur le total du groupe. Pour la TVA, chaque produit déclaré est comparé au résultat saisi avec une tolérance de 0,005 DH. Le taux et le coefficient de déduction sont fournis par le dossier. Ce calcul ne détermine ni le taux applicable ni le droit à déduction.

## Préparer une copie à 20 tables

Utiliser une copie fictive arrêtée, sauvegardée, avec les clés séparées de ses documents et de son MFA si nécessaire. Le profil ne lit aucun fichier .env. Garder les secrets hors du dépôt et du terminal partagé.

1. Dans un processus isolé, définir `DIAVIFIN_RECIPE_NO_DOTENV=1`, `DIAVIFIN_SYNTHETIC_PILOT=1`, `DIAVIFIN_GROUP_BUDGET_REOPEN_RECIPE=1` et `DIAVIFIN_CLOUD_MIRROR=0`. Garder le déploiement local, les lecteurs de projection désactivés et les variables de cible de migration absentes.
2. Utiliser `DIAVIFIN_DB_MODE=postgresql` et injecter `DIAVIFIN_DATABASE_URL` vers une base jetable locale nommée `diavifin_test_rc301_group_budget_api`, sur 127.0.0.1 ou ::1 avec le pilote psycopg. Définir `DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST=1`. PostgreSQL 16 et 18 sont les versions prévues pour cette recette. Pour un essai SQLite isolé, employer le mode `sqlite` et un fichier existant `group-budget.sqlite3` dans un répertoire temporaire privé.
3. Sur une copie à **19 tables** exclusivement, exécuter `python -m backend.group_budget_recipe --add-history`. Cette action explicite ajoute la table d’historique après contrôles. Toute seconde tentative est refusée. Ne jamais lancer cette étape sur la base de travail.
4. Pour une copie à **20 tables**, exécuter `python -m backend.group_budget_recipe --check` puis `python -m backend.group_budget_recipe --serve`. Ces deux commandes ne font aucune migration. Le serveur utilise la même application FastAPI, un seul moteur et une écoute sur 127.0.0.1. Ouvrir le chemin `/collaboration` sur le port local configuré, par défaut 8080.
5. Pour transférer une source SQLite déjà à 20 tables, lancer séparément `python -m backend.pilot_transfer --source COPIE --group-history` pour le plan. L’option supplémentaire `--apply-synthetic` copie dans une nouvelle base PostgreSQL locale vide indiquée par `DIAVIFIN_MIGRATION_TARGET_URL`, avec l’accord explicite de recette jetable. Les sessions ne sont pas transférées. Le mode préinstallé à 19 tables reste séparé.

En cas de refus, arrêter la recette et conserver la copie pour diagnostic. Vérifier les droits, clés, versions, marqueurs d’audit et empreintes. Repartir de la sauvegarde vérifiée dans une nouvelle cible. Ne jamais effacer la table d’historique pour contourner un refus.

## Vérifications reproductibles

Les scripts suivants s’exécutent depuis la racine du paquet, avec les dépendances de recette installées. Les essais PostgreSQL nécessitent les bases locales jetables prévues par le projet.

| Contrôle | Scripts |
|---|---|
| Catalogue et interface | `tests/test_form_register_v51.py`, `tests/test_form_center_rc04.py`, `tests/smoke_form_center_rc04.py` |
| Droits et transfert | `tests/test_commissioning_rc20.py`, `tests/test_pilot_transfer_rc14.py` |
| Historique et réouverture | `tests/test_group_budget_schema_v5.py`, `tests/test_group_budget_v5.py`, `tests/test_group_budget_browser_v5.py` |
| Sage et montants | `tests/test_sage_ten_digit_roundtrip_v51.py`, `tests/smoke_sage_supervision_cloud5.py` |
| Concurrence | `tests/test_load_rc303.py` |

Les empreintes des pièces sont recalculées pour chaque export complet. Les contrôles d’accès au budget portent sur toutes les sociétés concernées. L’indicateur `workspaces_without_distinct_budget_review_candidate` dénombre les dossiers sans deux intervenants habilités distincts pour préparer et contrôler le budget. Il ne prouve aucune signature métier. Le déploiement réel reste soumis à une décision séparée.
