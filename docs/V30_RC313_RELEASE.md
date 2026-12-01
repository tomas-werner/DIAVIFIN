# RC31.3 — Comptabilité générale, plan documenté et verrou annuel

## Périmètre et décisions

- ERP généraliste marocain. Le choix du référentiel dépend du dossier et de l'exercice et doit être documenté par le responsable comptable. CGNC général par défaut, PCSI en option sectorielle, modèles spécialisés enregistrables mais moteur non implémenté bloqué.
- Les 17 choix du catalogue sont des options documentaires ; ils ne constituent pas 17 plans officiels implémentés. Les quatre options CGNC général, CGNC simplifié, PCSI antérieur/actualisé utilisent le même socle analytique indicatif. La conformité des états, les conditions d'éligibilité et les règles sectorielles doivent être validées. Aucun taux fiscal n'est inventé.
- Le plan de démarrage (22 comptes) reste une sélection indicative, pas un plan exhaustif. L'import RC31.3 accepte un plan validé fourni par la comptabilité. Classes 0 et 9 documentables, non mouvementables dans le journal courant (classes 1 à 8).
- Les six sources MPI sont préservées, la version de démonstration publique n'inclut pas les données MPI. Pas d'IA ni d'envoi externe.

## Code, données et API

`backend/accounting_frameworks.py` : catalogue indépendant du secteur. `backend/accounting_reference.py` : versions applicables et mappings protégés. En présence d'un profil annuel, les dates non couvertes et les mappings obsolètes sont refusés ; le mapping doit être créé depuis le référentiel, et non le générateur RC15 direct. Les anciennes preuves peuvent devenir obsolètes : recalculer une version, ne pas modifier leur historique. Les dossiers anciens sans profil conservent le moteur indicatif historique pour compatibilité, pas une certification.

`backend/chart_import.py` : import additif de CSV (`code;name;nature;expected_side;parent_code`), maximum 1500 comptes par lot et 3000 codes cumulés. Prévisualisation liée à la révision, aux données et au profil annuel applicable. Concordance exacte, hiérarchie par préfixe, conflits bloquants, droits de contrôle/configuration/import, reçu immuable protégé. Le reçu documente les comptes au moment de création, ne certifie pas leurs modifications futures. La restauration vérifie les révisions source/résultat. L'import crée des comptes brouillons de configuration ; ne valide pas l'exhaustivité du plan. Pas d'écrasement, pas de mapping automatique. Exemple fictif :

```csv
code;name;nature;expected_side;parent_code
25;Collectif de test;asset;debit;
2510;Compte fictif;asset;debit;25
```

`backend/annual_close.py` : contrôle d'une balance indépendante annuelle après clôture, en MAD, huit justificatifs, six colonnes, écritures en attente/historiques et classes 6–8 soldées, contrôle distinct du préparateur de balance, empreinte du périmètre et reçu immuable. Verrou non réouvrable par les écrans du pilote. L'écriture de clôture et l'affectation de résultat restent préparées et validées humainement. Les RAN d'un exercice verrouillé utilisent la balance attestée. Les rapports analytiques avant clôture restent distincts des balances après clôture. Ce n'est pas une clôture réglementaire ni un verrou fiscal global.

Cinq nouvelles opérations API (trois annual-close et deux chart). Pas de nouvelle migration physique : les reçus utilisent `imports.batch` du registre pilote de 19 tables. `accounting.account` et les relations existantes sont réutilisées. Le modèle normalisé reste à 147 tables et 717 clés étrangères (19 schémas, 2382 colonnes, 267 index explicites). Le pilote reste la source applicative ; les projections SQL préparées ne sont pas un transfert opérationnel complet.

## Recette et limites

81/81 scripts locaux : 71 scripts serveur/JS/privés MPI, 10 parcours Chromium ciblés. Cinq scripts signalent des branches PostgreSQL non exécutées. Le parcours navigateur nouvel import/annuel a initialement échoué lors du changement de page dans un même contexte JS de test ; le test a été corrigé pour ouvrir une nouvelle page et a réussi. Le test annuel API valide le verrou final, le parcours navigateur vérifie le refus de verrouillage d'une balance non soldée. Audit statique : 115 formulaires ciblés, 156 routes, 33 routes UI, 59 contrôles de syntaxe JS, 57 fichiers Python. Les chemins API dynamiques et les clauses ALTER non interprétées restent à couvrir. 0/15 profils PostgreSQL réels : ni Docker, ni psql, ni psycopg disponibles. Les deux profils nouveaux annual/chart sont préparés, non exécutés sous PG.

Voir `RC313_FINALISATION.md`, `RC313_ECARTS.json`, `AUDIT_RC313.json`, `TEST_RESULTS_RC313.json`, `POSTGRES_STATUS_RC313.json`.
