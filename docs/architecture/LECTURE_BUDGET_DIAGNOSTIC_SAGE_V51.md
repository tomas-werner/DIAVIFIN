# DIAVIFIN V5.1 | Contrôle du budget et diagnostic Sage

## Comparer un scénario

La consultation PostgreSQL est réservée à la recette locale sur données fictives. Le registre pilote reste la source des décisions. La comparaison ne transfère aucune approbation et ne certifie pas la couverture des mois manquants.

1. Dans **Validation des versions budgétaires**, choisir un scénario mensuel dédié au budget ou aux prévisions et charger son aperçu.
2. En recette isolée, cliquer sur **Comparer les lignes PostgreSQL**. Contrôler le mois, le plan, le compte à dix chiffres, le projet, le centre de coûts et le montant signé en MAD. Le statut et la version affichés dans cette section viennent de PostgreSQL.
3. En cas de divergence, vérifier la révision, le calendrier, les axes et les montants à la source. Une différence de 0,01 MAD ou un changement d’axe suffit à refuser tout le résultat. Actualiser le dossier après une correction. Le changement de scénario efface la comparaison.
4. Si une validation est requise, utiliser les actions habituelles du pilote. Le préparateur soumet, le responsable contrôle et la direction approuve. Une nouvelle lecture est nécessaire après chaque transition.

Le service compare toutes les lignes actives, jusqu’à 2 000, en classes 6 et 7 du CGNC. Il refuse les doublons, les fractions de centime, les scénarios mixtes, les références documentaires et les scénarios avec période de base. La requête vérifie le dossier, la société, le scénario, la révision et l’empreinte courante. Deux dossiers avec les mêmes codes peuvent avoir des montants différents.

| Réponse | Conduite à tenir |
| --- | --- |
| 401 | Se reconnecter avec le second facteur. |
| 403 ou 404 | Vérifier le profil local, l’affectation du dossier, la lecture intégrale et l’habilitation SQL. |
| 409 | Recharger l’aperçu puis rapprocher les données à la source. |
| 503 | Vérifier le registre, le fichier privé et les privilèges du lecteur. Aucune valeur de remplacement ne s’affiche. |

## Examiner un export Sage

Dans l’aperçu d’import, les lignes lisibles sans numéro de pièce restent séparées. Pour chaque triplet exact date, journal et pièce, le diagnostic compte les groupes déséquilibrés, les groupes à compte unique et ceux d’une seule ligne. Un groupe peut cumuler ces motifs. Le nombre de groupes à vérifier ne les compte qu’une fois. L’écart signé correspond au débit moins le crédit à quatre décimales.

Les deux aperçus affichent chacun au plus 100 éléments. Les compteurs incluent les éléments omis. Les erreurs de lecture restent dans les contrôles de source. Lorsque le détail est bloqué, demander dans Sage le numéro commun d’écriture et les lignes de contrepartie d’origine, puis réexaminer l’export. Ne pas reconstituer une pièce à partir du libellé ou du montant. Le diagnostic ne crée aucune écriture. Les critères de la balance et de la reprise détaillée restent distincts.

## Reproduire sur un poste de test

Depuis la racine du dépôt, utiliser un compte Linux non privilégié, les dépendances PostgreSQL du projet, HTTPX, Node.js et les binaires de la version choisie. Le lanceur crée puis arrête une instance jetable. Les chemins des rapports doivent être neufs.

```sh
python tools/recipe_postgres_rc301.py --execute --runner native --profile budget-unified --report budget-pg16.json
python tools/recipe_postgres_rc301.py --execute --runner native18 --profile budget-unified --report budget-pg18.json
python tests/test_sage_distribution_v4.py
python tests/test_sage_ten_digit_roundtrip_v51.py
```

Avec Playwright et Chromium installés, exécuter également les deux contrôles d’interface.

```sh
python tests/test_budget_approval_browser_v5.py
python tests/smoke_sage_distribution_v4.py
```

Le premier test de navigateur contrôle le circuit du pilote avec des réponses simulées. Pour vérifier le trajet complet de lecture SQL dans Chromium, ajouter l’argument `--browser` à l’étape `tests/test_budget_readback_v51.py` dans une copie locale du profil `budget-unified`. Le profil standard teste déjà l’API sur une base physique.

## Limites techniques et retour arrière

Le profil `DIAVIFIN_BUDGET_READ_PROFILE` vaut `off` par défaut. La recette crée ses propres utilisateurs, active le mode `isolated`, impose MFA et politiques de lecture et d’écriture, désactive les services externes et utilise un pilote SQLite temporaire. Elle installe `database/V51_budget_reader_isolated.sql` uniquement dans la base de test dédiée. Ce script ne fait pas partie des migrations de la base métier.

Chaque sujet dispose d’un identifiant SQL distinct. La vue `budget_read.monthly` vérifie la session SQL, les affectations et les adhésions actives. Les quatre tables de correspondance restent privées. Le serveur lit le fichier local temporaire indiqué par `DIAVIFIN_BUDGET_READ_CONFIG` hors dépôt, mode 0600. Aucun identifiant SQL ne vient du navigateur. La lecture utilise une transaction PostgreSQL en lecture seule et isolation répétable. Le pilote conserve son verrou de sérialisation local. Une révocation s’applique à la prochaine requête.

Arrêter le processus de recette et revenir au profil par défaut pour désactiver la route. Le lanceur détruit les ressources temporaires. Aucun transfert vers une base réelle, aucun changement des formulaires protégés et aucune mise en production ne sont inclus.
