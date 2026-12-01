# DIAVIFIN V2.0 RC21 — Extension relationnelle commerciale

Candidat de réception post-RC20, non autorisé pour la production. Reprise du ZIP RC20 vérifié. Le moteur collaboratif à 18 tables reste canonique ; pas de double écriture ni de bascule. Le socle métier reste à 132 tables (135 avec les trois tables techniques de projection). La couverture de la passerelle passe de 12 à 19 tables, soit 19/132 (14,4 %). Ce n'est pas le taux d'avancement du logiciel.

## Sept correspondances nouvelles

| Table | Fonction |
|---|---|
| treasury.cash_account | Caisse et devise |
| operations.invoice | Factures et avoirs ; facture d'origine insérée avant avoir |
| operations.invoice_line | Lignes, quantité, prix, remises, TVA, compte |
| operations.invoice_due | Échéances et montants |
| treasury.payment | Règlements, caisse/banque, références et dates |
| operations.payment_allocation | Affectation des règlements aux factures/échéances |
| operations.credit_allocation | Affectation des avoirs |

Les contrôles du cycle commercial RC16 sont rejoués avant préparation. Un cycle invalide, incomplet ou contenant une affectation non valide bloque le plan entier ; corriger dans le pilote plutôt que supprimer des lignes au transfert. Les pièces, paiements et affectations sont tous copiés en `draft`, avec statut d'origine et empreinte conservés dans `pilot_bridge.source_map`. Les dates doivent être dans leur exercice et, pour une facture ou un paiement, dans leur période. Le moteur applique la convention de précision RC16 (quatre décimales max) ; arrondi HT puis TVA à quatre décimales `ROUND_HALF_UP`, et relit les trois colonnes générées par PostgreSQL avant validation de la transaction. Le taux de TVA fourni est une donnée source, pas une validation fiscale. La devise de base est exigée pour la nouvelle partie commerciale ; taux de change égal à 1, pas de conversion. Les autres références non couvertes (contrat, projet, article, centre de coûts, document) et champs non vides restent dans le pilote et sont comptés au manifeste `omitted_nonempty_fields`, jamais remplacés par un identifiant inventé. Les approbations ne sont pas transférées. Les états de paiement déclarés restent des données, non une preuve bancaire.

## Utilisation

Prévisualiser : `python -m backend.normalized_bridge --source /chemin/prive/recette.sqlite3 --workspace ID_DOSSIER`. Aucun écrit dans la cible. Le diagnostic peut refuser un dossier qui n'a pas un référentiel société complet ou dont les pièces ne sont pas suffisamment documentées. L'option `--apply-synthetic` requiert une base PostgreSQL séparée, vide, nommée `diavifin_test_*`, le pilote psycopg, et `DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST=1`. Ne pas utiliser pour des données réelles ou une production. Pour le protocole RLS, recréer une nouvelle base de recette (le script RC13 est étendu à 19 tables ; ne pas le rejouer sur une projection déjà installée). Chaque table copiée est restreinte à la société affectée au compte SQL de consultation. La lecture API refuse les projections obsolètes et les dossiers restreints. Le registre est accessible depuis le portail serveur. Le HTML autonome ne donne pas accès à ce serveur.

## Recette PostgreSQL à exécuter sur la cible jetable

Installer les dépendances avec `python -m pip install -r backend/requirements-postgres.txt`. Configurer `PGHOST`, `PGPORT`, `PGUSER`, `PGPASSWORD`, `PGDATABASE`, `DIAVIFIN_TEST_DATABASE_URL` cohérents et l'accord explicite ci-dessus, sans déposer les secrets dans Git. `bash database/recipe_commercial_rc21.sh` installe le socle et les migrations RC12 sur une base jetable neuve, puis vérifie deux sociétés fictives, les sept nouvelles tables, les montants générés et les restrictions RLS. La CI a un job dédié. Ne pas relancer sur une base existante. PostgreSQL n'est pas disponible dans l'environnement de préparation ; le script n'a pas encore été exécuté. La fixture SQLite contrôle seulement la requête de lecture et l'isolation par prédicats explicites, pas les politiques PG ni la précision du type NUMERIC en base.

## Réception V2.0

Le dossier de réception RC20 et ses portes restent valables. Priorités : exécuter la recette PostgreSQL et tester la sauvegarde/restauration native ; couvrir les autres relations (immobilier, immobilisations, fiscalité, journaux, etc.) ; valider les états officiels CGNC et les fichiers MPI ; vérifier Power BI, audit indépendant et formation. Aucun fichier confidentiel, aucun compte ni clé de production n'est livré. La V2.0 demeure réservée à la mise en service autorisée.
