# DIAVIFIN V5.1 — Identité et sécurité

Base : 881555979182aef1c5ae43b88003bc57c03f407b. Refactoring incrémental ; aucune autorisation de mise en production.

- identity/domain/access_policies.py : validation des politiques de lecture/écriture, plafonds de rôle et projection scalaire. Le catalogue de confiance est injecté par les adaptateurs existants.
- identity/domain/totp.py : calcul TOTP RFC 6238 et sélection de compteur non rejoué, sans I/O. Chiffrement des secrets, verrous, sessions, contrôle d'accès et audit restent dans les services existants.
- Les interfaces, schémas et transactions existants sont conservés.

## Recette locale ciblée
Six suites terminées avec code de sortie 0 sur la reconstruction locale : test_identity_boundaries_v51, test_access_matrix_rc325a, test_read_access_rc6, test_write_access_rc5, test_mfa_rc5 et test_security_admin_v4rc19. Contrôles de filtrage, restrictions de rôles, atomicité, révocation, confidentialité, concurrence/rejeu et restauration. Données synthétiques, SQLite. Les recettes CI et PostgreSQL du candidat exact restent requises. Aucun changement de données MPI ni d'environnement de production.
