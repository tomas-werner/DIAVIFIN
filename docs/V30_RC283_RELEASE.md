# DIAVIFIN V3.0 RC28.3 — Adaptateurs externes neutres

## Objet et statut
RC28.3 prolonge RC28.2 sans modifier le registre Sage historique, ni créer de nouvelle migration PostgreSQL. Il ajoute un **registre de réception et de contrôle de références externes**, non un connecteur natif ni une intégration complète d'Avialux. La future synchronisation reste conditionnée par les interfaces autorisées, les formats, les droits et l'environnement de recette. Sage est envisagé comme registre comptable officiel pendant la transition, non une décision définitive de maîtrise des données. Aucune IA. Exports Excel/CSV et architecture hybride maintenus comme cible globale.

## Utilisation
Dans le HTML autonome : Comptabilité générale > Adaptateurs externes (description seulement). Démarrer le backend local isolé, sélectionner un dossier autorisé, ouvrir `/workspace/{wid}/external-adapter` depuis le registre contrôlé. Utiliser uniquement des données fictives ou autorisées. Ne pas saisir de mot de passe, clé API ou secret.

Choisir système, dossier externe, exercice de preuve, type d'objet, identifiants externe et local, version positive et référence d'une preuve indépendante. Saisir les champs issus de la source externe, jamais les recopier depuis DIAVIFIN pour produire une fausse concordance. Un contrôleur distinct atteste la concordance ou rejette l'événement. Un écart, une source modifiée ou une correspondance ambiguë interdit l'attestation. La correction éventuelle de la pièce s'effectue dans son module habituel, puis un nouvel événement est fourni. Le rejet ne modifie pas la pièce. L'export JSON de contrôle contient les événements visibles à la dernière révision chargée ; ce n'est pas un format d'import natif.

## Contrat API neutre v1
Préfixe `/api/collab/workspaces/{wid}/external-adapter`. Authentification du pilote, accès complet au dossier, rôle éditeur ou contrôleur, habilitation spéciale `imports`, et droits de création sur la famille des imports pour les écritures. En-tête `X-DIAVIFIN-Request: workspace`. Révision actuelle obligatoire. `GET` : reçus, états, champs autorisés, exercices et candidats (1000 par type maximum). `POST /events` : réception avec `revision`, `year_id`, `event` ; exemple fictif `integrations/external/example_event.json`. `POST /reviews` : `revision`, `event_id` (ID du reçu DIAVIFIN), `event_sha256`, `decision` (`attest_match` ou `reject`), `evidence`, `confirm_independent=true`.

| Objet | Champs comparés exactement |
|---|---|
| accounting.account | code, name |
| accounting.journal | code, name |
| operations.party | code, legal_name, ice |
| operations.invoice | invoice_number, invoice_date, direction, invoice_kind, currency_code |
| treasury.payment | payment_reference, payment_date, currency_code, amount, direction, method |
| operations.fixed_asset | asset_code, name, acquisition_cost |
| sector.property_unit | unit_code, land_title |

Le contrat requiert l'ensemble des champs indiqués, valeurs textuelles ou nulles (montants : chaînes décimales non négatives, 4 décimales maximum, normalisées sans flottants). Chaînes vides assimilées à null, pas à zéro. Référence principale obligatoire. Aucune recherche approximative. La concordance d'un en-tête de facture ne valide pas ses lignes ou son TTC. Les pièces doivent déjà exister. La preuve est déclarée par l'utilisateur, pas authentifiée automatiquement par un logiciel tiers.

## Garanties et limites
- Identifiant d'événement unique par société du dossier, système et dossier externe ; rejeu identique sur révision actuelle retourne le même reçu sans mutation. Même identifiant, contenu différent : conflit.
- Versions strictement croissantes pour un objet externe ; décision précédente requise. Une seule décision par reçu, contrôle indépendant obligatoire.
- Correspondance attestée un à un par système, dossier, type et société ; les objets en attente peuvent être en conflit. Un dossier externe par système/société dans le workspace pilote : changement via future procédure de migration.
- Dossier Sage cohérent avec RC28.1 dans les deux sens ; cela ne prouve pas l'égalité des codes Sage natifs et des identifiants neutres.
- Snapshot de la ligne locale, empreinte SHA-256 et empreinte de reçu ; changement de la ligne locale signalé et attestation d'un reçu périmé bloquée. Les décisions historiques demeurent des preuves à leur date.
- Reçus protégés contre la modification et l'injection via l'API générique. L'empreinte n'est pas une signature externe, ni une protection contre un administrateur de base de données malveillant.
- Sérialisation via verrou et révision du workspace. Pilote limité à 1000 événements par workspace, à la taille du dossier et à une société par workspace. Pas de garantie d'unicité entre deux installations ou deux workspaces représentant la même société ; registre global à construire dans PostgreSQL normalisé. Pas de file d'attente réseau, webhook, retry réseau, API native, transfert de données, écriture métier ou comptabilisation automatique.
- Reçus stockés dans `imports.batch` du registre pilote, pas dans de nouvelles tables SQL normalisées. Les 145 tables et 713 FK déclarées précédemment restent inchangées. PostgreSQL réel, RLS et performances restent à recetter.

## Recette et suites
`python tests/test_external_adapter_rc283.py` : événements, rejeu, versions, conflits, droits, contrôle distinct, références métier, cohérence dossier Sage RC28.1, protection des reçus et restauration. `python tests/smoke_external_adapter_rc283.py` : navigateur synthétique, saisie, contrôle, export JSON, interface mobile et onglet local. Résultats effectivement exécutés dans `docs/TEST_RESULTS_RC283.json`. Fichiers privés MPI séparés de l'archive source.

RC28 natif : identifier édition/version et interfaces Sage, obtenir code/API/documentation autorisés d'Avialux et droits de réutilisation, inventorier fonctionnalités, définir maîtrise des champs et migration, bâtir correspondances natives et environnement isolé, gérer reprise sur incident, synchronisation bidirectionnelle et recette métier. Aucun accès réel à Sage ou Avialux dans cette livraison. Poursuivre RC29 sur les fonctions déjà indépendantes des connecteurs (FP&A, consolidation, analyse, reporting) sans déclarer RC28 terminé. RC30 : unification des passerelles, PostgreSQL, workflow paramétrable, autorisations, sécurité hybride et performance. Clôture officielle, ETIC, tableau de financement, cessions et affectation du résultat restent ouverts. NO-GO production.
