# Politique de numérotation des comptes — décision de conception V5.0

Date : 2026-12-11. Décision métier révisée et confirmée : le standard de 10 chiffres remplace la proposition initiale de 8 chiffres. La règle est disponible dans le pilote et dans la projection de recette V5.1 sur base jetable.

## Règle retenue

- Nouvelles sociétés : comptes généraux imputables et numéros de comptes tiers sur exactement 10 chiffres ASCII par défaut, afin de s'aligner sur le format Sage observé pour les comptes généraux du pilote. Ce choix interne n'est pas présenté comme une obligation universelle de Sage ou du CGNC.
- Dossiers Sage historiques : longueur configurable par société, indépendamment pour les comptes généraux et les tiers. Le dossier pilote historique utilise des comptes généraux à 10 chiffres ; sa longueur de comptes tiers reste à vérifier sur un export dédié du plan tiers.
- Conserver les codes originaux et leurs zéros initiaux. Aucune conversion numérique, troncature, substitution ou renumérotation silencieuse lors des imports/exports.
- Ne pas confondre code de tiers et code du compte collectif : le tiers possède son propre code et une relation explicite vers son compte général de rattachement. Les identifiants techniques restent indépendants des codes métier.
- Les comptes de regroupement et préfixes CGNC/PCSI ne sont pas automatiquement des comptes imputables. Préserver les hiérarchies et les codes historiques existants.

## Contrat cible

La longueur générale et la longueur tiers sont deux paramètres indépendants du dossier société. Valeur par défaut : 10 pour les deux référentiels. Le paramétrage exceptionnel sert uniquement à préserver la compatibilité avec des dossiers historiques ou externes dont le format diffère. Pour une reprise historique, confirmer le format sur le plan exporté avant toute écriture. Stockage texte existant : accounting.account.code et operations.party.code. Unicité des codes dans leur référentiel et leur société ; aucun lien intersociété.

Pour les nouveaux comptes imputables créés manuellement : contrôler le format numérique ASCII et la longueur paramétrée côté serveur ; reproduire le contrôle dans l'interface sans remplacer le contrôle serveur. Les imports conservent les codes source et signalent les écarts en prévisualisation : ne pas valider un écart non résolu, ne pas supprimer de données. Les codes historiques incompatibles nécessitent une décision de mapping explicite, sans écrasement.

## Parcours de reprise des plans — profil MPI

Deux types de lots dédiés sont ajoutés au centre d'importation. Importer d'abord le plan général, puis le plan tiers, avec aperçu et reçu immuable du parcours existant.

- Plan général : `code;name;account_class;nature;expected_side;auxiliary_type;active`.
- Plan tiers : `code;legal_name;is_customer;is_supplier;ice;account_code`.
- Les codes et références sont des chaînes de dix chiffres pour ces parcours. Le compte général de rattachement doit exister, être permanent et actif dans la société. Les imports historiques génériques restent disponibles sans conversion silencieuse.
- Les données réelles ne sont pas incluses dans le dépôt. L'extraction du plan tiers réel reste nécessaire : ne jamais déduire le numéro de tiers d'un intitulé ou d'une écriture.
- Limite : `operations.party` exige une qualité client et/ou fournisseur et ne possède qu'un seul rattachement comptable. Les autres catégories et les rattachements multiples nécessitent une extension du modèle.
- Ces lots reprennent le registre pilote existant, non une nouvelle source maître PostgreSQL. Pas d'activation de contrainte globale ni de migration de données. Le format CSV normalisé est propre à DIAVIFIN ; la compatibilité des exports natifs Sage doit encore être recettée.

## Export de contrôle Excel

Le centre d'importation propose un export XLSX des deux plans à 10 chiffres, sur la révision courante et pour les collaborateurs habilités. Les cellules sont des chaînes de caractères, y compris les intitulés commençant par un signe de formule. Les codes et les rattachements passent les mêmes contrôles que lors de l'import. Un dossier incompatible est refusé, sans exclusion silencieuse. Le format couvre les champs des deux profils, pas les champs complémentaires, la hiérarchie, les journaux ni l'historique ; ce n'est pas une sauvegarde exhaustive ou un fichier Sage natif certifié. Tests synthétiques ajoutés à la CI.

## Diagnostic préalable non destructif

Exécuter en lecture seule sur le dossier de recette, jamais comme migration. Les résultats sont agrégés et n'exposent pas de numéros réels.

```sql
SELECT 'general' AS kind, char_length(code) AS length,
       code ~ '^[0-9]+$' AS digits_only, count(*) AS records
FROM accounting.account
WHERE deleted_at IS NULL
GROUP BY 1, 2, 3
UNION ALL
SELECT 'tiers', char_length(code),
       code ~ '^[0-9]+$', count(*)
FROM operations.party
WHERE deleted_at IS NULL
GROUP BY 1, 2, 3
ORDER BY 1, 2, 3;
```

