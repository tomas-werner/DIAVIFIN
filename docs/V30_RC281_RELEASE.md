# DIAVIFIN V3.0 RC28.1 — Centre d'intégration Sage

**Candidat de recette, NO-GO production.** Reprise vérifiée de l'archive privée RC27.5 (425 fichiers hachés + manifeste). L'architecture conserve les 145 tables et 713 clés étrangères recensées dans le modèle normalisé RC26.2. Aucun nouveau DDL ni changement de schéma du pilote. Le centre utilise les reçus protégés de `imports.batch` dans le registre collaboratif existant ; il n'est pas encore relié au modèle PostgreSQL normalisé. Les décisions V3.0 restent applicables : Sage synchronisé, validation humaine, multisociété et multisecteur, droits fins, architecture hybride, exports Excel/CSV et pas d'IA.

## 1. Accès et périmètre

- HTML autonome : Comptabilité générale > Synchronisation Sage. Présentation du circuit uniquement ; aucun lot ni envoi réel depuis le fichier. Les quatre extractions historiques privées MPI restent distinctes, sans reposting.
- Serveur : démarrer localement selon le README, ouvrir un dossier collaboratif autorisé puis Comptabilité générale > Synchronisation Sage. L'import Sage contrôlé RC11 reste disponible séparément. Écritures non contrôlées, brouillons, soumissions et historiques Sage exclus du nouveau service.
- Ne pas utiliser sur une base de production ; aucun accès réseau externe à Sage, aucune clé ni authentification de Sage. Le JSON neutre est **un contrat d'échange DIAVIFIN**, pas un fichier natif importable dans Sage. Le CSV est un document de revue, avec protection des cellules interprétables comme formules ; importer ses codes comme texte pour conserver les zéros initiaux. Aucun import de ce CSV dans Sage n'est validé.

## 2. Préparer un lot

1. Choisir les écritures contrôlées et approuvées dans le pilote pour un exercice et une société MAD. Limites : 100 écritures et 1 000 lignes par lot ; la liste écran affiche jusqu'à 1 000 candidats. Les écritures déjà réservées ne sont pas proposées à nouveau.
2. Saisir l'identifiant du dossier externe et la référence documentée du plan de correspondance. Pour chaque compte et journal utilisé, confirmer un code externe explicite. Le mapping est un-à-un et stable sur les lots successifs du même dossier pilote. Les propositions d'identité ne certifient pas un mapping Sage. Un changement de destination ou de mapping historique exige une procédure de migration non fournie. Confirmer le contrôle manuel de non-duplication par rapport à Sage.
3. Prévisualiser le lot. La révision du dossier, l'acteur, la sélection, la destination, le mapping, les identifiants internes, les valeurs et la provenance sont hachés. La prévisualisation ne réserve rien. Toute modification du formulaire ou de la révision invalide la sauvegarde. Figer et réserver le lot. Un nouvel appel de création pour une écriture réservée est refusé ; retrouver le lot existant. Une contrepassation doit être sélectionnée avec son original ou après rapprochement attesté du lot original.
4. Télécharger à nouveau le même JSON ou le CSV de revue à partir de l'identifiant du lot. Ne pas confondre un téléchargement avec un envoi ou un import réussi. Il n'existe pas de fonction de suppression, d'annulation, de libération des réservations ni de réémission automatique. En cas d'incertitude sur un import externe partiel ou échoué, bloquer et effectuer un rapprochement manuel avant toute tentative de reprise. Aucun envoi Sage n'est effectué par DIAVIFIN RC28.1.

## 3. Contrat neutre et retour indépendant

Le JSON exporté contient `package_id`, `schema`, `kind`, `company_id`, `year_id`, `source_revision`, `actor_id`, `target_dossier`, `mapping_reference`, `currency`, `accounts`, `journals`, `entry_hashes`, `lines`, `sha256`. L'empreinte porte sur l'objet du lot sans `package_id` ni `sha256` (JSON UTF-8 compact, tri des clés, Unicode non échappé). Les lignes conservent les identifiants source d'écriture, ligne, compte et journal, le code compte source, la date, numéro, pièce, libellé, codes externes, montants décimaux, auxiliaire, chèque, lettrage, date de pièce et lien de contrepassation. Les libellés, identifiants et mapping sont conservés ; la comparaison du retour porte sur les champs énumérés ci-dessous, pas sur l'intégralité des champs de Sage.

Le retour est un **tableau JSON normalisé**, préparé à partir d'une extraction indépendante réelle du dossier cible, avec une association explicite et vérifiée des identifiants de lignes. Aucun appariement approximatif par numéro de pièce. Ne pas produire le retour en recopiant le fichier préparé. Exemple strictement fictif d'une ligne (un lot réel doit contenir toutes les lignes) :

