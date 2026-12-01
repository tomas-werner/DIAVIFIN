# DIAVIFIN V4.0 RC6 - Registre documentaire TVA

**Recette uniquement - production non autorisee.** Ce lot prolonge RC5. Il reutilise les factures existantes, les recus d'importation et les moteurs fiscaux deja presents. Aucune migration ni variable `.env` nouvelle. Sauvegarder le projet, les donnees et les cles de chiffrement avant installation. Utiliser des donnees fictives jusqu'a validation de la recette reelle.

## Parcours

1. Depuis le Centre des importations, importer les tiers puis les factures détaillées (CSV UTF-8), comme en RC3. Le resultat des creations propose maintenant un lien vers le registre TVA documentaire.
2. Ouvrir le référentiel comptable et fiscal, section « Registre documentaire TVA ». Choisir un exercice si plusieurs existent. Le registre se charge automatiquement pour l'exercice unique ou celui transmis par le lien d'import. Filtrer les dates et actualiser.
3. Examiner les montants HT, TVA documentaire et TTC, le tiers, la piece, le statut et la reference de provenance. Les brouillons, soumis et revus sont groupes separement des documents approuves et cohérents. Les avoirs documentes sont signes négativement. Les pieces bloquees n'entrent pas dans les totaux ; aucune absence n'est remplacée par un zéro.
4. Exporter les factures, le détail par taux source et les anomalies en CSV. Une nouvelle révision du dossier ou une empreinte differente invalide l'export. Recharger la page pour obtenir une révision actualisée.
5. Pour poursuivre le rapprochement comptable, utiliser les contrôles du référentiel existant : profil documente, affectation explicite des règles, comptes TVA de facturation et provenance de l'écriture. Les écritures Sage sans lien explicite vers une facture ne sont pas automatiquement rapprochees sur le seul montant.
6. Utiliser ensuite la simulation d'exigibilité et le rapprochement documentaire du brouillon de déclaration existants. Fournir les justificatifs, le régime, les règlements effectifs et les decisions de deduction requis. Ces moteurs conservent leur périmètre restrictif ; ils ne certifient pas une déclaration fiscale.

## Architecture et nettoyage

- `backend/vat_register.py` derive la vue des factures du registre pilote, sans stocker une copie fiscale redondante. Les droits et le verrou de revision sont ceux du dossier collaboratif.
- `backend/business_cycle.py` centralise le calcul decimal des montants de ligne (HT apres remise, TVA et TTC) reutilise par `commercial_import.py` et `accounting_reference.py`. Les conventions de precision existantes sont conservees.
- `frontend/accounting_reference.html` affiche le registre et permet les exports. `frontend/import_center.html` donne acces a la vue depuis un import de factures.
- Le modele normalise declare `tax.vat_detail` vers `operations.invoice_line`, `treasury.payment`, `core.period` ; `tax.return_header` vers `tax.obligation` et `core.period`. Ces cinq relations composites comprennent `company_id`. La RC6 ne cree pas de lignes fiscales d'exigibilite ou de declarations dans ces tables : le registre documentaire n'est pas un journal fiscal certifie.
- Les 19 tables du registre pilote restent la source active ; le modèle normalise (150 tables, 727 clés etrangeres, 304 index explicites) reste la cible. L'audit statique ne remplace pas l'execution PostgreSQL.

## Limites

Devise de base MAD, 5 000 pieces et 10 000 lignes détaillées maximum dans une requete. Les imports directs XLSX/PDF, les rapprochements Sage sans provenance explicite, les déclarations legales et la certification des droits a deduction restent hors périmètre. Aucun nouveau taux ni regle fiscale legale n'a ete introduit. Les taux du registre sont ceux déclares dans les factures. Les montants sont documentaires, et non de la TVA exigible ou récupérable légalement établie. Les droits des membres a accès filtre restent limites aux voies prevues par le projet. Aucun accès a Neon, Cloudinary ou Sage privé n'a ete utilise pour les tests.

## Recette

`docs/V4_RC6_AUDIT.json` contient l'audit des declarations SQL, du frontend et du backend. `docs/V4_RC6_TEST_RESULTS.json` contient les resultats des 14 scripts cibles (dont trois tests Chromium). Les fixtures sont synthetiques et SQLite local est utilise pour les tests serveur. PostgreSQL reel reste a recetter. Le script `python tools/verify_release.py` verifie le manifeste de l'archive extraite. Pour relancer les nouveaux tests :

```bash
python tests/test_vat_register_v4rc6.py
python tests/smoke_vat_register_v4rc6.py
python tests/test_vat_reconciliation_rc317.py
python tests/test_vat_timing_rc319.py
python tests/test_cloud7_architecture.py
```
