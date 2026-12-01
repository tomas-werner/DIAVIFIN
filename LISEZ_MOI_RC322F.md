# DIAVIFIN V3.0 — RC32.2F | Référentiels et continuité multisectorielle

**Recette locale ciblée — NO-GO production.** Registre pilote maître. Aucun DDL ajouté ni modifié.

## Périmètre

- `backend/accounting_reference.py` empêche le retour implicite au CGNC général quand le dernier profil documenté d'un exercice antérieur est non général (y compris modèle simplifié et PCSI). Les périodes sans couverture dans un exercice déjà documenté sont également bloquées. Le socle historique CGNC implicite reste disponible pour les dossiers sans profil ou dont le dernier profil applicable est CGNC général. Ce choix de politique est conservateur et ne déduit pas le référentiel légal du secteur ou de la forme juridique.
- `backend/framework_readiness.py` calcule les intervalles de couverture par exercice, en tenant compte de la version la plus récente à chaque intervalle ; un exercice à plusieurs versions n'est pas assimilé à un modèle annuel unique. Les compteurs décrivent le plan actuel (y compris mappings modifiés, comptes disparus et mouvementables non affectés), pas les seuls comptes d'une balance.
- Le service `POST /api/collab/workspaces/{wid}/accounting-reference/carryover-preview` prépare une reprise du dernier profil annuel applicable vers un exercice ultérieur ouvert, non chevauchant et non encore documenté. Révision, accès intégral, rôle contrôleur et permissions de configuration/imports obligatoires. Aucune mutation : les affectations exactes et inchangées sont proposées, les autres exclues ; les règles fiscales ne sont jamais reconduites. Les dates et une nouvelle source documentaire doivent être revues, puis le profil enregistré via le service existant. Les limites de dates PCSI du catalogue restent contrôlées.
- `frontend/accounting_reference.html` : tableaux de couverture annuelle et périodique, commande de reprise vers l'exercice choisi, retour utilisateur sur les exclusions et règles non reprises. Le test navigateur a révélé un débordement à 390 px après enregistrement, corrigé par une grille à largeur minimale nulle et la coupure des longues empreintes.

## Recette

Décompresser dans un nouveau dossier et utiliser une base synthétique, jamais une base réelle.

```sh
python -m tools.verify_release
python tests/test_framework_readiness_rc322f.py
python tests/smoke_framework_readiness_rc322f.py
python -m tools.reception_v3
python -m tools.recipe_postgres_rc301 --execute --profile framework-readiness
```

Pour la version MPI ajouter `--private` à verify_release et `--private-mpi` à reception_v3. Garder cette version privée. Les 14 contrôles ciblés réussis comprennent 11 scripts serveur, 2 parcours Chromium et 1 audit statique. Voir `docs/TEST_RESULTS_RC322F.json`. Aucune branche de ces tests locaux n'a signalé de SKIP. Le lanceur PostgreSQL n'a pu démarrer aucun des 31 profils (Docker, psql et psycopg absents). Voir `docs/POSTGRES_STATUS_RC322F.json`.

## Limites

Le catalogue de 17 profils reste inchangé : 4 compatibles avec le moteur analytique commun, 13 documentaires uniquement. Aucun plan officiel, taux fiscal, moteur sectoriel, certification de conformité ou migration de plan historique n'est ajouté par ce lot. Le retour à un modèle général doit être documenté explicitement ; il reste à vérifier les conséquences réglementaires du changement de référentiel et son rapprochement avec les écritures déjà approuvées. La reprise ne transfère ni écritures, ni soldes, ni pièces ; elle n'est pas un renouvellement automatique du profil. Les contrôles existants s'appliquent dans les moteurs appelant le garde de référentiel, pas à tous les imports historiques ni aux états déjà produits. Les 16 écarts de réception restent ouverts. PostgreSQL normalisé reste une cible de projection, non la source maître. Prochaine priorité proposée : RC32.3, fiscalité documentaire et contrôles IS, puis reprise des réserves comptables et validation réglementaire spécialisée.