```json
[
  {
    "source_line_id": "ID-LIGNE-DIAVIFIN",
    "external_entry_id": "EXT-001",
    "external_line_id": "001",
    "date": "2026-03-01",
    "journal": "VT",
    "account": "3421",
    "piece": "FACT-001",
    "debit": "100.00",
    "credit": "0.00",
    "auxiliary_code": "",
    "cheque_number": "",
    "matching_code": "",
    "piece_date": ""
  }
]
```

Les champs supplémentaires ne sont pas acceptés. Les champs auxiliaire, chèque, lettrage et date de pièce peuvent être omis uniquement s'ils sont vides dans le lot. Les montants sont comparés exactement au centime, après normalisation décimale. Date, compte, journal, pièce et champs documentaires ci-dessus doivent concorder exactement. Une écriture source correspond à un seul identifiant externe et inversement ; les numéros de ligne externe doivent être distincts au sein de chaque écriture. Les identifiants externes d'écriture déjà rapprochés sont réservés dans le même dossier pilote. Si un identifiant externe n'est unique qu'à l'intérieur d'un exercice Sage, définir avant échange un identifiant externe qualifié stable. Les différences de casse, de codes auxiliaires ou de format nécessitent une transformation documentée propre à l'édition de Sage, non disponible actuellement.

Le contrôleur, distinct du préparateur, renseigne la référence de preuve, atteste son indépendance et enregistre le rapprochement. Retour incomplet, doublon, écart ou empreinte différente : rejet de la transaction entière. Le reçu est immuable et référence l'empreinte du lot, les lignes rapprochées et l'acteur. L'état **rapproché (attesté)** ne signifie pas comptabilisé officiellement ; l'indépendance de l'extraction est une attestation humaine et n'est pas vérifiable par le logiciel sans intégration Sage. Les justificatifs restent à archiver dans un espace protégé. Aucun posting, aucun mouvement Sage et aucune fusion des balances historiques.

## 4. API, sécurité et stockage

Préfixe `/api/collab/workspaces/{wid}/sage-exchange` :

| Méthode | Route | Fonction |
|---|---|---|
| GET | `/` (sans slash final) | Candidats et historique des lots dans le dossier autorisé |
| POST | `/preview` | Aperçu et empreinte, sans écriture |
| POST | `/packages` | Lot immuable et réservation dans une transaction |
| GET | `/packages/{pid}?format=json` ou `csv` | Téléchargement contrôlé d'un lot existant |
| POST | `/reconcile` | Retour complet et preuve, contrôleur distinct |

Le service applique le verrou transactionnel et la révision optimiste du dossier, les droits de lecture complète, les rôles éditeur/contrôleur, le droit spécial imports et la permission de création du formulaire d'import lors d'une politique d'écriture restreinte. Les reçus sont protégés par le garde de toutes les écritures génériques et les empreintes/revisions sources sont vérifiées à la restauration. Le statut interne de ces reçus est `draft` : l'état d'échange est dérivé de la présence du reçu de retour, jamais d'un statut d'écriture officielle. Le schéma physique ne garantit pas encore l'unicité d'un dossier Sage entre deux dossiers DIAVIFIN distincts ; réserver un dossier DIAVIFIN par société/dossier Sage et définir une liaison centrale avant production. Les réservations sont locales au registre pilote, pas à Sage. Les règles de concurrence réelle PostgreSQL et les performances de vérification des reçus ne sont pas testées. Ne pas exploiter les fichiers sur un réseau ou environnement non autorisé.

## 5. Recette et suite

Voir `docs/TEST_RESULTS_RC281.json`. Tests synthétiques SQLite/API et Chromium ; import privé MPI contrôlé localement. Les 28 scripts ciblés ont réussi. L'édition exacte de Sage, son format d'import/export, le compte maître, les procédures de retour, de résolution d'anomalies, d'annulation et de reprise, et les interfaces autorisées restent à confirmer. Aucune connexion réelle ni recette PostgreSQL effectuée. L'intégration native Avialux nécessite ses sources et ses droits de réutilisation. La clôture officielle, les cessions et annexes réglementaires restent ouvertes après RC27.5.

**Suite proposée : RC28.2** rapprochement des cycles achats/ventes/banque, immobilier/notaire, puis liaison contrôlée des identifiants et preuves entre les modules ; RC28.3 adaptation native Sage et intégration Avialux conditionnées aux informations nécessaires. RC29 reporting et Financial Intelligence ; RC30 architecture hybride, sécurité, recette et décision de mise en service V3.0.
