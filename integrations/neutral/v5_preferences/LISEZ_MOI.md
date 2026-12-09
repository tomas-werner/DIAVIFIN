# V5 Alpha — service SQL de préférences, recette synthétique Cloud4

**NO-GO production.** Ce lot ne doit pas être installé sur la branche opérationnelle Neon. Ce n'est pas une migration de production. Il ajoute cinq fonctions et un rôle de recette, aucune table. Le schéma métier RC22 de référence reste inchangé. Le rôle et les fonctions ne sont pas inclus dans le diagnostic de référence V5.

## Exécution recommandée

Dans le projet complet, utiliser le profil PostgreSQL existant `cloud-journal` du runner `tools.recipe_postgres_rc301`. Il construit une base jetable PostgreSQL 16 locale sous Docker, applique le schéma et les migrations normalisées, puis Cloud4, ce script et les tests physiques. Voir `python -m tools.recipe_postgres_rc301 --help`. Ne jamais substituer une URL Neon au runner local. Le script exige une base `diavifin_test_normalized_cloud4` (ou suffixe de recette), sans organisation ni registre pilote. Le profil contient les fixtures nécessaires et vérifie les résultats physiques. Après recette, le runner supprime son propre projet et volume.

Sur Neon, le lot est uniquement destiné à une éventuelle branche **synthétique neuve et autorisée**, après validation par le DBA de la faisabilité des rôles et privilèges. Le nom de la base seul ne prouve pas l'isolement. Ne pas exécuter ce fichier sur la base DIAVIFIN actuelle, ne pas créer de rôle ni accorder de droits réels. Les rôles individuels et la correspondance `cloud4.login_scope` ne peuvent être provisionnés que par le responsable de recette, pour des utilisateurs synthétiques. Le test physique fourni configure ses propres fixtures sur loopback. Aucune connexion physique n'a été exécutée dans le présent environnement.

## Contrat et limites

- Deux opérations SQL: `cloud4.pref_read(bigint,text)` et `cloud4.pref_save(bigint,text,integer,jsonb)`, accessibles au seul rôle de recette dédié. Les fonctions internes ne sont pas exposées. Le rôle SQL de connexion (session_user) détermine l'utilisateur via la correspondance Cloud4; le client ne fournit jamais d'user_id. Vérification du formulaire activé, des champs déclarés, de la société active MAD et des rôles autorisés (analyst, reviewer, director) sous verrou. Le rôle de recette est un droit explicite, pas la future matrice métier complète.
- Périmètre unique: `core.project`, colonnes `code` et `name`, maximum 12 vues. Aucun accès aux données du projet, aucune écriture comptable. Le format exclut les données de filtre, identifiants de lignes et autres champs non autorisés. Les noms de vues restent un texte libre: ne jamais y mettre de données sensibles.
- La préférence est enregistrée dans `configuration.form_preference`, espace JSON `grid_v1` avec contrat, revision, views. Une ligne nouvelle ou sans espace `grid_v1` commence à révision 0. Une écriture modifiée incrémente la révision, une répétition identique à la révision courante ne la change pas. Une révision périmée est refusée; après erreur réseau, relire avant de réessayer. Tout ancien espace `grid_v1` incompatible est refusé pour rapprochement manuel. Les autres paramètres sont conservés. Le trigger existant alimente `audit.change_log`.
- Les garanties de concurrence sont celles du service contrôlé; aucune modification directe de la table par un administrateur ne doit se produire pendant la recette. Ce service n'est pas l'authentification applicative ni une preuve RLS en production. L'accès navigateur reste local; aucun raccordement automatique des identités réelles, aucun changement de source maître, aucune route HTTP nouvelle.

## Essais

Le test local `python tests/test_normalized_preferences_v5alpha.py` vérifie les contrats et gardes statiques. Le test avec `--postgres` (exécuté automatiquement par le profil Cloud4) ajoute les vérifications de droits individuels, accès intersociétés, accès SQL direct refusé, conservation JSON, audit, concurrence, révisions et refus d'un ancien format. Ne jamais le lancer sur une base non jetable.

La commande `python -m backend.normalized_preferences --recipe-only read --company ID_SYNTHETIQUE` permet une lecture sur un compte SQL individuel de recette déjà provisionné. `python -m backend.normalized_preferences --recipe-only save --input /chemin/prive/vue.json` permet l'enregistrement. Le client réutilise la garde Cloud4 : `DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST=1` et `DIAVIFIN_CLOUD4_DATABASE_URL` (URL postgresql+psycopg avec login individuel, base dédiée, TLS verify-full hors loopback). Ne jamais mettre une URL avec mot de passe dans le dépôt, ni partager sa sortie. L'exemple JSON est fictif et son ID doit être remplacé par l'ID d'une société synthétique autorisée.

## Etapes avant production

Exécuter la recette physique, vérifier les droits et la séparation des rôles sur Neon, remapper les identités réelles via une procédure indépendante, établir les permissions par formulaire/champ, adapter le service au modèle d'authentification définitif, couvrir les 115 formulaires autorisés, intégrer l'API et le frontend, tester deux appareils et les conflits de mise à jour. Puis signer la réception. Aucun de ces points n'est déclaré achevé par ce lot.
