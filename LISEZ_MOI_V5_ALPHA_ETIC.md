# DIAVIFIN V5.0 Alpha — ETIC et annexes comptables (lot 16)

**NO-GO production.** Dossier analytique indicatif du modèle général CGNC, en MAD, sur un exercice clos. Le lot ne produit pas une ETIC réglementaire complète, ne publie aucun état, ne crée aucune écriture et ne modifie pas les données sources. Le frontend et le serveur HTTP restent au build principal 4.0-rc22. GitHub et Neon ne sont pas modifiés.

## Architecture et relations

Une nouvelle fonction `cloud4.etic_source(bigint,bigint,bigint[],bigint[])` et un rôle `diavifin_v5_etic_reader` (NOLOGIN, sans accès direct aux tables). Aucune nouvelle table ou clé étrangère. La fonction s'appuie sur le périmètre société de `cloud4.actor`, le verrou de société, et la source archivée `cloud4.funding_source` du lot précédent. L'instantané utilisé est celui du plan de solde du résultat approuvé **avant le solde des comptes 6/7**, attaché à la clôture annuelle approuvée. Le moteur vérifie l'exercice, les montants au centime, le grand livre, les comptes et les correspondances existantes.

Les pièces sont sélectionnées par leurs ID dans `documents.document` : même société, non supprimées et empreinte SHA-256 renseignée. Seuls ID, société, empreinte déclarée et date d'émission sont renvoyés ; aucun contenu, chemin Cloudinary ou clé de stockage. La fonction lit aussi les garanties **expressément sélectionnées** dans `treasury.guarantee`, avec leur pièce source (`source_document_id`), leur version de ligne et leur montant exact. Elles doivent être validées, en MAD, non supprimées, datées et en cours à la date de clôture. Le registre est actuel, pas un instantané historique : l'existence passée et le contenu des documents ne sont pas certifiés. Les autres engagements sont déclarés dans le dossier JSON, avec références de pièces et sens. Ils ne sont jamais additionnés automatiquement aux garanties : chevauchements et exhaustivité restent à contrôler.

Les structures `operations.fixed_asset`, `operations.asset_movement`, `treasury.financing`, `treasury.debt_schedule`, `operations.party` et le lettrage restent disponibles pour un futur rapprochement détaillé. **Ce lot ne les interroge pas pour établir les mouvements, les échéances ou les valeurs d'actifs.** Il ne crée pas de deuxième registre de ces éléments.

## Dossier ETIC indicatif

Le module `backend.normalized_etic` restitue l'ouverture, les mouvements bruts et la clôture par compte à partir de la balance annuelle archivée. Le classement par préfixe du plan général est indicatif et nécessite validation du plan de la société. Les familles prises en charge :

| Famille indicative | Préfixes | Ventilation documentaire |
|---|---|---|
| Immobilisations | 21 à 27 | acquisitions, transferts entrants/sortants, sorties, autres entrées/sorties |
| Amortissements | 28 | dotations, sorties, autres entrées/sorties |
| Provisions | 15, 29, 39, 45, 49, 59 | dotations, reprises, autres entrées/sorties |
| Créances | 34 | échues, à moins d'un an (ou un an), à plus d'un an, échéance inconnue |
| Dettes | 14, 44 | mêmes tranches |

Chaque déclaration est reliée à l'ID du compte, à sa règle de mapping et à une pièce de la société. Les mouvements déclarés ne sont pas inférés à partir du seul solde. Pour les tableaux de mouvements, ouverture + entrées − sorties = clôture ; les deux totaux bruts déclarés sont comparés séparément aux débits/crédits comptables dans le sens approprié. Un solde exact ne suffit donc pas en cas de mouvements bruts discordants. Pour les échéances, la somme déclarée est comparée au solde net du compte, avec une rubrique non ventilée explicite. Les signes inhabituels, déclarations absentes et écarts restent visibles, pas compensés artificiellement. Les créances/dettes ne sont pas reconstituées par pièce ou tiers dans ce lot ; la compensation interne au compte et le détail des échéances doivent être revus. Les comptes non compris dans les familles sont listés séparément. Une section sans compte source ne signifie pas « néant certifié ».

Notes documentaires : méthodes comptables, dérogations, changements de méthodes, événements postérieurs, autres informations significatives. Une déclaration « non applicable » exige également un texte justificatif et une pièce. L'absence de note reste un manque. Les autres engagements sont saisis en MAD avec référence unique (contrôle sans casse), nature, sens, montant, description et pièce ; aucune garantie manuelle de même nature n'est acceptée dans cette liste. Le moteur ne détecte pas tous les doublons économiques ou les engagements omis. Les preuves et le rapport sont liés par empreintes SHA-256, qui ne constituent ni une signature ni une validation légale.

## Recette uniquement

Préconditions : base de test PostgreSQL >=15 `diavifin_test_normalized_cloud4` (ou suffixe autorisé), tous les lots jusqu'à CAF/financement. `01_INSTALL_RECETTE.sql` est transactionnel, non rejouable, et refuse les bases hors recette ; ne pas lancer sur une branche pilote ou production. Le rôle de lecture est à attribuer à un login individuel de recette non privilégié, avec périmètre métier existant. Les identifiants de `02_ETIC.example.json` sont fictifs ; `03_RESULTAT_FICTIF.json` est le résultat de la simulation locale et non une sortie de PostgreSQL.

```sh
python tests/test_normalized_etic_v5alpha.py
python -m tools.recipe_postgres_rc301 --execute --profile cloud-journal
python -m backend.normalized_etic --recipe-only --input integrations/neutral/v5_etic/02_ETIC.example.json
```

La première commande teste le contrat Python, les équations et contrôles statiques du SQL ; la seconde installe les lots dans un PostgreSQL jetable et tente les lectures autorisées et refus d'accès. La troisième exige la configuration individuelle de recette. Ne pas utiliser d'identifiants de production.

## Limites et prochaine étape

- Pas de rapprochement automatisé avec le registre d'immobilisations, les échéanciers de dette et les pièces de tiers ; pas de calcul de dépréciation, de provisions ou d'amortissement, pas de certification de l'exhaustivité.
- Pas de versions historiques du registre des garanties, pas d'accès au contenu ou recalcul d'empreinte des fichiers. Les documents sélectionnés et leurs identités sont contrôlés, pas leur vérité économique. Des pièces postérieures à la clôture peuvent justifier la revue : leurs dates restent visibles.
- Modèle général indicatif uniquement, pas de modèle sectoriel ou simplifié complet, pas de classification multi-devises, pas de formulaires réglementaires complets. Les correspondances et les comptes mixtes doivent être revus.
- Les déclarations sont encore des entrées JSON : pas de registre durable des annexes ni d'approbation/publication dans ce lot. Les tests locaux ne prouvent pas la validité physique du SQL ni la sécurité en production.
- Prochain lot : paquet versionné des états financiers et annexes, workflow de revue et publication interne, liens de provenance et blocage de la publication si une exigence n'est pas satisfaite. Puis raccordement des interfaces, modules financiers, Sage, recette PostgreSQL/Neon et migration contrôlée.
