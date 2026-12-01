# DIAVIFIN V3.0 — RC30.2 | Circuits de validation et habilitations

**Candidat de recette, NO-GO production.** Reprise de RC30.1. Les choix V3.0 sont conservés : multisociété/multisectoriel, workflow humain, Sage/Avialux à intégrer, hébergement hybride, exports Excel/CSV et absence d'IA.

## Implémentation

- Administration > Circuits de validation (`/workflow-builder`), accessible via le portail collaboratif et les habilitations d'écriture. API admin GET/PUT `/api/collab/admin/workspaces/{wid}/workflow-policy` ; API membre GET `/api/collab/workspaces/{wid}/workflow-policy`.
- Règles explicites par dossier (une société) et formulaire : écriture contrôlée RC22, en-tête de facture/avoir, règlement. Les autres formulaires conservent le circuit historique. Une règle de facture n'est pas une validation complète de ses lignes ou échéances, et n'est pas une preuve de comptabilisation.
- Le circuit standard brouillon → soumis → contrôlé → approuvé demeure obligatoire. Le rôle contrôleur, la lecture complète et les actions `review`/`approve` du droit d'écriture sont vérifiés en plus des listes de personnes autorisées. Les créateurs, éditeurs et soumetteurs enregistrés dans l'historique de l'opération ne peuvent pas contrôler ou approuver celle-ci. Le contrôle et l'approbation peuvent être imposés à deux personnes distinctes (défaut de l'écran : activé). Une validation renforcée est une attribution d'approbateur, pas une troisième étape.
- Seuil MAD facultatif et inclusif : total des débits de l'écriture équilibrée ou montant du règlement. Le niveau renforcé remplace le niveau ordinaire au seuil ; pas de conversion de devise, pas de seuil TTC pour les factures à ce stade. Une règle ne crée jamais de droits supplémentaires. Aucun montant ni seuil métier MPI n'a été préconfiguré.
- Révisions concurrentes : version attendue obligatoire, configuration sous verrou du dossier, versions historiques non modifiables par l'API, motif obligatoire, acteur et empreinte de la version dans le journal d'administration. Changer une règle en présence d'opérations soumises/contrôlées est interdit. Revenir au brouillon par le circuit existant si nécessaire. Au moment de l'approbation, le contrôle antérieur doit être prouvé et le contrôleur encore habilité ; la révocation active bloque. La réattribution des droits reste un acte administratif à tracer. Le pilote ne propose pas encore de délégation ou de remplacement à date.
- Tous les changements du registre canonique passent par le contrôle commun `commit_workspace`, y compris les routes de pièces et le journal contrôlé, les modifications génériques et les écritures filtrées prises en charge. La tâche collaborative, le coffre et les reçus de synchronisation conservent leurs propres règles. Le nouveau module ne les remplace pas.

## Base et sécurité

Nouvelle table physique pilote `pilot_workflow_policies` (clé primaire dossier/version, FK dossier, acteur et version de dossier). Le pilote compte 19 tables contre 18 ; le normalisé reste inchangé à 145 tables/713 FK selon inventaire statique RC30.1. Les tables des deux modèles ne sont pas additionnées pour annoncer une couverture fonctionnelle. DDL compilé `database/pilot_schema_RC302.sql` pour base de recette vide. L'ancien `pilot_schema_RC12.sql` reste historique. La recette RC14, la copie exacte, les grants et la restauration sont adaptés au nouveau modèle. Les droits de modification/suppression de l'historique workflow sont retirés au rôle PostgreSQL de recette. Les contrôles applicatifs et la restauration comparent la chaîne des versions au journal d'administration ; une disparition d'historique avec marqueurs présents entraîne un refus. Cela n'est pas une protection contre un administrateur de base capable de falsifier simultanément tous les journaux.

**Migration :** sur une copie SQLite antérieure intacte, le bootstrap additif crée la nouvelle table sans règle ; vérifier sauvegarde, intégrité, puis configurer. Une ancienne copie 18 tables n'est pas directement acceptée par le transfert exact RC14 : ouvrir une copie dans le pilote actualisé et contrôler avant transfert. Aucun changement de base réelle. Une base PostgreSQL existante n'est pas mise à niveau automatiquement ; le pilote PostgreSQL reste réservé aux bases de recette neuves explicitement autorisées. Les modèles normalisés et RLS ne sont pas fusionnés avec le pilote.

## Recette et installation locale

Depuis le projet extrait, suivre README et LISEZ_MOI_RC301.md pour les prérequis, création d'un administrateur et démarrage local. Ouvrir `/collaboration`, créer un dossier et affecter les membres, paramétrer les droits d'écriture et lecture, puis `/workflow-builder`. La version HTML autonome ne peut pas configurer un workflow partagé ; elle conserve les fonctions locales existantes. Les écrans serveur et l'API sont nécessaires au nouveau contrôle.

```bash
python -m tools.verify_release
python tests/test_workflow_builder_rc302.py
python tests/smoke_workflow_builder_rc302.py
python tools/recipe_postgres_rc301.py
# Sur machine de recette isolée disposant des prérequis RC30.1 :
python tools/recipe_postgres_rc301.py --execute --profile workflow --report ~/rc302-workflow.json
```

Le lanceur RC30.1 (nom conservé pour compatibilité) comporte désormais 11 profils dont `workflow`. Sa simulation ne valide pas PostgreSQL. Consulter `docs/TEST_RESULTS_RC302.json` et `docs/POSTGRES_STATUS_RC302.json` pour les résultats effectivement obtenus. Le contrôle RLS normalisé, le test de concurrence PostgreSQL, les délégations/absences, les seuils dans d'autres devises, les circuits à nombre d'étapes arbitraire, les formulaires non couverts et l'audit indépendant restent ouverts. Le test historique navigateur RC1 interrompu n'est pas considéré comme validé. Prochaine priorité RC30.3 : charge, sauvegardes et récupération, puis recette générale et réception.
