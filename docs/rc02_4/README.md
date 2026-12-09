# DIAVIFIN V5.0 RC02.4 — Brouillons commerciaux et traçabilité

Livraison cumulative du 8 décembre 2026, à partir de RC02.3. Les sources historiques sont conservées. Une modification ciblée du moteur RC02.3 sépare la prévisualisation publique et un helper privé de relecture, pour ignorer exclusivement l'écriture déjà reliée lors d'un rejeu contrôlé. La prévisualisation publique maintient son contrôle de collision intégral.

## Réalisation locale

`backend.normalized_commercial_drafts.create_draft(conn, authorized_company_id, authenticated_login, request, expected_sha256)` utilise SQLite uniquement en mémoire avec une transaction physique externe et un savepoint. L'identité de session fournie par le programme de recette est confrontée aux tables synthétiques `cloud4.login_scope`, `core.app_user`, `core.company_access`, `core.organization_member`. Le programme appelant doit être de confiance ; ce n'est pas une authentification HTTP réelle.

- Relecture complète de la pièce et de ses références, comparaison de l'empreinte exacte de RC02.3 avant toute écriture ; contrôle de l'analyste et de sa société.
- Création atomique de l'entête, des lignes et du lien unique, avec vérification après insertion. Débit/crédit exacts, auxiliaire, compte, projet et centre de coûts conservés. Référence et numéro de chèque pour les paiements. Origines des lignes et paramètres archivés dans le JSON du lien.
- Numéro provisoire V5D-I-ID ou V5D-P-ID, distinct de la numérotation officielle ; état exclusivement draft. Une seconde demande de même auteur, même pièce et même empreinte restitue le même brouillon si la source et le brouillon sont encore identiques. Sinon rejet, pas de réécriture automatique.
- Annulation du savepoint en cas d'erreur, même après insertion de plusieurs lignes. Le programme appelant reste responsable du commit externe. Pour une nouvelle transaction SQLite en mode historique, utiliser explicitement BEGIN IMMEDIATE avant l'appel ; ne pas contourner le contrôle de transaction physique.

## Contrat PostgreSQL candidat

`integrations/neutral/v5_rc024_commercial_drafts/00_LIAISON_CANDIDATE_RECETTE_ROLLBACK.sql` propose une table unique de provenance avec trois clés étrangères composites, trois contraintes uniques, contrat JSON, RLS sans politique et interdiction de mutation du lien. Ce fichier n'est PAS une migration de production. Il est gardé par une exigence de base Cloud4 vide et isolée et termine par ROLLBACK. Ne pas l'exécuter sur Neon de production, ni changer ROLLBACK en COMMIT. Aucune nouvelle table ne compte dans les 162 tables et 778 relations du modèle cumulatif de référence.

## Recette et limites

Exécuter `python tests/test_normalized_commercial_drafts_rc024.py` depuis la racine dans un environnement isolé avec les dépendances existantes. Voir RECETTE_LOCALE.json : 8 scripts réussis, dont 44 contrôles du nouveau service, sur données fictives. Cinq pièces, quinze lignes et cinq liens dans la fixture. SQLite ne permet pas de clés étrangères inter-schémas attachés : elles sont prévues dans le DDL PostgreSQL mais non testées physiquement. La concurrence entre plusieurs sessions n'est pas recettée. Aucun accès externe utilisé. Aucun rapprochement bancaire, affectation de paiement, cumul/plafond des avoirs ou fiscalité certifié. Aucun passage à la validation ou comptabilisation, aucun endpoint, aucune modification du build HTTP/frontend.

## Étape suivante

Installer/recetter sur un PostgreSQL jetable le contrat de provenance puis concevoir le service serveur de création avec identité de session, verrou de société et références, contrôle d'accès et révisions. Exécuter des tests de concurrence, de conflits, d'intégrité et de reprise. Ensuite étendre la transition brouillon vers soumission/validation humaine en conservant toutes les lignes et métadonnées et la numérotation officielle. Les critères de production restent inchangés, pas de GO production.
