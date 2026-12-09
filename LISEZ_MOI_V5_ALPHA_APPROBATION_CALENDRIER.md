# DIAVIFIN V5.0 Alpha — approbation des référentiels comptables et calendrier

**NO-GO.** Ce lot est exclusivement une recette synthétique Cloud4. Il ne valide pas le CGNC officiel, ne crée aucune écriture ni clôture et ne doit pas être exécuté sur la base de production Neon. Les 49 fichiers SQL historiques restent inchangés. Nouveau lot dans `integrations/neutral/v5_accounting_approval/01_INSTALL_RECETTE.sql`, à installer uniquement sur une base Cloud4 neuve, après les lots précédents et avant les fixtures. L'orchestrateur `cloud-journal` réalise cet ordre.

## Circuit de validation
- L'analyste crée un compte inactif ou un journal en brouillon via le service précédent. Le responsable habilité par une connexion individuelle `cloud4.login_scope`, membre actif de la société en rôle reviewer, inspecte le brouillon puis approuve son identifiant et sa version exacte. Le rôle SQL de recette `diavifin_v5_acctreview_operator` ne reçoit pas de droits directs sur les tables. Les contrôles sont côté SQL et le créateur ne peut pas approuver son propre brouillon, même s'il détient les deux rôles.
- Compte : parent explicite déjà actif et validé, même société, même classe et préfixe strict, nature/sens dans le contrat. Journal : code et type autorisés. Refus des références déjà utilisées dans les lignes ou écritures comptables, des brouillons importés, supprimés ou non manuels. Les contrôles restent structurels : ils ne constituent pas une validation réglementaire du plan comptable.
- L'approbation change seulement le statut, l'activation du compte et les métadonnées automatiques de version/audit. L'acteur est le reviewer. Le journal d'audit conserve les anciennes et nouvelles valeurs. Pas de motif d'approbation spécifique persistant ni de réouverture/désactivation dans ce lot. En cas de conflit ou d'incertitude réseau, inspecter avant tout retry; aucun retry automatique.

## Calendrier
- Une nouvelle période d'exercice est créée par un reviewer, pour une société autorisée. Dates inclusives entre 1900 et 2199, durée de 1 à 366 jours. La création refuse un libellé déjà utilisé ou toute intersection avec un exercice existant, même clôturé. Les tranches mensuelles sont générées avec début et fin partiels si nécessaire, sans trou ni chevauchement. Le tout (exercice et mois) est atomique et audité. Les périodes sont ouvertes; ce n'est pas un arrêté comptable ni une règle réglementaire de durée. Pas de modification ou clôture des calendriers existants. L'aperçu hors connexion ne prouve pas l'absence de conflit dans la base.
- Relecture effective de l'exercice et des périodes en SQL, comparée au plan attendu. Le client contrôle de nouveau les résultats avant commit. Les services existants de recette partagent le verrou par société. Les accès administratifs directs hors service ne font pas partie de cette garantie.

## Commandes
Adapter uniquement les IDs/version de la recette isolée; les exemples ne sont pas des données réelles. Connexion individuelle de reviewer configurée par l'administrateur de recette, jamais de secret dans GitHub.

```sh
python -m backend.normalized_accounting_approval --recipe-only plan-calendar --input integrations/neutral/v5_accounting_approval/04_CALENDAR.example.json
python -m backend.normalized_accounting_approval --recipe-only inspect --input integrations/neutral/v5_accounting_approval/02_INSPECT.example.json
python -m backend.normalized_accounting_approval --recipe-only approve --input integrations/neutral/v5_accounting_approval/03_APPROVE.example.json
python -m backend.normalized_accounting_approval --recipe-only calendar --input integrations/neutral/v5_accounting_approval/04_CALENDAR.example.json
python tests/test_normalized_accounting_approval_v5alpha.py
python -m tools.recipe_postgres_rc301 --execute --profile cloud-journal
```

La dernière commande est la recette PostgreSQL physique isolée avec Docker local, incluant la séparation des rôles, la concurrence, la création des périodes, la relecture, l'audit et le rollback d'une erreur injectée sur la deuxième période. Les tests locaux ne prouvent pas ces résultats physiques. Aucun raccordement HTTP ou frontend; l'autorisation de production, la certification CGNC et la migration restent bloquantes.
