# DIAVIFIN V3.0 RC31.3 — Candidat de finalisation

**Recette locale, NO-GO production.** ERP financier et comptable généraliste, multisociété et multisectoriel. Le dossier MPI est un exemple privé, non un modèle obligatoire. Le socle CGNC général est proposé par défaut, le PCSI reste optionnel.

## Essayer

- `DIAVIFIN.html` : démonstration autonome sans données MPI. Les écrans collaboratifs nécessitent le serveur.
- `DIAVIFIN_MPI.html` : variante privée, historique de test, à conserver exclusivement sur un poste autorisé.
- Windows : `INSTALL_WINDOWS.bat`, `INIT_ADMIN_WINDOWS.bat` (première initialisation), `START_WINDOWS.bat`. Linux : `bash INSTALL_LINUX.sh`, `.venv/bin/python -m backend.collaboration init-admin --login admin --name "Administrateur DIAVIFIN"` (une fois), `bash START_LINUX.sh`.
- Ouvrir `http://127.0.0.1:8080/collaboration`. Créer un dossier de recette, ses collaborateurs et son exercice. Ne pas exposer ce serveur local au réseau. Aucun mot de passe n'est livré.
- Comptabilité générale > Référentiel & TVA : choisir un exercice, documenter son référentiel, créer une version. Dans la revue, choisir cette version, charger un CSV de plan documenté, contrôler puis créer uniquement les nouveaux comptes. Un lot divergent est refusé. Ne jamais confondre le plan exemple et un plan officiel exhaustif.
- Comptabilité générale > Verrou annuel : sélectionner la balance après clôture, le référentiel applicable et les justificatifs. Le serveur compare les six colonnes, les écritures approuvées et les soldes de résultat ; le contrôleur distinct du préparateur verrouille le journal après concordance. Le verrou ne ferme ni Sage ni tous les modules.

## Vérifier

```bash
python -m tools.verify_release
python tools/audit_rc312.py --output /chemin/prive/audit.json
python run_recipe.py --browser --report /chemin/prive/recette.json
python tools/recipe_postgres_rc301.py --execute --report /chemin/prive/postgres.json
```

La variante privée exige `python -m tools.verify_release --private`. L'option `--private-mpi` pour les recettes est exclusivement destinée à un poste privé autorisé. Les tests PostgreSQL créent des bases synthétiques isolées ; jamais une base réelle. Voir `docs/RC313_FINALISATION.md` pour les décisions, critères de réception et blocages.
