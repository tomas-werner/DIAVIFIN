# DIAVIFIN V5.1 — Précontrôle hôte privé

Périmètre : recette synthétique uniquement, NO-GO production. Aucun serveur n'est provisionné par ce script. Les contrôles ne lisent pas les secrets, n'installent rien et n'écrivent dans aucune base.

## Infrastructure (opérateur non root)

Sur une VM Linux autorisée avec Docker Engine natif, Git, Python >= 3.11 et iproute2, vérifier le volume chiffré et les règles réseau. Point de départ indicatif : 2 vCPU, 4 Gio RAM, 40 Gio SSD ; dimensionnement à confirmer. Aucun port applicatif public. Utiliser un clone authentifié propre du candidat exact approuvé. Le droit d'accès au daemon Docker est privilégié.

```sh
# CANDIDATE_SHA : SHA complet approuvé indépendamment, pas simplement HEAD.
python3 -m tools.v51_host_preflight --repo "$PWD" --candidate-sha "$CANDIDATE_SHA" --confirm-encrypted-volume
```

N'attester le chiffrement qu'après vérification réelle. Le diagnostic refuse les contextes Docker distants, overrides, Desktop, rootless et userns non compatibles avec le profil existant. Une socket locale peut toutefois relayer un daemon distant : l'opérateur vérifie l'infrastructure réelle.

## Métadonnées après préparation (administrateur)

Suivre [PREPARER_RECETTE_PRIVEE_V51.md](PREPARER_RECETTE_PRIVEE_V51.md) et [DEPLOIEMENT_V5.md](DEPLOIEMENT_V5.md). Préserver les clés d'origine distinctes. Les répertoires data, scratch, keys et tls appartiennent au service UID 10001 ; le fichier /etc/diavifin-private/neon.env appartient à l'opérateur Docker non root. Ne jamais rendre ces fichiers accessibles aux autres comptes pour satisfaire un contrôle.

L'administrateur copie le script exact approuvé, après vérification de son intégrité, dans un emplacement administrateur protégé et non modifiable par l'opérateur. Ne jamais exécuter en root un script situé dans un checkout modifiable par un utilisateur. Depuis ce répertoire administrateur, avec OPERATOR_UID renseigné :

```sh
python3 /root/diavifin-audit/v51_host_preflight.py --candidate-sha "$CANDIDATE_SHA" --confirm-encrypted-volume --check-prepared-layout --operator-uid "$OPERATOR_UID"
```

Ce mode ne lance ni Git ni Docker. Le SHA y est une étiquette ; le contrôle infrastructure vérifie le checkout. Ne pas exécuter l'application en root. Les métadonnées seules ne prouvent ni le contenu ou la distinction des clés, ni le certificat, ni les identifiants Neon.

## Interprétation et suite

Code 0 : ready_for_operator_review, pas une autorisation de déploiement. Code 1 : blocage ; code 2 : erreur d'inspection ou d'arguments. REVIEW indique une recommandation de dimensionnement. Les portes externes restent explicites dans le rapport. Après réception des six workflows du SHA exact, accord de recette et rapprochement des 19 tables fictives, suivre le précontrôle applicatif et le lancement HTTPS décrits dans le guide. Production : portes T1-T11, recette métier et GO explicite.

Tests hors ligne Linux : `python tests/test_v51_host_preflight.py`. Les douze tests vérifient les métadonnées temporaires et simulent les commandes ; ils ne valident pas un serveur réel.
