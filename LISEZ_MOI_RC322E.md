# DIAVIFIN V3.0 — RC32.2E | Rapprochement des régularisations et verrou annuel

**Recette locale ciblée. NO-GO production.** Socle CGNC général, MAD, registre pilote maître. Le DDL et les routes existantes restent inchangés.

## Périmètre

- Le moteur `backend/adjustment_review.py` inventorie les sources actives `accounting.adjustment` de la société et de l'exercice. Seule la méthode explicite `comptable_debit_positif` relève du rapprochement automatique RC27.5. Les autres méthodes sont affichées hors périmètre, sans certification.
- Contrôle de la période, du compte, du delta signé, du justificatif, du statut de la source, de la provenance immuable, de la contrepartie et des deux lignes de journal. Une source approuvée à delta nul sans proposition est distinguée d'une source manquante.
- Une proposition manquante, en attente, incohérente, orpheline ou contrepassée dans le même exercice bloque le verrou RC31.3. La comparaison des six colonnes de balance reste obligatoire et indépendante. Aucun mouvement n'est créé par le nouveau contrôle.
- Rapport intégré à l'aperçu annuel (`frontend/annual_close.html`) avec détails par source et révision. L'API recalcule le rapport au commit. Les nouveaux reçus RC31.3 protègent en plus les sources comptables explicites par SHA-256. Les reçus anciens sans ce champ gardent leur format et leur portée historique, sans mise à niveau rétroactive.

## Recette

Décompresser dans un dossier neuf, sans base réelle. Le serveur FastAPI est requis.

```sh
python -m tools.verify_release
python tests/test_adjustment_review_rc322e.py
python tests/test_adjustment_lock_rc322e.py
python tests/smoke_adjustment_review_rc322e.py
python -m tools.reception_v3
python -m tools.recipe_postgres_rc301 --execute --profile adjustment-review --profile adjustment-lock
```

Pour la version MPI, ajouter `--private` à verify_release et `--private-mpi` à reception_v3. Ne pas publier les données MPI. Résultats locaux : 8 scripts serveur, 2 parcours Chromium et 1 audit statique, soit 11/11 contrôles. Les deux profils supplémentaires utilisent des bases jetables distinctes ; aucun profil PostgreSQL réel n'a été exécuté. Voir les rapports dans `docs/`.

## Limites

Ce lot ne calcule pas automatiquement les charges à payer, produits à recevoir, CCA/PCA, provisions, variations de stocks, ni leurs comptes. Il contrôle les propositions RC27.5 déjà documentées, et non l'exhaustivité des travaux de clôture. Les rapprochements des écritures manuelles/importées ou des contrepassations légitimes de l'exercice ne disposent pas encore d'un circuit de résolution documenté : le verrou reste bloqué jusqu'à traitement dans une version ultérieure, sans possibilité de contournement par une simple attestation. Les contrepassations d'un exercice ultérieur ne sont pas assimilées à une annulation de l'exercice source. Le sceau ne certifie pas l'intégrité cryptographique contre un administrateur de base malveillant. Les écritures historiques, Sage, les mouvements des autres modules, les règles sectorielles, la conformité réglementaire et les 30 profils PostgreSQL restent à valider. Les 16 écarts de réception restent ouverts ; aucune autorisation de production. Prochaine priorité : RC32.2F, référentiels et règles sectoriels, puis traitement des exceptions de clôture et recette comptable.
