# DIAVIFIN V4.0 RC22 - Vues portables et preparation du stockage SQL

**Candidat de recette, NO-GO production.** Suite cumulative de Saisie typee. Les 115 formulaires et les 19 tables du pilote sont conserves. Les 150 tables normalisees restent la cible. Aucun changement de DDL ni de secrets. Aucune persistance serveur des preferences utilisateur n'est activee par cette livraison.

## Utilisation

Dans le registre SQL, choisir un formulaire standard, regler les colonnes, leurs largeurs, leur fixation, le tri, la pagination et les indicateurs de qualite, puis enregistrer une vue locale sous un libelle neutre. Selectionner la vue et cliquer **Exporter la vue JSON**. Sur un autre navigateur ou dossier autorise, choisir le meme formulaire standard, cliquer **Importer une vue JSON** et selectionner le fichier. Confirmer tout remplacement d'une vue de meme nom. Appliquer la vue importee. Maximum 12 vues par formulaire et fichier de 32 Kio. Les extensions de champs personnalisees ne sont pas portables par ce premier contrat.

Le serveur valide la disposition pour le formulaire standard sur la revision courante du dossier et n'accepte que les cles autorisees. Les comptes sans affectation, les consultations filtrees et les revisions perimees sont refuses. Le fichier ne contient pas de lignes metier, de valeurs de filtres, de donnees de session ou d'identifiants utilisateurs/societes. Le nom de la vue est un texte saisi par l'utilisateur: ne pas y mettre d'information privee. Aucun fichier ne confere un droit d'acces. Les vues restent en stockage navigateur isole par utilisateur/dossier. Aucun partage automatique, aucune synchronisation entre appareils.

## Preparation SQL sur Neon

La table existante `configuration.form_preference` est la cible; sa cle unique est `(company_id, form_code, user_id)`. Le futur format normalise est le namespace `grid_v1` dans `preferences`, marque par `contract: diavifin.grid-layouts.v1`, et contient une liste `views` avec les objets de disposition valides par le catalogue. Le format exact de cette livraison remplace la proposition initiale non implementee du lot 05; ne pas ecraser un namespace deja utilise par un autre contrat. Conserver les autres cles JSON. Pour le futur service de persistance: authentifier le sujet normalise, verifier les droits de societe et de formulaire, resoudre les alias vers le code SQL existant, comparer le document anterieur complet (CAS) et relire le resultat sous transaction; controler la concurrence et tracer l'acteur par un contexte serveur protege. Les identifiants du pilote ne sont jamais des IDs SQL normalises. L'identite, la societe et la politique de droits ne peuvent pas provenir du fichier JSON.

`integrations/neutral/RC22_grid_preferences_rehearsal.sql` est une recette PostgreSQL physique autonome a executer entierement sur une base normalisee de recette `diavifin_test_*` (PG >=15, UTF8), exclusivement apres verification de la branche et installation officielle du modele normalise. Elle cree deux societes et deux utilisateurs **synthetiques** temporaires, puis controle l'insertion, la modification conditionnelle, la relecture, les cles JSON preservees, les cles unique et etrangere, les predicates explicites de droits et le trigger d'audit. Aucun changement de DDL ou de droits. ROLLBACK final; les sequences peuvent avancer. En cas d'erreur, ROLLBACK et arret. Le script ne certifie pas RLS, les privileges de service, la concurrence physique entre sessions, les correspondances reelles des identites, ou l'exactitude de la branche choisie. Aucun passage automatique en production. Ce script n'est pas execute ici faute de PostgreSQL physique. Il n'est pas un script d'installation ni une migration de donnees.

## Recettes locales

```sh
python -m tools.verify_release
python run_recipe.py --only test_grid_preferences_v4rc22.py --only test_grid_analysis_v4rc22.py --only test_read_access_rc6.py --only test_remote_grid_typed_v4rc22.py --only test_cloud7_architecture.py --only test_final_reception_v4rc20.py --jobs 4 --report ../preferences-api.json
python run_recipe.py --browser-only --only smoke_grid_preferences_v4rc22.py --only smoke_grid_analysis_v4rc22.py --report ../preferences-ui.json
```

Les tests API utilisent SQLite et des donnees synthetiques; Chromium utilise FastAPI TestClient avec transport et stockage navigateur simules. Le test de capture de telechargement est simule. Aucune preuve de persistance entre appareils ou de connexion Neon. Les preuves PostgreSQL, de remappage et d'autorisation restent necessaires. Les 49 fichiers du repertoire database sont inchanges. Le lot Neon Structure precedent reste applicable, mais ne pas y ajouter une vingtieme table pilote. La nouvelle recette SQL est separee.