## Étapes d'implémentation à tracer

- [ ] Inventorier par société les codes généraux et tiers, comptes imputables et regroupements, et vérifier le plan tiers Sage du pilote.
- [ ] Définir les paramètres société et leur migration compatible (aucune contrainte globale susceptible de rendre les données historiques illisibles).
- [ ] Appliquer les validations à la création/modification, aux écritures, au centre d'import et aux parcours normalisés, sans modifier les codes déjà importés.
- [ ] Garantir le mapping Sage aller-retour et les relations compte/tiers, avec contrôle d'unicité.
- [ ] Tester sur données synthétiques : 10 chiffres conformes, 8 chiffres non conformes au standard par défaut mais préservés en reprise historique contrôlée, zéros initiaux, codes trop courts/longs, caractères interdits, collisions après troncature, doublons, tiers absent et isolation intersociétés.
- [ ] Vérifier qu'un export réimporté conserve les identifiants métier et les soldes. Recetter la compatibilité des fixtures anciennes à 4 chiffres avant toute activation.

Priorité actuelle : continuer la conception et la validation métier de la budgétisation. La validation métier générale, incluant la comptabilité et les échanges Sage réels, intervient à la fin de la conception. Pas de changement de données, de migration Neon ni d'activation de contrainte dans cette décision documentaire. NO-GO production.

## Politique de numérotation par société — pilote

Écran accessible depuis le référentiel comptable. Dix chiffres proposés indépendamment pour les deux référentiels ; exceptions numériques documentées (général 4–16, tiers 1–80, limites internes). Diagnostic non destructif : codes texte ASCII, doublons, classes CGNC 1–8, parents préfixes, comptes imputables, rattachements permanents et actifs, lignes de journal. Les groupes courts sont reconnus par des subdivisions réelles **et au moins un lien parent-enfant explicite** ; ils ne sont pas imputables. Un simple préfixe numérique ne suffit pas à rendre un compte court admissible. Les balances agrégées et les imports historiques ne sont pas certifiés par ce contrôle.

Activation explicite uniquement par administrateur membre contrôleur habilité après diagnostic compatible. Fiche technique permanente `technical.account_code_policy`, immuable, empreinte et auteur. Le garde commun des transactions protège créations manuelles, imports et rattachements ; renumérotation après activation refusée. Centre d'import : vérification des créations avant engagement ; collecte Sage : plan préalable obligatoire si politique active. Aucun changement de codes ni activation réelle. Les profils dédiés d'import restent à dix chiffres. La projection combinée V5.1 reprend la règle dans une copie SQL de recette. La validation native Sage reste à réaliser.

## Contrôles auxiliaires et export des lots neutres

Lorsque la politique est activée, les lignes de journal portant un auxiliaire doivent utiliser un code tiers exact, unique, permanent, rattaché au compte imputé. Les comptes déclarés auxiliaires client/fournisseur exigent un tiers, avec qualité compatible. Un rattachement différent exige un lien supplémentaire explicite et vérifié. Le lot neutre Sage exige des comptes de destination à la longueur configurée et une attestation explicite d'identité des codes tiers et rattachements. L'attestation est scellée dans le lot ; elle ne constitue pas une vérification directe de Sage. Export XLSX supplémentaire, toutes les cellules en texte pour conserver codes, décimales et zéros. Aucun transfert natif, aucun changement des anciens reçus. Tests à confirmer.

## Rattachements multiples

Compte principal conservé, liens supplémentaires explicites et documentés pour créances clients, dettes fournisseurs et avances 3421/4411/4421/3411. Fiches techniques immuables réservées à un administrateur contrôleur habilité, avec contrôle de société, qualité, compte imputable, source et empreinte. Pas d'activation ni de comptabilisation automatique. Le contrôle auxiliaire accepte uniquement les liens explicites ; l'échange neutre conserve plusieurs couples tiers/compte. Les liens supplémentaires sont conservés dans le pilote et non encore projetés vers le SQL normalisé. La modification/retrait d'un lien nécessite une migration explicite. Les préfixes du modèle sont des règles de conception CGNC, non une certification sectorielle.

## Projection combinée V5.1 du 16 décembre 2026

Le [scénario Sage](architecture/RECETTE_SAGE_10_CHIFFRES_V51.md) distingue la règle de la société, ses rattachements supplémentaires et la simple empreinte conservée dans un lot Sage. La projection PostgreSQL vérifie la cohérence de ces trois éléments, conserve les valeurs source et bloque les codes incompatibles dans la copie de recette. Aucun dossier historique ne reçoit de règle par défaut. Le pilote reste maître et le modèle de production ne change pas.
