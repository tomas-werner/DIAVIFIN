# DIAVIFIN V5.0 RC01 — patrimoine, catalogue et dossier annuel de revue

**Candidat local de recette. NO-GO production.** Aucun déploiement, accès Neon ou changement de GitHub. Le numéro RC01 identifie cette livraison de consolidation; le frontend et le serveur HTTP restent au build historique 4.0-rc22.

## Livré

1. Registre Excel historique intégré tel quel dans `docs/patrimoine/`, manifeste Alpha figé, contrôle de conservation et matrice de raccordement des 115 formulaires.
2. Correctif de catalogue historique réutilisé : 8 définitions désactivées, 52 champs en lecture seule et 8 liens famille. Aucune nouvelle migration redondante, aucune activation des droits. Tests statiques et simulation SQLite de l'existant exécutés. Voir `integrations/neutral/rc22_catalogue/`.
3. Nouveau moteur local `backend.normalized_financial_package` : assemblage déterministe du bilan/CPC/ESG, CAF, tableau de financement (avec comparatif) et ETIC; même archive de résultat annuel pour l'exercice courant; contrôle des identités, des sources, des écarts et des empreintes. Candidat révisable, lien vers l'empreinte du précédent et vérification par recalcul. Toute publication reste bloquée. Voir `integrations/neutral/v5_financial_package/`.
4. Tests de conservation et du dossier financier intégrés au lanceur `run_recipe.py`, ainsi que le test ETIC historique manquant dans sa liste locale.

## Utilisation locale

Depuis la racine du projet, après installation des dépendances Python de recette :

```sh
python tools/verify_release.py
python -m tools.patrimoine_v5 --output /tmp/diavifin-audit-rc01
python tests/test_catalog_reconciliation_v4rc22.py
python tests/test_patrimoine_v5rc01.py
python tests/test_financial_package_v5rc01.py
```

La régénération dans un répertoire externe évite de modifier les fichiers couverts par le manifeste de livraison. Les tests ne se connectent pas à la base métier. `docs/patrimoine/TESTS_RC01.json` indique ce qui a été exécuté et les limites.

## Étapes restant à traiter, dans l'ordre

- RC02 : contrôler une base PostgreSQL isolée, installer les migrations officielles manquantes, rejouer la simulation et l'installation catalogue après diagnostic; relever les écarts et vérifier les droits. Ne jamais exécuter sur la base pilote ou la production.
- RC03 : compléter les états CGNC, annexes et financement, définir l'approbation authentifiée, registre durable des versions et publication interne avec droits; les dossiers locaux ne constituent pas une publication officielle.
- RC04–RC06 : qualifier les 115 formulaires, raccorder les services normalisés aux fenêtres, connecter les modules métier et préparer la migration du registre pilote sans double maître.
- RC07–RC10 : valider Neon, Cloudinary, Sage, Power BI et l'isolation des sociétés.
- RC11–RC12 : recette complète MPI et autre secteur, corrections, décision de mise en service. Les 47 critères existants `docs/V5.0_CHECKLIST.md` restent obligatoires.

Le correctif SQL n'est pas lancé automatiquement; la branche physique, le rôle et la conformité CGNC restent à valider. Le dossier de revue local ne persiste pas en PostgreSQL et ne remplace ni les validations métier, ni une signature. Aucune nouvelle table métier dans RC01.
