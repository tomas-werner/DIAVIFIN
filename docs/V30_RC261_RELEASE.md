# DIAVIFIN V3.0 — RC26.1 | SQL Architecture & Integrity

**Candidat de recette, NO-GO production.** Cette livraison reprend RC26 (y compris les fichiers MPI dans la distribution privée) et le référentiel de décisions validé. Aucune modification du registre officiel Sage, aucune bascule de stockage, aucune écriture Sage automatique. Le pilote reste canonique pour ses données contrôlées. La cible PostgreSQL normalisée reste une projection de recette.

## Décisions conservées

Voir `V30_DECISIONS_ARCHITECTURE.md` : multisociété et multisectoriel, workflow paramétrable, propositions comptables validées manuellement, droits par société/module/action/hiérarchie, infrastructure hybride, pas d'IA, exports Excel/CSV et objectif d'intégration complète d'Avialux. Sage reste le registre comptable officiel pendant la transition **comme hypothèse de conception**, à préciser avec le responsable comptable et les interfaces de l'édition utilisée. Aucun connecteur Sage sortant ni fusion Avialux n'est livré ici.

## Migration 020 : modifications du modèle normalisé

| Objet | Protection prévue par le DDL |
|---|---|
| `core.rc261_integrity_guard` | Ligne de sérialisation par société, verrou d'écriture pour les modifications des comptes, périodes et publications ; génération technique, aucun chiffre financier. |
| `accounting.rc261_account_parent` | Détection récursive de cycles, y compris les cycles indirects ; verrou par société. |
| `core.rc261_period_overlap` | Refus de chevauchements de périodes du même type standard dans le même exercice. Un mois peut coexister avec un trimestre ou une année. Les périodes custom restent autorisées ; les exercices qui se chevauchent restent à traiter selon les règles métier. |
| `accounting.rc261_posting_checks` | Comptes actifs/non supprimés, journal non supprimé, deux comptes distincts et numéros de lignes contigus à la comptabilisation. Les contrôles précédents de partie double, validation et clôture sont conservés. Le caractère mouvementable explicite et les contrepassations dans le registre officiel restent à préciser. |
| `operations.rc261_allocation_due_invoice_fk` (contrainte sur `operations.payment_allocation`) | FK composée société/facture/échéance ; interdit également un changement du parent de l'échéance qui invaliderait un lettrage existant. |
| `rc261_one_live_sale` / `rc261_one_property_payment` | Index uniques partiels : une vente non annulée par bien, un paiement non rejeté/non annulé utilisé une seule fois dans le registre immobilier. Les brouillons actifs réservent ; une ventilation légitime d'un paiement sur plusieurs biens nécessitera un modèle d'affectation distinct. |
| `rc261_notary_amount`, `rc261_notary_dates` | Si les deux valeurs sont connues, le reversement ne dépasse pas le reçu notaire et ne le précède pas. Les valeurs inconnues restent inconnues, pas de zéro artificiel. |
| `ledger_projection.seal` | Scellement explicite après insertion des lignes. Le manifeste ne peut pas être validé avant le sceau, même avec SET CONSTRAINTS ALL IMMEDIATE. Les ajouts après le sceau, mises à jour et suppressions sont refusés. |
| `ledger_projection.rc261_check_contents` | Recompte, égalité des totaux, écritures équilibrées et numérotation, contrepassation unique, inverse exacte par compte et ligne, pas de chaîne de contrepassations, chronologie. Les anciennes projections sont recontrôlées avant scellement pendant la migration. |
| `ledger_projection.rc261_seal` | Concordance des codes compte/journal et de l'exercice/date avec le référentiel au moment du scellement. Le nom historique de compte peut différer. |
| `ledger_projection.stamp_publication` | Refus des révisions anciennes ou répétées dans SQL ; l'idempotence de la passerelle renvoie déjà publié seulement si la révision identique est scellée et concordante. |
| `ledger_projection.seal` / RLS | Droit de lecture uniquement pour le login dédié à la société et au dossier affectés. La lecture API vérifie cinq tables RLS et exige le sceau. |

Six index ciblés (parent compte, facture/échéance, règlement, facture/avoir, banque) et trois index uniques partiels sont ajoutés. Pas d'ajout massif des candidates d'index de RC26 ; l'inventaire statique ne remplace pas EXPLAIN ANALYZE. Les clés composées nécessaires aux FK sont conservées, y compris celles qui pourraient sembler redondantes. L'inventaire statique du socle complet 0001/0002/009/010/016/017/018/019/020 indique 19 schémas, 144 tables, 709 FK, 262 index explicites, aucune référence structurelle invalide détectée par le parseur borné. Les fonctions PL/pgSQL, RLS et déclencheurs nécessitent le moteur réel.

## Installation en recette PostgreSQL

Préparer une instance PostgreSQL 16 neuve, base `diavifin_test_*`, compte administrateur **de recette**, données fictives. Installer le client psql et les dépendances `python -m pip install -r backend/requirements-postgres.txt httpx`. Configurer PGHOST, PGPORT, PGUSER, PGPASSWORD et PGDATABASE via environnement protégé. Ne jamais utiliser un compte ou une base de production.

