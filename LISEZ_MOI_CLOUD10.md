# DIAVIFIN V3.0 - RC32.5A-cloud10

**Statut : recette uniquement, NO-GO production.** Base source : cloud9, version generaliste. Aucun secret, aucune donnee MPI, aucune migration SQL nouvelle.

## Circuits de validation

Le moteur existant est conserve : un dossier correspond a une seule societe dont l'identite est verrouillee. Un administrateur peut activer une regle distincte par dossier pour une ecriture controlee, une facture/avoir ou un reglement. Les seuils renforces inclusifs en MAD restent reserves aux ecritures et reglements. Les delegations temporaires, la version optimiste de politique, le motif et l'historique restent obligatoires selon les regles existantes. La configuration ne confere jamais de droits supplementaires.

Cloud10 ajoute :

- L'identification des contributeurs a l'en-tete et aux lignes liees (lignes comptables, lignes de facture, echeances), a partir des evenements de preparation disponibles. Les lignes archivees encore liees sont incluses. Les modifications de preparation dans la transaction courante sont egalement prises en compte.
- Pour un circuit facture active : une ligne/echeance nouvelle ou modifiee doit appartenir a une facture active de la meme societe et du meme exercice. Le contenu financier et les rattachements sont figes lorsque l'en-tete est soumis, controle ou approuve. Un retour au brouillon doit etre effectue avant une correction, dans une transaction distincte. Les changements de statut independants des lignes restent possibles.
- Le diagnostic administrateur de disponibilite des circuits enregistres affiche les effectifs actuellement habilites, les circuits ordinaires et renforces, et tient compte des delegations et de la separation controleur/approbateur. Il ne garantit pas qu'une operation precise est eligible : ses contributeurs, ses montants et les autres gardes doivent encore etre verifies.
- Indexation des liens en memoire une seule fois par transaction et requetes d'historique par lots de 400 identifiants (pas de nouvelle table).

## Utilisation

Ouvrir `/workflow-builder` apres connexion administrateur. Choisir le dossier, configurer les operations prises en charge, documenter le motif, enregistrer. Actualiser apres un changement d'habilitations. Les routes API existantes sont conservees, la reponse administrateur ajoute `company_id` et `readiness`. Aucun changement `.env` ni nouvelle base Neon requis.

## Controles

Douze scripts locaux cibles reussis, dont deux tests navigateur Chromium. Voir `docs/CLOUD10_TEST_RESULTS.json`. Le nouveau profil `workflow-cloud10` est ajoute a la matrice GitHub Actions, portant le total a 50 profils repartis en sept lots. Pour une recette PostgreSQL 16 isolee (Docker et psql requis, jamais une base reelle) :

```sh
python tools/recipe_postgres_rc301.py --profile workflow-cloud10 --execute --report /tmp/cloud10-postgres.json
```

## Limites explicites

- Routage pilote opt-in pour trois operations, pas moteur BPM generique pour tous les formulaires ; les seuils MAD ne sont pas etendus aux factures. Pas d'ecriture dans le journal normalise via ce circuit.
- Les protections de contenu des factures sont liees a la regle active ; retirer la regle retire cette protection additionnelle. L'ancien circuit et ses contraintes continuent de s'appliquer. Ce lot ne constitue pas une certification de facture ni un controle exhaustif des modifications historiques des lignes autrefois rattachees a un autre en-tete.
- La provenance s'appuie sur l'historique disponible ; les anciennes reprises avec evenement baseline ne reconstituent pas les auteurs anterieurs a cette reprise. Aucun changement des historiques ou des empreintes de politiques anciennes.
- Le diagnostic de disponibilite ne remplace pas un controle de separation des fonctions sur une transaction precise.
- PostgreSQL/Neon, Cloudinary reel, concurrence SQL distante, connecteur natif Sage et recette generale complete non executes ici. Aucun deploiement ni publication GitHub. Source de reference : registre pilote. Les 150 tables normalisees et 727 relations demeurent inchangees.
