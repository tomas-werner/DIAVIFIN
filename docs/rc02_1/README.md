# DIAVIFIN V5.0 RC02.1 — consolidation de recette

**Candidat cumulatif, non autorisé en production.** Le build applicatif historique reste `4.0-rc22`. Cette livraison conserve RC01, le pré-audit RC02 et les moteurs V5 Alpha. Elle apporte une consultation HTML du dossier annuel local, avec recalcul intégral avant restitution, traçabilité, comparaison, annexes et blocages. Il ne s'agit ni d'un nouveau serveur, ni d'une connexion Neon, ni d'une publication d'états officiels.

## Utilisation

Depuis la racine du projet, installer les dépendances existantes conformément aux guides historiques. Vérifier le manifeste, puis lancer les tests :

```sh
python tools/verify_release.py
python run_recipe.py --only test_v5_rc02_audit.py --only test_v5_financial_view.py --only test_patrimoine_v5rc01.py --only test_financial_package_v5rc01.py --report ../recette-cible.json
python run_recipe.py --browser-only --only smoke_v5_financial_view.py --report ../recette-navigateur-cible.json
```

La suite complète reste `python run_recipe.py --jobs 4 --report ../recette-locale.json` et `python run_recipe.py --browser-only --network-browser --report ../recette-navigateur.json`. Utiliser des noms de rapports nouveaux et un environnement de recette isolé. Les profils PostgreSQL physiques et le mécanisme historique `tools/final_reception.py` demeurent nécessaires. Ne pas exécuter de scripts d'installation sur une base de production.

### Dossier financier de travail

Ouvrir `docs/rc02_1/DOSSIER_FINANCIER_FICTIF.html` avec un navigateur. Les chiffres sont exclusivement synthétiques. Pour recalculer une restitution à partir de sources locales de recette autorisées :

```sh
python tools/v5_financial_view.py --recipe-only --request integrations/neutral/v5_financial_package/01_REQUETE_FICTIVE.json --sources integrations/neutral/v5_financial_package/02_SOURCES_FICTIVES.json --bundle integrations/neutral/v5_financial_package/03_DOSSIER_FICTIF.json --output ../nouveau-dossier.html
```

L'option `--bundle` est facultative : sans elle, le dossier est calculé. Pour une révision ultérieure, fournir également `--parent` avec le dossier précédent. La restitution vérifie le contenu et rejoue les moteurs, refuse les falsifications même si une empreinte a été recalculée, n'écrase aucun fichier et ne publie rien. Un export utilisant des données métier serait confidentiel et doit rester hors Git, hors des archives publiques et dans un emplacement local autorisé. Les empreintes ne sont pas des signatures. La restitution n'est pas branchée aux routes HTTP de production et ne crée aucun droit d'accès supplémentaire.

## Registre de clôture par lot

| Lot | Avancement vérifié et suites bloquantes |
|---|---|
| RC01 | Patrimoine conservé; registre de 115 formulaires, 1 645 champs. |
| RC02 | Inventaire 162 tables, 2 507 colonnes, 778 FK; diagnostic cumulatif prêt. Exécution Neon, comparaison physique, droits et correctif des métadonnées non recettés. |
| RC03 | Tests synthétiques des moteurs comptables réussis; recettes PostgreSQL, CGNC réel, approbations et exactitude sur dossiers autorisés restent obligatoires. |
| RC04 | Restitution annuelle locale ajoutée; 19 candidats de projection HTTP historique, 25 formulaires avec services explicitement cartographiés (ensembles non disjoints). 0/115 recettés de bout en bout sur le moteur normalisé. |
| RC05 | Contrôles de cycles et liens testés localement; écritures intermodules physiques, rollback et idempotence à vérifier. |
| RC06 | Contrôles de pré-bascule et conservation synthétique passés; pas de migration MPI ni de rapprochement réel. |
| RC07 | Configuration et sauvegarde simulées; Neon, Cloudinary et restauration réelle non validés. |
| RC08 | Tests locaux Sage réussis; édition/échanges Sage et rapprochement réel à valider. |
| RC09 | Exports et contrôles BI locaux réussis; actualisation Power BI et isolation réelle à valider. |
| RC10 | Tests locaux des accès, MFA et permissions réussis; audit de sécurité indépendant et rôles PostgreSQL requis. |
| RC11 | 65 exécutions de tests ciblées (61 scripts distincts), toutes terminées; 2 contrôles PostgreSQL explicitement reportés. Suite complète, navigateur réseau et recette physique non terminés. |
| RC12 | ZIP cumulatif vérifiable; procès-verbal de réception, GO et bascule réelle non effectués. |

Le suivi officiel reste **4/41 étapes validées** (RC01 seulement), et les 47 critères de réception détaillés de `docs/V5.0_PLAN.json` restent inchangés. Le résultat de tests locaux n'autorise pas à clôturer les étapes nécessitant des preuves externes. Le rapport `RECETTE_LOCALE.json` distingue les exécutions sur la source RC02 et les régressions sur le code RC02.1. Il ne constitue pas un rapport de recette complète lié au manifeste final ni une attestation signée.

## Ordre impératif de reprise

1. Sur une branche Neon de recette autorisée, diagnostic en lecture seule et comparaison au référentiel cumulatif. Examiner les écarts et les droits. Les extensions V5 sont des scripts de recette synthétique, pas des migrations de production prêtes à appliquer.
2. Exécuter le profil PostgreSQL `cloud-journal` dans le cluster jetable prévu par le runner. Recetter le catalogue dans l'ordre diagnostic / simulation ROLLBACK / installation approuvée sur recette. Les 8 définitions et 52 champs manquants restent protégés selon le correctif existant.
3. Raccorder les services spécialisés aux interfaces autorisées, avec identité, droits, journalisation, révision, transaction et tests positifs/négatifs pour chaque formulaire. Ne pas contourner les guards avec une route CRUD générique.
4. Effectuer les recettes intermodules puis migrer un dossier autorisé (copie de MPI et autre secteur) avec rapprochement, pièces, historique, exclusions et retour arrière.
5. Tester les connecteurs et l'infrastructure réels, la sécurité, la charge, la restauration et la recette métier. Rejouer la suite de réception complète sur le commit/manifeste final. Obtenir l'approbation formelle avant toute bascule.

Aucun accès externe, secret, donnée privée, envoi GitHub ou modification de base n'a été effectué pendant cette livraison. Le test de navigation Chromium utilise le DOM en mémoire car l'environnement interdit `file://`; le navigateur de l'utilisateur et la navigation réseau n'ont pas été validés par ce test.
