# Politique de numérotation des comptes — décision de conception V5.0

Date : 2026-12-11. Décision métier révisée et confirmée : le standard de 10 chiffres remplace la proposition initiale de 8 chiffres. Implémentation et recette technique à réaliser, sans bascule de production.

## Règle retenue

- Nouvelles sociétés : comptes généraux imputables et numéros de comptes tiers sur exactement 10 chiffres ASCII par défaut, afin de s'aligner sur le format Sage observé pour les comptes généraux du pilote. Ce choix interne n'est pas présenté comme une obligation universelle de Sage ou du CGNC.
- Dossiers Sage historiques : longueur configurable par société, indépendamment pour les comptes généraux et les tiers. Le dossier pilote historique utilise des comptes généraux à 10 chiffres ; sa longueur de comptes tiers reste à vérifier sur un export dédié du plan tiers.
- Conserver les codes originaux et leurs zéros initiaux. Aucune conversion numérique, troncature, substitution ou renumérotation silencieuse lors des imports/exports.
- Ne pas confondre code de tiers et code du compte collectif : le tiers possède son propre code et une relation explicite vers son compte général de rattachement. Les identifiants techniques restent indépendants des codes métier.
- Les comptes de regroupement et préfixes CGNC/PCSI ne sont pas automatiquement des comptes imputables. Préserver les hiérarchies et les codes historiques existants.

## Contrat cible

La longueur générale et la longueur tiers sont deux paramètres indépendants du dossier société. Valeur par défaut : 10 pour les deux référentiels. Le paramétrage exceptionnel sert uniquement à préserver la compatibilité avec des dossiers historiques ou externes dont le format diffère. Pour une reprise historique, confirmer le format sur le plan exporté avant toute écriture. Stockage texte existant : accounting.account.code et operations.party.code. Unicité des codes dans leur référentiel et leur société ; aucun lien intersociété.

Pour les nouveaux comptes imputables créés manuellement : contrôler le format numérique ASCII et la longueur paramétrée côté serveur ; reproduire le contrôle dans l'interface sans remplacer le contrôle serveur. Les imports conservent les codes source et signalent les écarts en prévisualisation : ne pas valider un écart non résolu, ne pas supprimer de données. Les codes historiques incompatibles nécessitent une décision de mapping explicite, sans écrasement.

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
