# DIAVIFIN V5 Alpha — Référentiels SQL normalisés (recette uniquement)

**NO-GO production.** Ce lot ne remplace ni le modèle relationnel existant ni le registre pilote. Il ajoute six fonctions SQL et un rôle de recette à Cloud4; aucune table et aucun champ métier. Il n'est pas une migration de production. Les identifiants des exemples sont fictifs; ne jamais les réutiliser sans lecture des identifiants synthétiques autorisés.

## Ordre et environnement

Exécuter de préférence le profil automatisé local `python -m tools.recipe_postgres_rc301 --execute --profile cloud-journal --report /chemin/prive/recette.json` depuis le projet complet, avec Docker local, psql et psycopg installés. Le runner crée sa propre base PostgreSQL 16 jetable et supprime ses propres ressources. Il installe dans l'ordre le modèle normalisé, les migrations prévues, Cloud4, le service de préférences V5 puis le présent service avant les fixtures, et exécute les recettes. Il exige un nom de base de test, ne reçoit pas une URL Neon et ne doit pas viser une base opérationnelle.

Le fichier `01_INSTALL_RECETTE.sql` est destiné exclusivement à une base Cloud4 synthétique neuve, sans organisation, sans registre pilote, après `integrations/neutral/v5_preferences/01_INSTALL_RECETTE.sql`. Sur Neon, ne pas l'exécuter sur la branche DIAVIFIN actuelle. Seul un DBA autorisé peut envisager une branche de recette isolée après vérification de la compatibilité des rôles et privilèges. Le nom de la base ne prouve pas l'isolement à lui seul. Aucun rôle réel ni mot de passe n'est fourni. Le rôle NOLOGIN dédié n'est pas le futur modèle d'autorisation applicatif. Il ne faut pas attribuer automatiquement ce rôle à un compte existant.

## Opérations

- `cloud4.ref_list` : liste paginée (curseur ID, 1 à 100 lignes), filtre facultatif par code exact. La liste ne retourne que les propres brouillons manuels admissibles de l'analyste, et uniquement les colonnes du contrat. Les pages ne constituent pas un instantané multi-requêtes; la concurrence peut modifier les résultats entre pages.
- `cloud4.ref_create` : création dans `core.establishment`, `core.cost_center`, `core.project`. Code de recette ASCII majuscule, 1 à 64 caractères; nom de 1 à 160 caractères, sans caractères de contrôle. Les codes sont uniques par société et ne sont pas modifiables. Un doublon est un conflit SQL, pas un succès silencieux. Après un incident réseau, relire par code et vérifier le contenu avant toute nouvelle tentative.
- Projet: les deux clés `establishment_id` et `cost_center_id` sont obligatoires dans le JSON, mais chacune peut être null. Les références non nulles doivent désigner les propres brouillons manuels actifs de l'analyste dans la société. Elles sont verrouillées et vérifiées côté SQL. Les liens ne sont pas modifiables par ce service. Aucun budget, aucune date ni écriture financière n'est acceptée; la hiérarchie des centres de coûts est exclue.
- `cloud4.ref_rename` : modification du nom seulement, sur les propres brouillons manuels, actifs si applicable, sans pièce d'origine, non supprimés; projet au statut planned. Version attendue obligatoire, conflit si périmée; aucun changement de version pour un libellé identique à la version courante. L'ancien code et les relations sont préservés. Pas de suppression, archivage ou validation via ce service.
- L'acteur est dérivé de `session_user` via la correspondance Cloud4 et non de JSON ou `app.user_id`; le rôle analyste et la société active MAD sont vérifiés, ainsi que le catalogue de formulaires. Verrouillage par société, verrouillage de la ligne, transactions et triggers existants de version/audit. Les écritures administratives directes concurrentes ne font pas partie de cette recette. Les droits fins par champ, le modèle réel d'identité et la séparation des tâches restent à finaliser avant production.

## Client et tests

`python -m backend.normalized_references --recipe-only list --input integrations/neutral/v5_references/04_LISTE.example.json`

Remplacer les identifiants fictifs par ceux de la société synthétique du compte autorisé, puis utiliser `create` ou `rename` avec le fichier d'entrée correspondant. Le client réutilise la garde Cloud4, exige `DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST=1` et `DIAVIFIN_CLOUD4_DATABASE_URL` (login individuel, base dédiée, TLS verify-full hors loopback). Ne jamais mettre une URL avec secret dans GitHub ou dans une conversation. Les tests locaux vérifient le contrat et simulent le transport/transaction; le test `--postgres` crée des comptes synthétiques et contrôle les lignes et l'audit sur PostgreSQL réel. Le runner est la voie recommandée. Aucune preuve physique n'est fournie par la livraison locale.

## Suite

Valider la recette PostgreSQL physique. Etendre les opérations avec des services spécialisés, les droits et identités réels, la gestion des références approuvées, l'idempotence de bout en bout, le contrat HTTP et l'interface. Relire le diagnostic V5 et la checklist de 47 critères. Ne pas basculer le registre opérationnel avant migration rapprochée et GO signé.

## V5.1 — Créer un projet avec deux nouveaux référentiels

L’action `create-project` crée trois brouillons liés dans une transaction PostgreSQL. Pour utiliser des référentiels déjà enregistrés, conserver l’action `create` avec leurs identifiants.

Exemple de fichier `projet.json` avec une société de recette fictive

```json
{
  "company_id": 1,
  "establishment": {"code": "AG-NORD", "name": "Agence Nord"},
  "cost_center": {"code": "CC-NORD", "name": "Centre Nord"},
  "project": {"code": "P-NORD", "name": "Résidence Nord"}
}
```

Depuis la racine du projet, avec le lecteur et opérateur Cloud4 autorisé pour cette société de recette

```sh
python -m backend.normalized_references --recipe-only create-project --input projet.json
```

Le service utilise les deux identifiants renvoyés par PostgreSQL pour rattacher le projet. Il vérifie les valeurs retournées avant de confirmer la transaction. Un conflit de code ou un rattachement incohérent annule les trois créations et leurs traces de modification. En cas de perte de connexion, vérifier les trois codes par l’action `list` avant de réessayer. Cette commande ne valide aucune pièce comptable.