```bash
export DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST=1
bash database/recipe_ledger_rc26.sh
```

Cette recette exécute la fondation, les migrations et tests antérieurs, puis 019, 020, les tests de la passerelle, les scénarios SQL et la concurrence. La CI `.github/workflows/recipe.yml` contient également la chaîne. Aucun job GitHub exécuté ici. Sur une copie isolée déjà à RC26, la migration 020 doit être appliquée seule après sauvegarde, puis les tests synthétiques sur une base dédiée. Les anomalies anciennes arrêtent la migration ; ne pas corriger ou supprimer silencieusement les données. Le compte opérateur de recette doit avoir les droits requis sur la nouvelle table de sérialisation et sa fonction ; les droits d'un futur service d'écriture de production restent à spécifier. Le code impose l'existence de `ledger_projection.seal` ; ne pas associer l'ancienne cible 019 seule avec la nouvelle passerelle. Les transactions concurrentes peuvent être rejetées ou nécessiter une relance après contrôle de la révision. Ne pas relancer automatiquement une transaction de comptabilisation.

Les tests `database/RC261_integrity_test.sql` et `tests/test_integrity_concurrency_rc261.py` couvrent notamment les cycles de comptes, les chevauchements, les écritures invalides, une échéance déplacée, les doubles ventes et paiements, le notaire, le manifeste vérifié trop tôt, la fausse contrepassation, les ajouts tardifs, l'immuabilité, les révisions anciennes, deux connexions concurrentes et l'isolation du sceau. Leurs fixtures sont fictives ; la seconde recette laisse des enregistrements synthétiques dans la base jetable. Leur exécution réelle n'a pas été possible dans cet environnement (PostgreSQL et psycopg absents). Le test SQLite n'émule pas PL/pgSQL ni RLS.

## Données MPI et interface

HTML générique `DIAVIFIN.html` sans données réelles ; HTML privé `DIAVIFIN_MPI.html` et dossier `private/` seulement dans l'archive confidentielle. Les quatre sources d'origine 2023–2026 (10 380 lignes, 109 comptes distincts, 238 références pièce absentes) sont conservées. 2026 arrêté au 30 septembre. Le serveur pilote peut importer sur un dossier neuf isolé et ne poste pas les historiques Sage. Menu Comptabilité > Relations SQL et Recette V3.0 : nouvelles protections et limitations. Les états reconstruits restent indicatifs, non validés CGNC/PCSI. Ne pas publier les fichiers privés sur un dépôt public ni un hébergement de démonstration.

## Suite prioritaire

1. Exécution de la chaîne PostgreSQL 16 complète, confirmation de chaque trigger et contrainte, RLS, concurrence et restauration ; correction des erreurs réelles avant toute production.
2. RC26.2 proposée : plafonds cumulés des paiements/avoirs/échéances et rapprochements bancaires, contrôle des changements de leurs parents, dates/devises/sens, tests à deux transactions ; diagnostic des anomalies historiques. Ajouter des liens typés pièce métier -> proposition comptable avec clé d'idempotence et preuve de validation. Ne pas confondre réservation de capacité et règlement effectif.
3. Réconcilier la passerelle générale (19 tables métier observées dans RC26) et la projection comptable spécifique ; la migration 020 ne les fusionne pas. Définir les droits du service normalisé et le stockage canonique sans double écriture. Vérifier la précision monétaire (Sage 4 décimales, pilote comptable 2), les périodes/fiscalité, les statuts, le plan mouvementable et le traitement des contrepassations officielles.
4. RC27 : référentiel CGNC/PCSI et mapping validés sur états officiels, modèles comptables proposés et non postés automatiquement, TVA, amortissements, clôture, états et rapprochements Sage. Le référentiel complet ne peut pas être certifié sur les seuls journaux MPI.
5. RC28 : cycle commercial, immobilier/notaire, synchronisation Sage avec accusés et contrôle anti-doublon, intégration complète Avialux après accès aux sources et licence. Édition Sage et code source Avialux non fournis à ce stade.
6. RC29–RC30 : reporting et exports Excel/CSV, architecture hybride, capacité (effectifs/volumes à définir), droits, workflows paramétrables, formation, sécurité et recette finale. V3.0 uniquement après réception écrite IT/finance/direction.

## Résultats effectivement obtenus

- Recette rapide locale : 44/44 scripts (Python/SQLite, Node et contrôles statiques), dont les deux assertions de version corrigées. Le rapport de recette a été généré avant l'établissement du manifeste final ; son champ d'empreinte désigne le manifeste hérité de RC26, pas la signature du ZIP RC26.1.
- Tests complémentaires : les deux HTML et leurs onglets Relations SQL / Recette V3.0, contrôles de largeur mobile, restauration d'un dossier privé MPI neuf, régénération et contrôle exact des quatre fichiers sources (10 380 lignes), refus de doublon et de référence inter-société dans le modèle SQLite. Les données Sage ne sont pas repostées.
- PostgreSQL/psycopg : indisponibles. Tests réels 020, PL/pgSQL, RLS et concurrence **non exécutés**. Ni certification réglementaire ni validation de production.
