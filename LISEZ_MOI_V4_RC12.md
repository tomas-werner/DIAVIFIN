# DIAVIFIN V4.0 RC12 — Échanges Sage contrôlés

**Recette exclusivement sur données synthétiques.** Le pilote de 19 tables reste la source opérationnelle. Le modèle SQL normalisé de 150 tables reste une cible de recette. Aucun connecteur Sage natif, transfert réseau Sage, comptabilisation officielle, réémission automatique ou bascule de production n'est activé.

## Parcours utilisable

1. Dans le dossier collaboratif, ouvrir Comptabilité générale → Centre d'intégration Sage. Import Sage V4 (TXT/TSV historique) et sa distribution de brouillons continuent de fonctionner indépendamment.
2. Le préparateur sélectionne des écritures locales approuvées, vérifie le mapping compte/journal et l'absence de doublon côté Sage, puis prévisualise et réserve le lot. Récupérer le JSON neutre (ou CSV de revue). **Ce n'est pas un format d'import Sage natif.**
3. Un opérateur autorisé réalise l'échange dans son environnement Sage selon un adaptateur validé. Préserver la correspondance explicite entre identifiants locaux et externes; ne pas déduire une identité d'un libellé ou d'un montant seul. Un lot réservé ou téléchargé ne prouve aucun transfert. En cas d'incertitude, vérifier Sage avant toute reprise.
4. Un contrôleur distinct charge une extraction indépendante transformée au format neutre. Il peut utiliser le JSON existant ou le nouveau CSV UTF-8 à séparateur point-virgule. Le modèle d'en-têtes est téléchargeable dans le centre, et fourni dans `integrations/neutral/sage_return_v4.csv`.
5. En mode CSV, documenter la preuve indépendante, cocher la confirmation, cliquer sur Diagnostiquer le retour puis, uniquement si toutes les lignes concordent, enregistrer le rapprochement. Une modification du texte, du lot ou de la révision invalide la prévisualisation; refaire le diagnostic.

## Contrat CSV v1

13 colonnes exactes, dans n'importe quel ordre. Aucun en-tête dupliqué, aucune ligne supplémentaire ou incomplète. Les valeurs sont des chaînes; les identifiants à zéros initiaux restent des chaînes. Montants décimaux avec point, sans séparateur de milliers, conformes au moteur comptable existant. Date ISO AAAA-MM-JJ. Les champs auxiliaires, chèque, lettrage et date de pièce peuvent être vides uniquement si la source préparée ne renseigne pas ce champ. Le rapprochement compare les champs du contrat, pas l'intégralité des attributs Sage (notamment libellé, axes analytiques et informations de validation externes). Ne pas copier le lot préparé comme retour indépendant. Maximum 1 Mio de texte UTF-8 et 1 000 lignes par retour. Pas de XLSX natif pour cette fonction.

Le modèle contient les noms `source_line_id;external_entry_id;external_line_id;date;journal;account;piece;debit;credit;auxiliary_code;cheque_number;matching_code;piece_date`. Les identifiants externes doivent être obtenus d'une source indépendante, pas inventés. Le CSV doit provenir d'un adaptateur ou d'une préparation humaine contrôlée; le format n'est pas celui d'un export standard Sage.

## Architecture et intégrité

- `backend/sage_exchange.py`: service de réservation et rapprochement existant réutilisé; classification de l'exportabilité partagée avec la supervision. Une contrepassation est exportable avec l'original sélectionnable du même exercice ou après attestation de l'original. Les écritures provenant de Sage restent non réexportables.
- `backend/sage_supervision.py`: deux routes supplémentaires protégées, `return-file-preview` et `return-file-reconcile`. Chaque route verrouille le dossier à la révision demandée, vérifie le rôle et la politique d'import; le contrôleur est distinct du préparateur. Le diagnostic calcule une empreinte liée à l'acteur, au lot, au texte et à la révision. L'enregistrement recalcule et compare cette empreinte dans la transaction avant de réutiliser le validateur de rapprochement.
- Reçu immuable `imports.batch` (type `integration.sage_reconciliation.rc281`) : les nouvelles confirmations CSV stockent le format, le SHA-256 du **texte UTF-8 soumis** (le navigateur peut normaliser les fins de ligne), le SHA-256 des lignes canoniques et leur nombre. L'original binaire n'est pas archivé par ce parcours; conserver l'extraction indépendante dans le coffre documentaire selon le processus interne. L'empreinte n'est pas une signature Sage ni une preuve de comptabilisation. Les anciens reçus JSON restent compatibles.
- `backend/external_adapter.py`: contrôle unique des réservations d'identité sur réception unitaire ou par lots, y compris les événements en attente. Un rejet ne réserve pas de nouvelle identité; les liaisons déjà attestées restent protégées. Les conflits historiques ne sont pas corrigés silencieusement et nécessitent une revue.
- `frontend/sage_exchange.html`: import CSV, modèle, diagnostic obligatoire en CSV, invalidation lors des modifications, compteurs distincts pour écritures approuvées importées de Sage, exportables, contrepassations bloquées, lots en attente et rapprochés. Le champ API historique `unreserved` reste disponible mais ne représente pas l'exportabilité.
- Aucune nouvelle table ni migration. Les reçus d'échange et leurs historiques restent dans le pilote, avec les mêmes habilitations et contrôles de restauration. Ils ne sont pas encore migrés vers la cible relationnelle. Les 51 profils PostgreSQL existants restent à exécuter. Ne pas utiliser de données réelles tant que la recette et la décision de bascule n'ont pas abouti.

## Connecteur natif à préparer

L'édition exacte, la version, le mode d'hébergement et les interfaces autorisées de Sage ne sont pas connus. Le contrat neutre ne remplace pas un connecteur natif. Pour le futur adaptateur: obtenir les accès légitimes et la documentation de l'édition retenue, tester sur une société fictive, établir une table de correspondance stable (dossier, exercice, entrée, ligne), prévoir un journal des tentatives et un contrôle de l'état distant avant toute réémission, valider la couverture et les règles de correction/contrepassation. Ne jamais transmettre un lot déjà importé à nouveau sans preuve indépendante de son état. Les secrets Sage ne doivent pas être placés dans le navigateur ou Git. Aucune variable `.env` Sage supplémentaire n'est utilisée à ce stade.

## Recette locale

`python tests/test_sage_sync_v4rc12.py` : réception unitaire/lot, idempotence, CSV strict, différences, retours incomplets, identités externes, preuve, révision, contrôleur indépendant, contrepassations, restauration.
`python tests/smoke_sage_sync_v4rc12.py` : Chromium avec transport FastAPI de recette, modèle, chargement, diagnostic, invalidation, enregistrement et largeur mobile.
`python tools/audit_cloud7.py` : inventaire statique SQL/API et cohérence des relations.
Voir `docs/V4_RC12_TEST_RESULTS.json` pour la liste effective des tests, y compris les parties ignorées. Aucune connexion Neon, Cloudinary ou Sage réelle n'a été exécutée.
