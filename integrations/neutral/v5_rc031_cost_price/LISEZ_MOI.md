# DIAVIFIN V5.0 RC03.1 — Coût de revient analytique

Le moteur `backend/normalized_cost_price.py` est une recette locale, en lecture seule, limitée à SQLite en mémoire, aux acteurs autorisés et aux sociétés CGNC en MAD. Il réutilise le comparateur RC02.9 pour contrôler les périodes, les écritures postées équilibrées, les comptes et les dimensions. Les périodes mensuelles doivent être contiguës, dans l'horizon du scénario. Aucun enregistrement ni droit n'est créé. Les écritures contrepassées ne sont pas traitées par ce comparateur.

## Paramétrage explicite

- `account_rules` : dictionnaire ID de compte de classe 6 vers `terrain`, `etudes`, `administratif`, `construction`, `vrd`, `indirect`, `financement`, `autre` ou `exclude`. Pas de règle implicite ni de doctrine d'incorporation automatique.
- `acquisitions` : dictionnaire ID de ligne de débit sélectionnée, avec catégorie, justification et liste d'IDs de contreparties autorisées. Seuls les comptes de classe 2 ou de famille 31 sont candidats ; un compte de tiers/TVA de classe 3 n'est pas assimilé à du stock. Les acquisitions ne sont admises que dans un journal d'achat avec une référence documentaire, une contrepartie créditrice explicite de classe 4/5 ou famille 34, et sans charge/produit ni transfert mixte. Les débits de contrepartie sont limités à la famille 34. Toutes les lignes de capital/stock de l'écriture doivent être sélectionnées. Un document également référencé par une autre écriture postée active bloque l'acquisition. La pièce physique et la substance économique ne sont pas vérifiées. Les autres mouvements de capital/stock et les charges associées à des mouvements capital/stock sont signalés pour revue, pas ajoutés au coût.
- `allocations` : ID de ligne retenue sans projet vers dictionnaire ID projet / poids positif exact. Une ligne déjà imputée à un projet ne peut être ventilée une seconde fois. Une ligne sans clé reste non affectée. La méthode du plus fort reste répartit les centimes (montants positifs et négatifs) sans perte ; égalités départagées par identifiant.
- `property_bases` : projet vers `m2` ou `unit`, via les programmes et biens validés existants, hors biens annulés. Les surfaces absentes/invalides bloquent le calcul au m². Les quantités prévues non concordantes et exclusions sont signalées ; le registre courant n'est pas un historique à la date d'arrêté.
- `unit_plans` : projet vers un plan manuel non certifié, base `unit`, `m2` ou `equivalent`, et liste d'unités `{key,label,weight}`. En base `unit` les poids valent 1. Pas de cumul entre plan manuel et registre immobilier pour un même projet.

Les coûts par projet, catégorie, ligne et unité sont calculés séparément des marchés, factures et règlements. Les données manquantes ne deviennent pas des zéros. Les empreintes SHA-256 sont des éléments de reproductibilité, non des signatures ni des preuves de validation métier. La méthode ne garantit pas la détection de tous les doublons économiques, ni la valorisation des stocks, amortissements, coûts financiers incorporables, charges indirectes, produits en cours ou soldes d'ouverture. La conformité des règles de sélection est à faire valider par la comptabilité.

## Fichiers et recette

- `00_DIAGNOSTIC_COUT_REVIENT_LECTURE_SEULE.sql` : diagnostic de préparation sur une branche de recette Neon, avec rôle autorisé. Aucun DDL/DML, aucun droit accordé. Résultats agrégés limités par les droits et RLS. Script non exécuté sur PostgreSQL dans cette livraison.
- `01_COUT_REVIENT_FICTIF.json` : résultat de la recette synthétique, pas de données réelles.
- Démo : depuis la racine du projet, `DIAVIFIN_RC031_FIXTURE_HTML=/tmp/cout_fictif.html python tests/test_normalized_cost_price_rc031.py`. Le rapport HTML est généré directement depuis le moteur de recette, sans import JSON ni écriture. Sans réseau, sans script.

Prochaines étapes : règles métier validées et versionnées, coûts à terminaison et marges, traitement des stocks/encours et contrepassations, authentification des fenêtres, recette physique PostgreSQL/Neon et migration réelle MPI. Le modèle SQL officiel est inchangé.
