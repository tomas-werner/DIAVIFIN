# DIAVIFIN V5.0 Alpha — Contrepassation intégrale

**NO-GO production.** Lot de recette synthétique Cloud4 uniquement. Aucun déploiement GitHub/Neon ni certification CGNC. Le build applicatif demeure `4.0-rc22`; ne pas remplacer les migrations historiques.

## Contrat

- L'analyste fournit seulement l'identité de la société, de l'écriture originale, une période mensuelle de destination, la date comptable, le motif et un identifiant unique `v5auto_rev_...`. Le serveur lit l'écriture originale `posted` et `validated`, issue d'une soumission Cloud4 approuvée. Il inverse tous ses débits/crédits à l'identique, conserve comptes et libellés de lignes et réutilise le journal d'origine et la numérotation transactionnelle. Il ne modifie ni ne supprime l'original.
- `cloud4.reversal_link` est une table technique de recette à relation immuable et clés étrangères composées par société. Les deux écritures sont distinctes; l'état du traitement reste dans `cloud4.submission`. Motif de contrepassation, identité de demande et date de création conservés. Une seule tentative par original dans cette Alpha, y compris si rejetée : pas de deuxième tentative ou de contrepassation d'une contrepassation. Une demande identique du même auteur peut retourner le reçu existant (si les préconditions de lecture restent valides); `inspect_reversal` permet de retrouver la relation après un incident réseau.
- Date inverse >= date originale, même exercice, même journal, période mensuelle ouverte à la saisie et à l'approbation. La période originale peut être close; aucune réouverture n'est nécessaire. Les écritures avec axes analytiques, devises, auxiliaires, documents, lettrage, rapprochement, propositions métier ou détails de coûts ne sont pas prises en charge : le lot refuse ces cas plutôt que de perdre leurs liens. Les écritures d'import Sage non soumises via Cloud4 sont hors périmètre. Les règles définitives (contrepassation partielle, exercice suivant, rejet suivi d'une nouvelle demande, journal OD dédié, fiscalité) restent à valider avec Finance.
- La contrepassation est soumise (`submitted`), pas comptabilisée. Le responsable distinct la valide via `cloud4.decide`, ou la rejette. Le trigger `v5_reversal_submission_guard` empêche la modification d'une demande liée par la fonction de correction historique `cloud4.amend` et recontrôle la symétrie à l'approbation. Le rôle n'a pas d'accès direct aux tables. Les opérations d'administrateurs privilégiés hors services ne sont pas couvertes par les garanties du workflow.
- Le grand livre et la balance incluent les deux écritures dès validation de l'inverse, sans effacer le mouvement historique. Si les deux opérations appartiennent au même exercice et concernent les mêmes comptes, leur contribution nette est nulle; les mouvements débit et crédit restent visibles. Exemple : original 100,25 MAD en janvier, inverse en février. Avant approbation : solde débiteur 100,25. Après approbation : ouverture débitrice 100,25, mouvement créditeur 100,25, solde final 0,00. Ce résultat est un scénario de recette, pas une mesure sur les données MPI.

## Ordre d'installation et recette

Le SQL `01_INSTALL_RECETTE.sql` doit être installé **avant les fixtures** sur une base Cloud4 PostgreSQL >=15 neuve, jetable et sans données réelles, après les lots précédents incluant la numérotation et le grand livre. Le script comporte un garde-fou de nom et d'absence d'organisations/pilote. Ne pas exécuter sur la branche Neon de production. Il ajoute une table, quatre fonctions de service/contrôle (dont une fonction de lecture) et une fonction de protection de relation, un rôle et deux triggers, sans changer les tables métier ni les migrations historiques. L'installation n'est pas réexécutable en place; reconstruire la base de recette si nécessaire.

```sh
python tests/test_normalized_reversal_v5alpha.py
python -m tools.recipe_postgres_rc301 --execute --profile cloud-journal
```

La première commande teste validation Python, symétrie au centime, contrats de réponse, refus des cibles et rollback simulé, avec vérification statique SQL. La seconde installe les lots dans l'ordre et exécute les recettes physiques sur PostgreSQL Docker isolé (dépendances requises). Le nouveau test crée des utilisateurs fictifs, vérifie concurrence, refus intersociétés, fermeture de période d'origine, non-modification, rejet, approbation distincte, rollback et impact sur le grand livre et la balance. Ne jamais utiliser un compte ou des identifiants réels pour cette recette.

CLI, sur une cible de recette déjà initialisée avec comptes, périodes et écritures synthétiques :

```sh
python -m backend.normalized_reversal --recipe-only --input integrations/neutral/v5_reversal/02_CONTREPASSATION.example.json
```

Les identifiants du JSON sont fictifs. L'identité individuelle provient du login de recette et des rôles autorisés, pas d'un identifiant transmis dans le JSON. Pour consulter la relation sans soumettre de nouvelle opération, utiliser `SELECT cloud4.inspect_reversal(company_id, original_entry_id)` en remplaçant les paramètres par les identifiants fictifs. Puis utiliser le CLI `backend.cloud_journal --recipe-only decide` avec le numéro de version reçu par inspection, l'identifiant de demande et une décision explicite. Aucun retry automatique après une erreur.

## Etat de livraison

Tests locaux réussis. PostgreSQL physique non exécuté dans le conteneur de génération (pas de Docker/serveur/driver psycopg). Aucun raccordement HTTP ou frontend réalisé dans ce lot. Les migrations de production, la sécurité réelle, la politique comptable et la recette de bout en bout restent à valider. Prochaine étape de développement proposée : lettrage normalisé et contrôles sur les soldes auxiliaires.
