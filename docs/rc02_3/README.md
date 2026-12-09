# DIAVIFIN V5.0 RC02.3 — Prévisualisation commerciale normalisée

Livraison additive à RC02.2, au 8 décembre 2026. Le moteur historique RC27.1 du registre pilote reste inchangé. Ce nouveau composant lit les tables normalisées V5 pour calculer des contreparties prévisionnelles et conserver la provenance par identité, révision et empreinte SHA-256. Il ne crée ni route HTTP, ni écriture, ni droit, ni migration. Le numéro de build HTTP et frontend reste historique.

## Comportements testés

- Factures de vente et d'achat multilignes : comptes explicites sur les lignes et compte auxiliaire du tiers obligatoire ; aucune déduction des taux de TVA. Compte TVA explicite, regroupement par axes analytiques ; lignes de base séparées. Avoir : vérification de l'identité de la facture d'origine, inversion du sens.
- Règlements effectifs déclarés, en caisse ou banque, et avances clients/fournisseurs : compte de trésorerie paramétré, rôle du tiers, journal, date de dénouement, référence, numéro de chèque obligatoire lorsque pertinent. Ni rapprochement ni réalité bancaire certifiés.
- Société explicitement autorisée par le programme appelant, CGNC et MAD exclusivement, comptes actifs et validés, tiers et pièces validés, période et exercice ouverts. Montants exacts au centime ; rejet des écarts sans arrondi implicite. Vérification des projets et centres de coûts. Pas d'imputation comptable automatique sans paramétrage.
- Contrôle conservateur de collision sur référence de pièce ou document source au sein de la société ; l'absence de collision ne prouve pas l'absence de doublon (notamment Sage). Confirmation humaine exigée, pas de contrôle Sage réel.
- Résultat `preview_only` distinct des contrats de soumission/validation. Empreinte de toutes les références et lignes lues ; une révision modifiée change l'empreinte. Aucun droit de comptabiliser, aucune écriture en base.

## Exécution locale

Depuis la racine, installer les dépendances de recette historiques dans un environnement isolé et exécuter :

```sh
python tests/test_normalized_commercial_proposals_rc023.py
python tests/test_accounting_proposals_rc271.py
python tests/test_cycle_trace_rc282.py
python tests/test_normalized_commercial_references_v5alpha.py
python tests/test_v5_form_contract.py
python tests/test_v5_rc02_audit.py
```

La première recette utilise SQLite exclusivement en mémoire, avec des projections synthétiques du modèle SQL ; elle vérifie aussi les colonnes utilisées contre le catalogue SQL cumulatif. Elle ne prouve pas la conformité PostgreSQL, les performances, la politique RLS ou la sécurité de production. Les cinq autres scripts vérifient les comportements existants. Voir `RECETTE_LOCALE.json` pour les résultats de cette exécution.

Le module `backend.normalized_commercial_proposals.preview(conn, authorized_company_id, request)` est un composant de recette non exposé. L'appelant doit avoir déterminé lui-même la société autorisée et ouvrir une transaction. Il n'accepte que SQLite en mémoire ou le PostgreSQL local jetable historique, en lecture seule et en isolation repeatable read/serializable. Le PostgreSQL local n'a pas été exécuté ici. Ne pas importer ce module dans une route HTTP sans concevoir et recetter l'autorisation, le contrôle d'accès, la gestion d'erreur et la limitation de ressources.

## Travaux restants (RC03–RC05)

1. Recetter la lecture sur PostgreSQL physique et confirmer l'application du plan CGNC pour les sociétés concernées.
2. Concevoir une liaison persistante exacte pièce-écriture, avec clé unique par société et pièce, verrou de concurrence et relecture transactionnelle des révisions avant création du brouillon. Une référence textuelle ne remplace pas cette liaison.
3. Définir les règles de cumul et de plafond des avoirs, les imputations analytiques, la TVA par régime, les règlements multidevises, les affectations aux factures et la prévention de doublons Sage. Cette livraison n'en certifie aucun.
4. Raccorder la prévisualisation et la création contrôlée du brouillon aux fenêtres existantes, puis réutiliser le circuit humain d'approbation. Étendre le contrat de journal actuel pour la provenance, les auxiliaires et les axes sans les perdre. Vérifier la révision et l'empreinte à chaque transition.
5. Recetter les transactions, la concurrence, le refus intersociété, les droits et la reprise sur échec. Aucun GO production sur cette livraison ; les 4/41 étapes validées historiques ne sont pas artificiellement augmentées.

Aucun accès Neon, Cloudinary ou Sage n'a été utilisé. Le kit SQL RC02.2 reste applicable et inchangé (aucune migration supplémentaire).
