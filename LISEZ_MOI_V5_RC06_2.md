# DIAVIFIN V5.0 RC06.2 — Préparation des transformations et des identifiants

**NO-GO production.** Lot hors ligne, sans modification du registre source, de PostgreSQL, de Neon, du schéma SQL, des routes HTTP ou des moteurs historiques. Le registre pilote reste la source de vérité. Aucun identifiant SQL définitif n'est attribué et aucune donnée n'est réellement migrée.

## Livrables

- `tools/v5_rc062_transfer.py` : commandes `prepare` et `verify`, sans accès à une cible SQL. Elles réutilisent `unified_projection.prepare`, `migration_readback.mapped_rows` et la cartographie RC06.1.
- `docs/v5_rc06_2/PLAN_TRANSFERT_FICTIF.json` : exemple intégral de plan sur trois dossiers synthétiques, pas de données MPI. Il ne peut pas être exécuté comme SQL.
- `docs/v5_rc06_2/DIAGNOSTIC_TRANSFERT_FICTIF.html` : résumé des contrôles et des dispositions, consultable sans serveur.
- `tests/test_transfer_plan_rc062.py` et `docs/v5_rc06_2/RECETTE_LOCALE.json` : vérifications et neuf régressions historiques sélectionnées.

## Contrat de transformation

1. Vérifier la copie figée du registre avec les contrôles historiques : structure exacte, cohérence du registre et de ses révisions, inventaire des identités/documents et empreintes des 18 tables hors sessions. Les sessions seront révoquées lors d'une restauration, jamais rejouées.
2. Préparer chaque dossier séparément. Une clé logique SHA-256 de la version du contrat, du dossier, de la révision, de la table cible et de l'identifiant source sépare les identités homonymes. Elle n'est pas une clé SQL, ni une signature d'autorisation, ni un identifiant inter-révisions. Le champ `target_id` reste nul. Pour les deux tables de projection du journal, les clés sources des entrées/lignes restent distinctes des futurs identifiants de référentiels.
3. Les valeurs préparées sont typées : décimaux en texte exact, entiers en texte, dates ISO, booléens, null, chaînes (zéros initiaux), objets et tableaux. Aucun calcul monétaire n'est converti automatiquement en flottant. Les montants générés (HT, TVA, TTC, clôture de balance) sont vérifiés sur les valeurs sources. Le contrôle indépendant du journal ne porte que sur le sous-ensemble approuvé, sans écriture officielle. Les états sources déséquilibrés ne sont pas corrigés artificiellement.
4. Vérifier les références existantes et leur type déclaré, y compris les axes analytiques ajoutés après l'insertion de base et le lien de société du journal via sa portée. Le graphe générique en mémoire SQLite vérifie les FK composites dossier/révision/table/clé logique, la présence des parents et les doublons. Il ne reproduit pas le schéma PostgreSQL. Le front des dépendances signale les cycles ou dépendances bloquées ; il ne constitue pas un ordre d'insertion physique. Les références globales, l'organisation, les liaisons de snapshot du journal, les valeurs par défaut et les contraintes SQL effectives restent à traiter ou à vérifier.
5. Classer chaque occurrence de champ réellement présente dans les données : `exact_value`, `exact_normalization`, `reference_prepared`, `empty_source`, `changed_preserve_original`, `retained_unmapped_field`, `retained_unprojected_row`, `retained_blocked_workspace`. Une valeur modifiée, non projetée ou personnalisée demeure dans le registre source ; le plan n'est pas une copie de toutes les valeurs. Les sections de personnalisation, vues, workflow et historique restent dans le pilote et sont référencées par empreinte, pas transférées. Les champs absents du JSON ne sont pas comptés comme des occurrences et leur caractère obligatoire sur la cible n'est pas certifié par ce plan.
6. Toute ligne est classée dans un candidat à la projection ou un parcours de conservation. Un dossier bloqué ne produit aucune transformation partielle. Les brouillons et lignes de journal non approuvées, les archives et les neuf parcours spécifiques restent hors transfert automatique. Le statut de validation officiel n'est pas transféré ; les transformations historiques gardent leurs protections.
7. Recalculer le plan à partir de la même copie figée et comparer son contenu intégralement. L'empreinte SHA-256 seule ne permet pas d'accepter un plan falsifié et réhaché. Les plans ne sont pas un format d'import accepté par l'application. RC06.4 devra refaire la préparation depuis la source et vérifier les identifiants SQL réellement attribués, les valeurs lues et les transactions.

