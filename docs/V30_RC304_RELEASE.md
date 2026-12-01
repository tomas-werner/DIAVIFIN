# DIAVIFIN V3.0 RC30.4 — Final Quality Assurance

**Candidat de recette, NO-GO production.** Dernière version de recette en date. Il ne s'agit pas de la version définitive autorisée.

- `docs/RC304_RECEPTION.md` : dossier de réception, décisions V3.0, couverture des 20 modules, écarts, critères et signatures à obtenir.
- `docs/RC304_ECARTS.json` : registre machine-lisible des 16 écarts ouverts (P0/P1), responsables proposés.
- `docs/AUDIT_RC304.json` : relations SQL et couverture catalogue/passerelle/API, audit statique uniquement.
- `docs/TEST_RESULTS_RC304.json` : recette locale élargie et limites explicites.
- `docs/POSTGRES_STATUS_RC304.json` : état de la tentative PostgreSQL, aucun profil exécuté.
- `tools/audit_rc304.py` : audit reproductible de structure ; aucune connexion SQL.
- `run_recipe.py` : recette locale avec statut des scripts, sauts explicites, option navigateur et opt-in privé MPI ; aucune approbation automatique.

Ouvrir `DIAVIFIN.html` pour la démonstration ; l'archive privée contient aussi `DIAVIFIN_MPI.html`. Les écrans collaboratifs nécessitent le serveur FastAPI, pas seulement le HTML. Ne pas publier les fichiers MPI ni les utiliser dans un CI public.

Sur une extraction de recette privée et isolée, installer les dépendances (voir README et guides historiques), vérifier le manifeste, puis lancer les tests. Exemple :

```bash
python -m tools.verify_release
python tools/audit_rc304.py --output /chemin/prive/audit.json
python run_recipe.py --browser --timeout 120 --report /chemin/prive/recette.json
```

Pour l'archive confidentielle : utiliser `python -m tools.verify_release --private`, et `--private-mpi` si les tests des données privées sont autorisés. Ajouter `--network-browser` seulement sur un hôte où Chromium peut accéder au serveur HTTP local. Voir le dossier de réception pour la suite PostgreSQL et les conditions de mise en service. Les 145 tables et 713 clés étrangères normalisées, ainsi que les 19 tables du pilote, sont inchangées.
