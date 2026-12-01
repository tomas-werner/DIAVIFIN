# RC31.6 — Recette consolidée et contrôle indépendant post-transfert

Candidat local généraliste, NO-GO production. Aucun changement de source maître, de données réelles ou de périmètre sectoriel.

## Corrections
- Le nom physique d'un profil PostgreSQL est normalisé (`external-batches` devient `external_batches`) et vérifié avant de construire les commandes SQL. Tous les profils disposent d'identifiants compatibles avec le contrat `diavifin_test_*`. Le profil normalized inclut maintenant la migration 022 avant son audit catalogue ; les seuils statiques minimaux sont alignés à 147 tables et 717 clés étrangères.
- `backend/pilot_reconciliation.py` compare indépendamment le contenu de toutes les 19 tables du registre après transfert. La source est une copie temporaire vérifiée, sessions révoquées. La cible PostgreSQL 16 est lue en REPEATABLE READ READ ONLY, avec search_path et contrôle d'identité ; la politique de session row_security=off interdit les lectures silencieusement filtrées. En cas d'erreur, code de sortie non nul et rapport expurgé. Le rapport ne révèle pas les données, identifiants de connexion ou empreintes individuelles des lignes. En recette locale SQLite, query_only est restauré après usage.
- Le scénario RC14 inclut ce contrôle, y compris dans sa branche PostgreSQL optionnelle. Les tests locaux vérifient la parité, une divergence de contenu à cardinalité identique, la corruption documentaire, les sessions non vides, les dérives de schéma et l'intégrité de la source. Il ne s'agit pas d'une bascule ni d'un outil de migration des 147 tables normalisées.
- Centre d'exploitation : procédure de vérification post-transfert visible pour l'administrateur ; pas de déclenchement web. Numéros actifs alignés à RC31.6. Aucun nouveau privilège, route API ou table métier. Aucun code tiers ajouté.
- Documentation de réception, vérification des empreintes et conservation stricte de l'archive publique/privée.

## Recette réalisée
74 scripts serveur, JavaScript et données privées, plus 10 parcours Chromium ciblés : 84/84 réussis. Cinq scripts déclarent explicitement une branche PostgreSQL non exécutée. Le contrôle local ne remplace ni PostgreSQL réel, ni un audit de sécurité. L'audit statique retrouve 147 tables normalisées, 717 clés étrangères, 115/115 formulaires avec cible déclarée, 158 routes applicatives, 33 routes UI, 58 fichiers Python et 59 contrôles JavaScript. Les chemins construits dynamiquement ne sont pas exhaustivement vérifiés. Les autres anciens parcours navigateur ne sont pas tous rejoués dans cette recette.

17 profils PostgreSQL demandés, 0 exécuté : absence de Docker, psql et psycopg. Les tests de simulation de l'orchestrateur ne constituent pas une recette PostgreSQL. La migration 022 existante est ajoutée au profil principal ; aucune nouvelle migration physique. Tous les écarts de réception restent ouverts.
