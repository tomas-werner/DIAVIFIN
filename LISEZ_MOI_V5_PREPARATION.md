# DIAVIFIN — Préparation V5.0 sur la base RC22

**Version applicative inchangée : 4.0-rc22. NO-GO.** Objectif fixé : V5.0 prête à l'utilisation après fermeture des conditions de réception. Ne pas présenter cette archive comme V5.0 finale.

## Livraison

- `tools/v5_preflight.py` : générateur déterministe de contrôle physique de Neon et matrice des 115 formulaires, sans connexion ni modification de données.
- `integrations/neutral/v5_preflight/` : deux scripts SQL de lecture seule, référence structurelle, matrice des formulaires et guide. Le script compare le schéma physique au contrat du code, au-delà d'un simple comptage. Le deuxième inventorie les privilèges et RLS sans les certifier.
- `tools/v5_checklist.py` : checklist détaillée de 47 critères, neuf phases, responsables proposés et preuves attendues. La génération prend les nombres de recettes réels dans le code. `docs/V5.0_CHECKLIST.html` est un suivi local autonome, `docs/V5.0_CHECKLIST.md` est sa version textuelle, `docs/V5.0_PLAN.json` le contrat de suivi. Aucun statut validé par défaut; l'outil n'accorde jamais de GO.
- `tests/test_v5_preflight.py` intégré à `run_recipe.py`.

## Vérification

```sh
python -m tools.verify_release
python run_recipe.py --only test_v5_preflight.py --report /chemin/prive/v5-preflight.json
python -m tools.v5_preflight --output /chemin/prive/diagnostic
python -m tools.v5_checklist --output /chemin/prive/checklist
```

Les 49 fichiers SQL historiques restent inchangés. La première étape externe consiste à exécuter le diagnostic de lecture seule sur Neon de recette, puis les lots Structure, Catalogue et Préférences selon les résultats. Ne pas utiliser une base pilote comme cible normalisée. La finalisation du moteur transactionnel, le remappage et la migration réelle, les intégrations, les tests physiques, l'exploitation et la recette métier restent bloquants.

Utiliser `tools.final_reception` et `.github/workflows/final-reception.yml` pour la réception technique intégrale. Conserver tous les rapports sur le même commit/manifeste et les rattacher aux critères V5; aucun rapport synthétique ne constitue un GO. Les seuils de charge, RPO/RTO et responsables sont à approuver avec IT et Direction. Après acceptation, changer le numéro de release, régénérer les preuves sur le candidat final, signer la bascule et la vérification post-bascule.
