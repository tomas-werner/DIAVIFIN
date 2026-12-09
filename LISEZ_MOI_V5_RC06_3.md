# DIAVIFIN V5.0 RC06.3 — Parcours spécifiques et conservation

**NO-GO production.** Diagnostic hors ligne sur une copie SQLite figée et privée. Aucun accès à Neon, aucune écriture PostgreSQL, aucune activation de source comptable, aucun rejeu d'approbation, aucun transfert d'identifiants d'authentification, de fichiers ou d'ACL. Les parcours historiques sont réutilisés et restent protégés. Le registre pilote reste la source de vérité.

## Périmètre

| Formulaire | Traitement RC06.3 | Limite |
|---|---|---|
| `reference.exchange_rate` | Sélection, validation, dédoublonnage des origines | Publication globale non autorisée |
| `reference.economic_observation` | Sélection, validation, dédoublonnage des origines | Publication globale non autorisée |
| `workflow.work_log` | Correspondance explicite et injective des identités | Pas de migration des comptes ou droits |
| `documents.document` | Rapprochement des métadonnées et du coffre, exclusion des documents restreints | Pas de transfert des octets, clés ou ACL |
| `workflow.review_event` | Contrôle des transitions natives et des acteurs | Pas de rejeu de validation |
| `sector.intercompany_transaction` | Correspondance explicite des sociétés | Pas d'élimination ni écriture intersociété |
| `reporting.report_snapshot` | Contrôle des rapports archivés et de leur révision d'origine | Pas de publication des états |
| `accounting.analysis_basis` | Contrôle des bases candidates; conservation des sélections actives non transférables | Pas d'activation comptable |
| `treasury.reconciliation` | Contrôle du parcours bancaire, sélection de l'ensemble des affectations admissibles ou aucune | Recette PostgreSQL physique restante |

Chaque ligne reçoit une disposition : `candidate_rehearsal_only`, `active_preserve`, `archived_preserve` ou `base_blocked_preserve`. Toutes les lignes d'origine restent conservées, y compris les candidates. Les 18 tables persistantes du registre sont inventoriées et leurs empreintes comparées à RC06.2; les sessions sont à révoquer lors d'une restauration. Cet inventaire n'est pas une preuve de sauvegarde restaurable. Le plan n'est pas un script de transfert.

## Recette reproductible (données fictives)

Depuis la racine, dépendances locales déjà installées :

```sh
python -m tools.verify_release
python tests/test_special_paths_rc063.py
```

Le test crée ses propres dossiers SQLite temporaires. Il produit un jeu figé avec deux reçus de rapports et, séparément, un assemblage synthétique en mémoire pour exercer les neuf parcours. L'assemblage ne représente pas une source SQLite intégralement vérifiée. Les autres tests historiques sont listés dans `docs/v5_rc06_3/RECETTE_LOCALE.json`.

## Diagnostic privé d'une copie de recette

Utiliser une copie autonome figée, sans WAL/journal non vide, en mode 0600, dans un répertoire privé 0700. Les clés historiques de coffre et de sauvegarde doivent rester dans leurs emplacements sécurisés et ne doivent pas être régénérées. Ne jamais utiliser la base active. Les liaisons d'identités, de fichiers et de sociétés doivent être établies et validées séparément à partir des preuves natives. Sans fichier de liaisons, aucune correspondance implicite n'est créée pour les quatre parcours qui en ont besoin.

```sh
python -m tools.v5_rc063_special prepare --offline-copy --confidential-plan \
  --source /chemin/prive/source.sqlite3 --plan /chemin/prive/plan-rc063.json
python -m tools.v5_rc063_special verify --offline-copy --confidential-plan \
  --source /chemin/prive/source.sqlite3 --plan /chemin/prive/plan-rc063.json
```

Option `--bindings /chemin/prive/liaisons.json` pour les deux commandes. Le fichier doit contenir `source_sha256`, `workspaces` et `intercompany`; chaque liaison doit satisfaire les contrats historiques de `backend/identity_migration.py`, `document_migration.py`, `review_migration.py`, `intercompany_migration.py`. Les empreintes de source et de liaison sont contrôlées, et la vérification reconstruit le plan à partir de la source. Une empreinte recalculée seule n'autorise rien. Ce contrôle ne constitue ni une signature ni une preuve d'approbation humaine. Ne pas transmettre les plans privés par messagerie ou les publier dans un dépôt.

Codes CLI : `0` = préparation sans ligne non candidate (ou vérification réussie), `2` = préparation avec éléments à conserver hors candidature ou dossier bloqué, `1` = erreur/contrôle bloquant. Aucun code n'autorise la migration ou la production. Le diagnostic refuse d'écraser un plan existant.

## Étape suivante

RC06.4 : recette PostgreSQL isolée, mise en correspondance des identifiants cibles, contrôle des soldes et réconciliation des lignes, test des refus/transactions/rollback. RC06.5 : sauvegarde restaurable et préparation de la bascule. Les contrôles physiques de RLS, de lettrage, de rapprochement et les validations des neuf parcours restent ouverts tant qu'ils ne sont pas réalisés sur PostgreSQL. Aucun nouveau DDL n'est livré par RC06.3.
