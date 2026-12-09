# DIAVIFIN V5.0 RC04.2 — Poste de travail commercial et trésorerie

## Accès
Démarrer le serveur pilote selon les instructions existantes. Après authentification, ouvrir le dossier collaboratif puis **V5 — Poste de travail commercial et trésorerie**, également accessible depuis le centre des formulaires. Le nouveau poste est en lecture seule et exige un accès intégral au dossier. Les utilisateurs filtrés restent dirigés vers leur registre autorisé.

## Périmètre et architecture
- GET `/api/collab/workspaces/{wid}/commercial-center?as_of=AAAA-MM-JJ` : instantané indicatif d'une révision du dossier pilote, sous la protection `indexed_read` existante et avec `Cache-Control: no-store`.
- Agrégation par sens et devise des factures ordinaires, avoirs, règlements déclarés effectifs, affectations et réservations ; totaux nuls seulement lorsqu'ils sont calculables, données absentes affichées comme inconnues.
- Réutilisation de `business_cycle.analyze` et de `matching.analyze` (propositions exactes uniquement). Une limite de volume du rapprochement est explicitement indiquée, sans transformer une absence de résultat en zéro.
- Les dix destinations utilisent les services historiques et leurs permissions. Les six onglets commerciaux et la fenêtre de rapprochement bancaire reçoivent la date de coupure ; les liens de retour la conservent. La date par défaut d'une nouvelle affectation reste la date courante et n'est pas remplacée par la date de consultation.
- Aucun nouveau CRUD, aucune écriture comptable, aucune migration SQL ni modification des moteurs historiques. Le kit SQL RC03.4 reste inchangé.

## Recette et limites
Exécuter `python tests/test_commercial_center_rc042.py` et `python tests/smoke_commercial_center_rc042.py` (Chromium et Playwright). Les contrôles exécutés et ceux non terminés sont documentés dans `docs/v5_rc04_2/RECETTE_LOCALE.json`.
Les tests utilisent des données fictives, SQLite et un transport local FastAPI TestClient dans Chromium. Il ne s'agit ni d'un déploiement HTTP/TLS ni d'une recette PostgreSQL/Neon. Le moteur ne certifie pas les soldes bancaires, la comptabilité auxiliaire ou les états historiques ; la date de coupure est appliquée aux données de la révision actuellement enregistrée. Les montants non affectés ne constituent pas automatiquement des avances CGNC. Les états de paiement sont des états documentaires, non une preuve bancaire ; les propositions de rapprochement ne constituent pas un rapprochement validé. Les anomalies peuvent concerner des dépendances hors date de coupure. Les 115 formulaires ne sont pas tous validés de bout en bout. Aucun accès externe ni mise en production.
