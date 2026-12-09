# DIAVIFIN V5.0 Alpha — CAF et financement documenté (lot 14)

**NO-GO production.** Extension de recette synthétique, moteur général CGNC indicatif. Aucun état réglementaire, aucun calcul légal des dividendes, aucune écriture ni publication. Le build applicatif principal demeure 4.0-rc22. Le frontend, les routes HTTP, GitHub et Neon ne sont pas modifiés.

## Architecture et relations SQL

Une nouvelle fonction `cloud4.funding_source(company_id, fiscal_year_id)` et un rôle de lecture `diavifin_v5_funding_reader`, sans login ni accès direct aux tables. Aucune nouvelle table ou clé étrangère. La fonction utilise le rôle métier et le périmètre société de `cloud4.actor`, le verrou de société et le calendrier fermé. La source exige une clôture annuelle approuvée `cloud4.closing_request` / `cloud4.closing_decision` et un solde du résultat approuvé `cloud4.result_request` / `cloud4.result_decision`, associé à une écriture postée. La source restitue l'instantané du grand livre **avant solde des comptes 6/7**, sa version de mapping et les plans d'affectation approuvés pendant l'exercice. L'accès n'est accordé qu'au rôle de recette dédié ; le backend exige un login individuel non privilégié et une base synthétique autorisée. Les IDs sociétés/exercices et l'empreinte SHA-256 permettent de retrouver les sources, mais ne constituent pas une publication officielle ni une signature.

## CAF et autofinancement

Le module `backend.normalized_funding` reconstruit le Bilan/CPC/ESG à partir du plan de clôture via `normalized_result.check_plan` et `normalized_statements.build`, contrôle les montants au centime, puis calcule :

- résultat net + dotations d'exploitation, financières et non courantes éligibles - reprises correspondantes éligibles - produits de cession d'immobilisations + valeurs nettes d'amortissement des immobilisations cédées = CAF ;
- CAF - distributions de bénéfices de l'exercice (concernant des résultats antérieurs) = autofinancement.

Les dotations et reprises des actifs/passifs circulants et de trésorerie sont exclues des retraitements ; les reprises sur subventions d'investissement éligibles sont classées en reprises non courantes. Les préfixes 619/639/659, 719/739/759, 651/751 identifient les candidats dans le plan général : **chaque compte candidat utilisé exige une classification explicite et une preuve**, pas un taux ou un mapping automatique. `eligible`, `excluded_circulating`, `other` (ex. transfert de charges), `disposal_nbv`, `disposal_proceeds`. Les comptes mixtes doivent être ventilés en amont et le plan réel revu ; ce lot ne sait pas séparer automatiquement deux natures dans le même compte. Les comptes non conventionnels ne sont pas détectés universellement. Montants nets négatifs des candidats refusés. Les règles de mapping historiques restent intactes. Référence méthodologique : présentation de l'ESG dans le CGNC (https://ckf.ma/fichier/WEB%20PDF%20COMPTABLE/code_general_de_la_normalisation_comptable.pdf) ; le plan sectoriel immobilier du ministère marocain des Finances (https://www.finances.gov.ma/Publication/depp/2022/Plan%20comptable%20du%20secteur%20Immobilier.pdf, p. 81) confirme les exclusions. Ces références ne remplacent pas la validation du référentiel général ou sectoriel applicable à l'entité.

Les distributions sont calculées uniquement depuis les lignes 4465 des affectations approuvées dans l'exercice et rapprochées exactement de l'instantané comptable (identité, compte, date, débit, crédit). Un crédit 4465 non rattaché à ce circuit bloque la CAF ; une attestation de complétude est exigée, même pour zéro. Les distributions historiques directes sans 4465 et les écritures non conventionnelles ne sont pas universellement détectables, donc elles doivent être recherchées lors de la revue. Les paiements bancaires des dividendes et la fiscalité ne sont pas assimilés aux distributions. Aucun taux légal par défaut.

## Tableau de financement analytique

Pour deux exercices complets consécutifs de la même société, avec classification comparative cohérente, l'outil reprend la variation du FRF, du BFG et de la TN depuis `normalized_statements.compare`. Il construit une liste de flux stables documentés : autofinancement (CAF diminuée des distributions, sans déduction une deuxième fois), produits des cessions, acquisitions d'immobilisations, apports et réductions de capital, subventions d'investissement, emprunts et remboursements. Pour chaque flux saisi, fournir l'ID d'une ligne comptable de l'exercice et une référence documentaire. La catégorie, le sens et le compte sont contrôlés, le montant vient du grand livre, et aucun ID ne peut être repris deux fois. Pas de calcul de flux bruts à partir de variations nettes ; les flux non monétaires doivent être examinés et documentés. Des cas tels que reclassements, opérations complexes, cessions partielles et autres flux stables ne sont pas tous couverts. Le solde des ressources/emplois est rapproché de la variation du FRF. Un écart résiduel est affiché et non comblé par une ligne d'ajustement artificielle. Un écart nul **ne prouve pas** l'exhaustivité, la bonne classification, ni le raccord exact des ouvertures historiques. Le résultat reste un brouillon ; ce n'est pas un tableau réglementaire ni un tableau de flux de trésorerie.

## Recette uniquement

Préconditions : base de test locale PostgreSQL >=15 `diavifin_test_normalized_cloud4` (ou suffixe autorisé), tous les lots Cloud4 jusqu'à l'affectation du résultat. Exécuter `01_INSTALL_RECETTE.sql` après les migrations précédentes. Ce script transactionnel n'est pas rejouable et ne doit pas être appliqué à une branche pilote/production Neon. Les identifiants des exemples JSON sont fictifs ; fournir les identifiants de recette réels et une classification vérifiée.

```sh
python tests/test_normalized_funding_v5alpha.py
python -m tools.recipe_postgres_rc301 --execute --profile cloud-journal
python -m backend.normalized_funding --recipe-only --input integrations/neutral/v5_funding/02_CAF.example.json
```

La première commande teste le contrat Python, les calculs, les contrôles d'identité et les marqueurs SQL, pas un serveur PostgreSQL. La seconde installe les lots sur une base jetable, reprend la société synthétique du test résultat précédent et tente une lecture annuelle autorisée ainsi que deux refus (société et exercice ouvert). La troisième exige une connexion de recette individuelle. L'exemple `03_FINANCEMENT.example.json` montre le format de la comparaison. Les fichiers de résultat fictif sont générés par les tests.

## Limites et étapes suivantes

- Un exercice sans demande de solde du résultat approuvée (par exemple résultat nul sans aucun mouvement de résultat, import historique, clôture manuelle) est refusé. Pas de génération en cours d'exercice dans ce lot ; pas de devises ou de classification multiple d'un même compte. La revue des preuves n'est pas automatisée.
- Pas d'ETIC réglementaire, pas de registre des immobilisations ou échéanciers complets, pas de stockage durable des classifications CAF et preuves, ni workflow de publication. Les informations de revue sont transmises en JSON et liées par empreinte. Les référentiels versionnés et le workflow de validation des états restent à finaliser.
- Les tests locaux ne prouvent ni la validité physique du SQL, ni la sécurité en production. La recette physique est à exécuter. Prochain lot : annexes ETIC et rapprochements des flux documentés, puis publication versionnée des états, raccordement frontend et modules financiers, tests PostgreSQL/Neon et migration contrôlée.
