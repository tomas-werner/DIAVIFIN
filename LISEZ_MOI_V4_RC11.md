# DIAVIFIN V4.0 RC11 — Préparation de migration relationnelle

## Objet et limites

Le registre pilote de 19 tables reste l'unique source opérationnelle. La cible relationnelle de recette (150 tables déclarées) n'est ni un deuxième registre d'écriture ni un système de production. Aucune migration DDL nouvelle, aucun changement de configuration privée, aucun transfert des habilitations ou des validations. Le passage en production reste interdit.

## Nouveautés

- La projection combinée ajoute `operations.fixed_asset` et `operations.asset_movement`, réutilisant les relations de comptes, fournisseurs, projets, centres de coûts, actifs et périodes. Les champs et montants sont contrôlés, les références sont résolues par identifiants source, et les enregistrements cibles sont brouillons. La reprise est limitée au périmètre d'immobilisations amortissables documentées du registre existant. Les mouvements ne calculent pas une VNC réelle et ne créent pas d'écriture de dotation ou de cession.
- `migration_readback.py` relit 28 tables du périmètre métier et référentiels (y compris les tables vides), avant le commit puis à la relecture opérateur. Contrôle les identités cibles, champs mappés, références facultatives nulles, soldes de balance et montants de facture générés, statuts et champs documentaires/d'approbation laissés vides. Les contrôles existants des axes analytiques, budgets et journal approuvé sont conservés séparément. Le périmètre est une seule société dans une cible dédiée.
- L'écran Projection relationnelle PostgreSQL (contrôleur uniquement) expose les nombres d'actifs et de mouvements projetables ainsi que les reçus `imports.batch` hors projection. Ces reçus ne doivent pas être confondus avec les anciens lots dans `state.imports`. Le compte des exclusions ne constitue pas un transfert de l'historique.
- Le journal approuvé est toujours conservé dans `ledger_projection`, sans créer d'écriture officielle dans `accounting.journal_entry`.

## Scénario local exécuté

Import Sage fictif, tiers, factures, règlements, relevé, deux actifs puis un mouvement. Les 44 enregistrements initiaux contiennent 28 candidats avant approbation du journal, cinq reçus non transférés, trois écritures et six lignes brouillons, et deux journaux non utilisés par des écritures approuvées. Après approbation du journal et imports des actifs : 50 enregistrements actifs, 43 candidats dont 3 écritures et 6 lignes du journal, 34 lignes des tables métiers, et 7 reçus hors transfert. Dans le modèle SQLite de recette, 548 valeurs ont été comparées sur les 34 lignes métier ; les montants, références, identités et soldes altérés sont refusés. Cette recette vérifie les transactions et comparaisons locales, pas les contraintes/triggers PostgreSQL réels.

## Exécution

1. Sauvegarder le projet, conserver les clés et le `.env` existants. Installer les dépendances existantes si nécessaire. Démarrer avec les lanceurs RC9/RC10.
2. Ouvrir un dossier fictif comme contrôleur et le module **Projection relationnelle PostgreSQL**. Lancer le contrôle commun. Examiner les lignes hors périmètre et les références. Ne pas traiter les brouillons, documents, approbations ou reçus exclus comme des données perdues : ils restent dans le pilote.
3. Exécuter `python tests/test_migration_v4rc11.py` dans l'environnement de développement. Le script construit ses propres données fictives et une cible SQLite de test.
4. Sur une machine équipée de Docker local, du client PostgreSQL et des dépendances de recette, utiliser `python tools/recipe_postgres_rc301.py --profile v4-migration --execute`. Le workflow GitHub existant `DIAVIFIN isolated PostgreSQL 16 recipe (Cloud8)` couvre automatiquement les 51 profils en sept lots. Le nouveau profil crée une base isolée `diavifin_test_rc301_v4_migration` et vérifie aussi `database/RC_V4_RC11_migration_audit.sql`. Ne jamais diriger cette recette vers une base Neon de travail.
5. Avant toute bascule : transférer ou conserver de façon auditée les reçus, brouillons, documents, statuts, utilisateurs, historique et modules encore exclus ; réconcilier la migration de toutes les sociétés ; tester PostgreSQL réel, sauvegarde/restauration et écritures transactionnelles normalisées ; valider le gel des écritures et le plan de retour arrière. Aucune bascule n'est réalisée ici.

Le modèle `.env` RC10 reste compatible. Aucun identifiant réel ne figure dans l'archive.
