# DIAVIFIN V4.0 RC22 - Catalogue SQL et precontrole d'identites

**Candidat de recette, NO-GO production.** Cette livraison conserve le frontend, les 19 tables pilotes et les 150 tables normalisees. Les 49 fichiers historiques `database/` sont inchanges. Le correctif optionnel dans `integrations/neutral/rc22_catalogue/` concerne uniquement les metadonnees de configuration; il n'est pas execute automatiquement.

## Catalogue SQL

La verification deterministe `python -m tools.reconcile_catalog_rc22 --output /chemin/prive/catalogue` compare le catalogue frontend, les seeds SQL et toutes les migrations normalisees existantes. 115 formulaires/1 645 champs physiques sont identifies, mais seulement 107/1 593 sont initialises par les seeds SQL. Les scripts de recette ajoutent 8 definitions desactivees, 52 champs en lecture seule et 8 liens primaires vers les familles, sans modifier les lignes existantes. Le lot comporte un diagnostic en lecture seule, une simulation rollback, une installation explicite pour base de recette et un contrat de correspondance. Voir `integrations/neutral/rc22_catalogue/LISEZ_MOI.md`. Ces metadonnees ne conferent aucun droit ni nouvelle route. Aucune execution PostgreSQL physique ici.

## Precontrole d'identites (operateur hors HTTP)

`backend.preference_identity_preflight` reutilise le sceau de la source figee et la relecture relationnelle independante. Il ne provisionne aucun compte ni ne copie les mots de passe, les roles ou les validations. Aucun stockage de preferences n'est active. Le registre pilote reste maitre. L'operateur doit disposer d'une copie SQLite verifiee et figee du pilote, sans WAL/SHM/journal, et d'une projection normalisee de recette deja scellee sur la meme revision. Utiliser un volume chiffre et un dossier prive appartenant a l'operateur (0700 sur POSIX), des fichiers 0600. Jamais de fichier de correspondance prive dans Git ou dans le ZIP.

1. Creer le brouillon prive, sans connexion PostgreSQL:

```sh
python -m backend.preference_identity_preflight --frozen-source /volume/prive/source.sqlite3 --workspace-id ID_DOSSIER --draft-output /volume/prive/binding.json
```

2. L'operateur habilite verifie hors outil le proprietaire de chaque identite. Renseigner `target_company_id` (chaine decimale exacte), les `external_subject` normalises et les listes `expected_target_roles` approuvees. Aucune correspondance par nom/e-mail, aucune equivalence de role implicite. Ne pas modifier le sceau `source_digest`. Supprimer d'un brouillon les lignes non encore remappees pour obtenir un rapport partiel; aucune couverture complete ne sera annoncee.
3. Configurer `DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST=1` et `DIAVIFIN_BINDING_RECIPE_URL` dans l'environnement prive de recette (URL SQLAlchemy `postgresql+psycopg`, base `diavifin_test_*`, `sslmode=verify-full` hors loopback). Ne jamais communiquer l'URL ou le fichier prive. Executer avec un compte habilite en lecture sur les projections et le registre d'identite de recette:

```sh
python -m backend.preference_identity_preflight --frozen-source /volume/prive/source.sqlite3 --private-binding /volume/prive/binding.json
```

La transaction PostgreSQL est `REPEATABLE READ READ ONLY`; le moteur confirme le manifeste, la provenance et la relecture des donnees mappees, l'ID societe explicitement attendu, le compte et l'appartenance actifs, et l'ensemble exact des roles actuels autorises pour cette societe. Le rapport est agrege, sans identifiant individuel ni secret. Une divergence bloque le parcours. La couverture n'est pas une preuve d'identite humaine, de droits par formulaire/colonne, de RLS ou d'habilitation historique. Aucun grant et aucune ecriture. Un rapport partiel ou complet n'autorise pas de bascule.

## Recette et suite

`python run_recipe.py --only test_catalog_reconciliation_v4rc22.py --only test_preference_identity_preflight_v4rc22.py --only test_identity_migration_v4rc22.py --only test_grid_preferences_v4rc22.py --only test_cloud7_architecture.py --only test_final_reception_v4rc20.py --jobs 4 --report ../catalogue-identites-api.json`.

Tests synthetiques SQLite, verification statique; PostgreSQL physique, Neon et GitHub ne sont pas modifies. L'execution des lots Neon Structure et Preferences reste distincte. Etapes suivantes : valider les trois lots sur branche autorisee, correspondances reelles et politiques d'acces, puis service de preferences normalise (CAS et audit), moteur transactionnel et reprise controlee du pilote, integrations et reception finale.
