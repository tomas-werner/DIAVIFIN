# DIAVIFIN V3.0 — RC32.0 : papiers de travail financiers et recette généraliste

**Candidat de recette, NO-GO production.** Cet incrément reprend RC31.9, sans changement du périmètre général CGNC, multisociété et multisectoriel. MPI reste exclusivement une fixture privée. Le registre pilote est encore la source applicative. Aucun nouveau DDL ni migration physique.

## Fonctions livrées

- `backend/advanced_finance.py` : deux routes POST authentifiées, en lecture analytique, avec contrôle du header anti-CSRF. Le reçu RC15 est revalidé par `financial_analysis.read_source`, la société et la révision du dossier sont contrôlées. `indexed_read` conserve les protections et l'indexation internes existantes. Aucun changement de données métier, ni publication d'un rapport, ni écriture. Les exports recalculent à la révision demandée et refusent une empreinte devenue obsolète.
- `frontend/financial_analysis.html` : dans le résultat RC15, un formulaire de compléments documentés pour CAF, DSCR ou ROIC. Sélection d'un calcul à la fois, champs obligatoires, montants en devise du reçu, références et attestation de périmètre. Résultat, numérateur/dénominateur et ventilation par origine. Le serveur requiert l'accès complet au dossier, jamais un droit implicite sur les autres sociétés. Une modification de saisie invalide les résultats ; un refus d'accès efface également les anciennes données du DOM et les sélections. Calcul serveur obligatoire ; le HTML autonome ne fait que présenter la fonctionnalité.
- Export CSV structuré (révision, reçu, SHA-256, période, devise, unité, formule, références, origine, réserves). Les textes non fiables sont neutralisés pour Excel, les nombres négatifs restent numériques. La preuve SHA-256 n'est pas une signature ni une preuve externe. Les compléments ne sont pas persistés ; aucun résultat n'est ajouté automatiquement aux rapports approuvés ou au dataset Power BI.

## Conventions de calcul

| Indicateur | Calcul retenu | Compléments requis |
|---|---|---|
| CAF indicative | RN + charges calculées - produits calculés + VNC cessions - produits cessions - quote-part subventions | Cinq montants explicites, documentés et sans double compte ; vérifier les ventilations CGNC applicables et le périmètre des dotations/reprises |
| DSCR contractuel | CFADS / (principal exigible + intérêts exigibles) | Flux avant service de dette signé ; service contractuel de la même période, et non paiements effectifs |
| ROIC analytique | (résultat exploitation - impôt opérationnel) / moyenne capital investi × 100 | Impôt attribuable positif ou nul ; capital investi aux deux bornes ; moyenne arithmétique, non annualisée |

RN et résultat d'exploitation sont les seules valeurs calculées à partir des états RC15 recontrôlés. Les compléments et références sont **des assertions déclaratives** : le serveur ne vérifie pas leur exactitude documentaire ou la qualification fiscale, ne reconstitue pas automatiquement la CAF à partir de comptes détaillés, ne rapproche pas le CFADS aux flux bancaires et ne tire pas l'impôt opérationnel ou le capital investi d'une ventilation certifiée. Zéro doit être explicite ; pas de valeur par défaut. Les montants utilisent Decimal, quatre décimales saisies au maximum ; la moyenne du capital préserve une cinquième décimale si nécessaire. Service de dette nul ou capital à l'une des bornes non strictement positif : ratio non calculable. Les sources RC15 non entièrement approuvées sont signalées. Aucun de ces résultats ne constitue une certification, une déclaration, un score automatique ni une comparaison sectorielle.

## Correction de la recette publique

Six tests historiques (préclôture, opérations de clôture, échange Sage, traçabilité, adaptateurs et analyse financière) ouvraient inconditionnellement `DIAVIFIN_MPI.html`. Ils utilisent désormais le bundle public lorsque la fixture privée est absente, et continuent de tester le bundle MPI lorsqu'il est présent. La recette de préclôture contrôle l'absence de données historiques dans le public, et l'export de continuité dans le privé. Les tests spécialisés MPI restent dans la liste privée. Les trois parcours historiques déjà conditionnels sont inchangés. Le lanceur inclut les deux nouveaux tests et un profil PostgreSQL `advanced-finance` ; ce dernier reste non exécuté.

## Résultats et limites

47 cas ciblés réussis (41 scripts distincts : 28 serveur/statique et 19 cas navigateur, dont 6 dans une copie sans MPI ; les six tests rejoués dans les deux variantes sont comptés séparément). Une branche PostgreSQL explicitement ignorée. Ce n'est pas une recette exhaustive. L'audit statique retrouve 147 tables, 717 FK, 115/115 cibles déclarées, 168 routes, 34 pages, 62 fichiers Python et 60 contrôles JavaScript ; aucune erreur détectée dans le périmètre. Le profil réel PostgreSQL reste bloqué avant connexion (0/22, Docker, psql et psycopg absents). Aucun passage en production.

Voir `RC320_FINALISATION.md`, `RC320_ECARTS.json`, `TEST_RESULTS_RC320.json`, `AUDIT_RC320.json` et `POSTGRES_STATUS_RC320.json`.
