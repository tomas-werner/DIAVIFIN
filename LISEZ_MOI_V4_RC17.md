# DIAVIFIN V4.0 RC17 — Intégrations externes en recette

**NO-GO production.** Le registre pilote reste l'unique source d'écriture. Aucune migration SQL, aucun secret supplémentaire ni service distant configuré automatiquement.

## Diagnostic opérateur

Depuis la racine du projet, avec l'environnement virtuel installé :

```sh
python -m backend.integration_readiness
```

Par défaut, contrôle la configuration locale, la disponibilité des clés et des dépendances, sans connexion externe ni création de base. Les noms d'hôtes, mots de passe et clés ne sont pas inclus dans le rapport. Le fichier `.env` existant reste compatible s'il utilise un endpoint PostgreSQL direct.

```sh
python -m backend.integration_readiness --network
```

Vérifie PostgreSQL dans une transaction en lecture seule (identité, version, UTF-8, transport chiffré hors loopback, rôle, schéma, couverture MFA et politiques) et effectue un ping authentifié Cloudinary, si les deux sont configurés. Le code de sortie est non nul si l'un des deux services n'est pas validé. Nécessite `backend/requirements-cloud.txt`. Utiliser une base dédiée `diavifin_test_*`, une URL directe (pas `-pooler`) et uniquement des données fictives. Un ping ne prouve pas l'archivage. Aucun de ces diagnostics n'autorise la production.

## Test optionnel de stockage Cloudinary

Uniquement sur un compte/espace de recette autorisé :

```sh
python -m backend.integration_readiness --network --cloudinary-canary --confirm-synthetic-upload
```

Émet **un** objet synthétique chiffré AES-256-GCM sous un namespace distinct suffixé `-rc17test` (préfixe tronqué à 55 caractères si nécessaire). La clé est éphémère, aucun document du coffre n'est lu, aucun secret ni donnée client n'est envoyé dans le document. Le moteur existant vérifie la réponse d'upload puis relit le contenu chiffré via une URL HTTPS signée, avec comparaison SHA-256. Un objet peut subsister même si le contrôle échoue ; aucune suppression distante automatique. Nettoyer manuellement les objets de test autorisés depuis la console. Ce scénario ne prouve pas la restauration du coffre réel. Les tests RC17 utilisent des services simulés, sans requête réseau réelle.

## Contrôle local d'un export Power BI

Exporter depuis **Reporting & BI Center > Données BI opérationnelles V4**. Le nouveau manifeste inclut les SHA-256 des 13 CSV. Avant de décompresser dans le dossier Power Query :

```sh
python -m backend.bi_bundle_verify /chemin/DIAVIFIN_Operational_BI.zip
```

Option `--expected-digest` pour comparer l'identité affichée par DIAVIFIN au moment de l'export (64 caractères hexadécimaux). Le vérificateur refuse une archive inattendue, un fichier altéré, un en-tête ou nombre de lignes incohérent, une clé dupliquée ou une relation orpheline. Il ne décompresse rien sur disque et limite la taille non compressée à 128 Mio. Les empreintes détectent des altérations accidentelles et mélanges d'exports ; elles ne signent pas le manifeste et ne protègent pas d'un attaquant capable de modifier à la fois les CSV et leurs empreintes. Regénérer les exports RC16 et antérieurs, qui n'ont pas ces empreintes. Le schéma CSV et le fichier M existants restent compatibles. L'exécution du M et l'actualisation Power BI Service ne sont pas validées ici.

## Sage

La RC12 reste le parcours d'échanges neutres (retours CSV contrôlés, identifiants externes, anti-doublons, validation indépendante). Aucun connecteur Sage natif n'est activé. L'édition exacte, les interfaces autorisées et un export anonymisé restent nécessaires pour le développer et le tester.

## Recette et limites

- Nouveau scénario local : `tests/test_integrations_v4rc17.py`, intégré à `run_recipe.py`.
- 51 profils PostgreSQL toujours à exécuter sur une base de recette réelle.
- `docs/V4_RC17_AUDIT.json` : audit statique du SQL et des contrats de code, pas exécution PostgreSQL.
- Aucune mise en production ni mise à jour distante GitHub dans cette livraison.
