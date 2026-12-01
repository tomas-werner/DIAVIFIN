# DIAVIFIN V3.0 RC31.5

## Démarrage

- `DIAVIFIN.html` : démonstration autonome généraliste, sans données MPI. Le HTML autonome ne peut pas exécuter le nouveau workflow serveur.
- Pour le registre partagé, suivre `README.md` et les guides d'installation existants : installer les dépendances, initialiser un administrateur de recette, démarrer le backend local, créer un dossier fictif et ses utilisateurs. Ne pas exposer le pilote à Internet. Ne pas utiliser de données réelles non autorisées.
- Ouvrir un dossier collaboratif autorisé, Comptabilité générale > Adaptateurs externes > Ouvrir les adaptateurs serveur. Sélectionner l'exercice et la section Import contrôlé par lot.
- Charger un tableau JSON conforme à l'exemple `integrations/neutral/external_batch.example.json` ; remplacer les identifiants fictifs avec les correspondances explicites et les justificatifs d'un export autorisé. Maximum 50 événements, même système/dossier et exercice. N'insérer aucun secret.
- Cliquer Contrôler le lot. Corriger chaque blocage. Télécharger le diagnostic si nécessaire. Les différences de contenu ne sont pas corrigées automatiquement : elles sont proposées à examen indépendant.
- Cocher la confirmation et cliquer Enregistrer le lot. Tous les nouveaux reçus sont enregistrés dans une seule transaction. Puis examiner chacun via le registre. Aucun journal ni pièce métier n'est écrit ; aucun transfert externe effectué. En cas de conflit de révision, recharger et contrôler de nouveau. Rejeu strict sans doublon sur une nouvelle prévisualisation.

## Vérification

`python tests/test_external_batches_rc315.py` ; `python tests/smoke_external_batches_rc315.py` (Chromium et Playwright requis). `python tools/audit_rc312.py` pour audit statique transversal. `python tools/recipe_postgres_rc301.py` plan de 17 profils ; `--execute` uniquement en environnement Docker jetable documenté, jamais sur une base de production.

## Sources et limites

Benchmark : `docs/RC315_BENCHMARK_GITHUB.md`. Les projets publics inspirent des principes ; aucun code tiers incorporé. Voir la note de version et le dossier de finalisation. Connecteurs réels Sage/Avialux, source maître, validation du CGNC exhaustif, unification SQL, audit indépendant et recette PostgreSQL restent ouverts. MPI est exclusivement une fixture privée. NO-GO production.
