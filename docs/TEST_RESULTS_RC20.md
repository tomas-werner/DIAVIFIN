# Résultats des tests RC20

## Contrôles exécutés

- ZIP RC19 : 316 fichiers, CRC et SHA-256 des 315 actifs vérifiés avant extraction. Base de départ exacte.
- Audit statique SQL : 18 schémas, 126 tables et 662 clés étrangères du socle ; cible normalisée RC12 132 tables et 688 clés étrangères ; dictionnaire 107 formulaires / 1 593 champs. Aucune erreur structurelle de référence signalée par l'analyseur existant. Les trois tables techniques de projection RC13 ne sont pas couvertes par ce comptage. Ce n'est pas un parseur PostgreSQL et aucun DDL n'est exécuté ici.
- API : 82 définitions APIRoute sans doublon méthode/chemin ; 58 définitions collaboratives/ops déclarent l'authentification hors login/logout. Refus 401 testé pour toutes les routes GET de ce sous-ensemble. Pas d'audit d'intrusion indépendant.
- Précontrôle RC20 : base SQLite existante, 18 tables contrôlées, empreinte inchangée ; absence de MFA et politiques, compte rendu sans identifiants, distinctivité du binôme potentiel par famille ; mauvaise clé, source non correspondante, table manquante et droit supprimé refusés. Profil TLS incomplet refuse le démarrage. Profil complet fictif testé en HTTP loopback avec en-têtes de proxy simulés ; aucune négociation TLS/certificat réelle.
- Exercice de reprise : 204 848 octets de sauvegarde chiffrée synthétique ; 18 tables relues, 5 sessions révoquées dans la copie ; empreinte de source identique, suppression du candidat temporaire. Refus d'un journal non vide et d'un répertoire scratch trop ouvert. Les temps d'un petit test local ne mesurent pas la reprise de production.
- 40/40 scripts rapides réussis depuis les sources avant les derniers ajustements du lifespan et des libellés de version. Tests ciblés commissioning, profil TLS RC4, HTTP et IO relancés avec succès après ajustements. Centre d'exploitation : parcours Chromium via API TestClient réussi, compteurs de couverture affichés.
- Le rapport JSON de la recette finale depuis l'archive est fourni séparément (empreinte du manifeste de cette livraison et statut de chaque script). Les anciens parcours navigateur ne sont pas tous relancés ; la recette rapide comprend les tests API et JS, pas la totalité des essais UI.

## Non validé

PostgreSQL/psycopg/psql/Docker indisponibles dans l'environnement ; recettes PostgreSQL non exécutées. Pas de nouvelle validation RLS, de migration relationnelle complète, de contrôle de performance PostgreSQL, de test de sauvegarde native, de validation sur l'infrastructure réelle, de test Power BI Desktop/Service, de validation CGNC et fiscale, ni de recette MPI officielle ou audit indépendant. Pas de scan actualisé des vulnérabilités des dépendances. La décision de production reste négative.
