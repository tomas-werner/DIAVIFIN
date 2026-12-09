# DIAVIFIN V5.0 RC05.5 — Interconnexion des fenêtres du pilote

**NO-GO production.** Le nouveau centre est un service de lecture transversal du registre pilote. Il ne rend pas les moteurs normalisés V5 exécutables depuis les routes HTTP, ne change pas les tables SQL et ne déclenche aucune migration Neon. L'identité du build historique reste 4.0-rc22.

## Utilisation

1. Ouvrir le dossier collaboratif, puis « Interconnexion des modules », directement ou depuis l'espace de travail (38 fenêtres recensées). Les quatre postes et le centre des formulaires disposent d'un lien retour.
2. Choisir un exercice. La date de fin sert de coupure commerciale ; cela ne signifie pas que l'exercice est clôturé ni que les données futures sont attestées.
3. Facultatif : sélectionner un scénario et une période de cet exercice, budget ou forecast, et le périmètre approuvé ou travail. Un scénario de travail ne devient pas approuvé.
4. Facultatif : sélectionner un reçu RC15 couvrant exactement l'exercice. Cliquer sur Calculer la revue. Toutes les restitutions proviennent d'une même révision verrouillée et d'une seule société.
5. Examiner les écarts et ouvrir les fenêtres détaillées. Les paramètres pris en charge sont transmis (exercice, coupure, budget, reçu). Les fenêtres recalculent sur la révision courante et leurs propres droits, pas sur un instantané historique immuable.

## Sources et précautions

- Journal : moteur RC22 historique, écritures contrôlées approuvées sur l'exercice complet. Les écritures non contrôlées ne sont pas intégrées au total. Aucun total monétaire si aucune écriture approuvée.
- Encours commerciaux : moteur business_cycle, situation cumulative à la coupure à partir de l'état actuel ; ne pas assimiler à un chiffre d'affaires annuel. Groupes direction/devise ; aucune conversion, aucun cumul entre modules.
- Traçabilité : moteur cycle_trace, références explicites, alertes documentaires et états actuels. Ce n'est pas une preuve de rapprochement bancaire ou de lettrage physique.
- Registres opérationnels : compteurs de fiches actives sur tous exercices et statuts. Pas de cumul implicite des marchés ou décomptes.
- Budget/réalisé : moteur analytique historique, même période et axes exacts, montants comparables uniquement. Les lignes non rapprochées sont distinctes.
- États financiers : reçu analytique RC15 reconstitué et vérifié par le moteur historique, non publié. Aucun remplacement de la balance source par le journal.
- Comparaison journal/balance : rapprochement par identifiant exact du compte, soldes nets d'ouverture et de clôture et mouvements débit/crédit séparés. Les quatre états sont concordance, écart, journal seul, source seule. Un compte absent n'est pas réputé nul ; une égalité du solde net ne masque pas des mouvements différents. Une concordance observée ne certifie pas l'exhaustivité des données.
- API GET uniquement, garde de lecture intégrale, contrôle de révision, en-têtes no-store, aucun SQL libre, pas de mutation métier. L'empreinte du rapport atteste son contenu de recette, pas sa certification comptable.

## Recette et limites

Consulter docs/v5_rc05_5/RECETTE_LOCALE.json. Données fictives, SQLite pilote et Chromium avec transport TestClient (pas de navigation réseau réelle). Tests d'accès, révision, parité avec moteurs historiques, écarts par compte, lien de contexte, mobile. Le moteur PostgreSQL RC05.4 reste non validé physiquement. Aucune intégration HTTP des moteurs normalisés de coûts, stocks, marge, financement et prévisions ; ces services restent à raccorder après validation de leur exécution et des droits. Pas de synchronisation Sage réelle. Pas de recette générale. Le kit SQL RC03.4 est inchangé ; le kit RC05.4 demeure strictement local.

## Suite

RC05.5 livre l'interconnexion du registre pilote, pas la clôture de toute la phase RC05. Avant RC06 : valider physiquement PostgreSQL, adapter les moteurs normalisés, vérifier la parité et la séparation des sociétés. Préparer la migration en recette isolée, sauvegarde, réconciliation et rollback, sans bascule de production implicite.