## Commandes de recette privée

Depuis la racine du projet et dans un environnement de recette isolé, avec les dépendances installées :

```bash
python tests/test_transfer_plan_rc062.py
python -m tools.v5_rc062_transfer prepare \
  --source /CHEMIN/PRIVE/frozen.sqlite3 \
  --plan /CHEMIN/PRIVE/plan.json \
  --offline-copy --confidential-plan
python -m tools.v5_rc062_transfer verify \
  --source /CHEMIN/PRIVE/frozen.sqlite3 \
  --plan /CHEMIN/PRIVE/plan.json \
  --offline-copy --confidential-plan
```

Utiliser uniquement une copie autorisée et figée, jamais la base active. Ne pas utiliser une base avec WAL/journal non vide. Répertoires privés 0700, fichiers 0600 sous Linux (ACL équivalentes sous Windows), volume chiffré et clés historiques disponibles si le dossier contient des pièces/MFA chiffrées. Le plan JSON contient des valeurs métier et identifiants confidentiels en clair ; ne jamais le publier, l'ajouter à Git ou le déposer sur Neon. Le programme exige les deux options explicites, refuse les chemins liés et l'écrasement, n'affiche pas les exceptions contenant des valeurs, et ne charge pas de cible PostgreSQL. Le code de retour de `prepare` est 0 lorsque tous les dossiers ont un plan préparé (sans certifier les dépendances ni la migration), 2 si un ou plusieurs dossiers sont bloqués avec rapport, 1 en cas d'échec. `verify` renvoie 0 si le contenu correspond exactement au plan reconstruit, y compris ses blocages, 1 sinon. Aucune de ces sorties ne vaut autorisation de bascule.

## Résultats sur données exclusivement fictives

- Trois dossiers : 2 préparés, 1 vide bloqué ; 58 lignes recensées, 50 candidates, 5 non projetées et 3 écritures/lignes exclues du journal ; aucune écrite sur une cible normalisée.
- 383 occurrences de champs : 216 exactes, 45 normalisations exactes, 36 références préparées, 15 vides, 22 valeurs changées à conserver, 7 champs non mappés et 42 champs de lignes non projetées. 84 références dans le graphe, aucun blocage cyclique dans ce jeu ; ceci ne lève pas les 8 groupes cycliques statiques de RC06.1.
- Une écriture approuvée (3 lignes) : débit et crédit 1 200 DH chacun, vérifiés contre la source ; les brouillons restent exclus. Contrôle sur 11 lignes monétaires de ce jeu, plus 13 dans le jeu d'import et 8 dans le jeu commercial. Les essais complémentaires couvrent les chèques, la balance, les affectations, l'immobilier, la gouvernance et les risques (83 candidates / 189 références pour le jeu multisectoriel).
- 79 contrôles nouveaux, neuf scripts de non-régression sélectionnés réussis. Aucune exécution PostgreSQL ou Neon, aucune recette UI nouvelle. Les chiffres concernent les jeux de test, non les données réelles ni la couverture exhaustive des 115 formulaires à l'exécution.

## Suite de la phase RC06

RC06.3 : neuf parcours spécifiques et conservation des identités, preuves, documents et rapports. RC06.4 : recette PostgreSQL isolée, correspondance réelle des ID, contrôles des contraintes et RLS, readback exact et rollback. RC06.5 : sauvegarde/restauration, gel, delta et décision de bascule. La sauvegarde chiffrée vérifiée du registre et les validations métier restent obligatoires. Aucune migration ni modification du kit SQL cumulatif à cette étape.
