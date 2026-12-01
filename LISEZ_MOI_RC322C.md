# DIAVIFIN V3.0 - RC32.2C | ETIC et annexes

**Candidat de recette locale. NO-GO production.** Registre pilote maître, projet généraliste, fixture MPI privée facultative.

## Périmètre livré

Papier de travail annuel en MAD (modèle général CGNC confirmé par l'utilisateur). Réutilise un reçu RC15 recontrôlé à chaque calcul : preuve, lignes figées, balance source et mapping ; vérification du périmètre société et de la révision. Les profils comptables documentés autres que CGNC général sont refusés pour ce lot. Un reçu analytique peut provenir d'une source non approuvée, affichée comme telle. Il ne s'agit pas de l'ETIC officiel.

- B2 : comptes 22/23, immobilisations corporelles/incorporelles ; B2 bis : 282/283 ; B5 : 15/45/29/39/49/59. Soldes orientés selon le sens normal du compte. Augmentations et diminutions déclarées, comparées séparément aux mouvements dans le sens normal et inverse de la balance. Contrôle ouverture + augmentations - diminutions = clôture, plus contrôle brut des deux directions. Ne déduit ni acquisitions, ni cessions, ni dotations réelles, ni virements internes ; une ventilation réglementaire détaillée reste nécessaire. Solde anormal signalé.
- B6 (342) et B7 (14/441) : ventilation déclarée par compte (échu à la clôture, non échu à un an au plus, non échu à plus d'un an, indéterminé) ; somme rapprochée au solde orienté. Échéances indéterminées signalées même si somme concordante. Il ne s'agit pas d'une balance auxiliaire exhaustive des tiers ni de la ventilation réglementaire de toutes les créances/dettes.
- A1, A2, A3, B8, B9, C2 : texte et référence documentaire. Pas de validation indépendante des justificatifs. Zéros explicites, absence de données distinguée de zéro. Les comptes hors périmètre et les annexes non implémentées sont exportés. Aucune absence de compte n'est assimilée à un état néant.
- API POST `/api/collab/workspaces/{wid}/financial-analysis/etic` et `/etic-export` : contrôle de révision et droits du dossier via `indexed_read`, réconciliation déterministe Decimal, export CSV protégé contre les formules dans les champs textuels ; recalcul/empreinte obligatoire avant export. Aucune modification du dossier métier. Les déclarations ne sont pas persistées : exporter le papier de travail avant de quitter.
- Interface `/workspace/{workspace_id}/etic-review`, accessible depuis Analyse financière avancée. Le serveur FastAPI est requis ; la version HTML autonome n'exécute pas ces calculs.
- Aucun changement DDL. Profil de recette PostgreSQL isolé `etic-review` ajouté.

## Repères documentaires

Nomenclature illustrative des annexes du modèle normal dans les rapports financiers annuels 2024 Med Paper (AMMC, sommaire ETIC p. 59) : https://www.ammc.ma/sites/default/files/Med_Paper_RFA_2024.pdf#page=59 ; Maghreb Oxygène (AMMC) : https://www.ammc.ma/sites/default/files/MOX_RFA_2024.pdf#page=84. Ces exemples ne remplacent pas la validation réglementaire du CGNC et des modèles sectoriels applicables.

## Recette et utilisation

Décompresser dans un dossier neuf ; ne jamais tester sur une base de production. Depuis le dossier projet :

```sh
python -m tools.verify_release
python tests/test_etic_review_rc322c.py
python tests/smoke_etic_review_rc322c.py
python -m tools.reception_v3 --report ../plan_rc322c.json
python -m tools.recipe_postgres_rc301 --execute --profile etic-review
```

Pour l'archive MPI, utiliser `--private` avec verify_release et `--private-mpi` avec reception_v3. Ne pas publier la fixture privée.

Recette locale : 10 scripts ciblés (dont 2 Chromium avec transport API in-process) et 1 audit statique indépendant : 11/11 contrôles réussis. Six comptes synthétiques, cinq rubriques quantitatives rapprochées ; contrôles d'écarts bruts malgré solde net conforme, échéances indéterminées, données manquantes, montants invalides, export périmé, accès hors dossier, restrictions d'accès et absence de mutation. Audit statique : 19 schémas, 147 tables, 2385 colonnes, 720 clés étrangères, 268 index, 179 routes dont 37 UI, 72 fichiers Python et 63 contrôles JS, aucune erreur détectée. PostgreSQL : 0/27 profils exécutés, Docker/psql/psycopg indisponibles. Aucune certification de conformité ni autorisation de production.

## Limites et suite

Les 16 écarts de réception restent ouverts. B1, B3, B4, B10, B11, B12, B13, B14, B15 selon applicable, C1, C3, C4, C5 non implémentés dans ce moteur ; B2/B2bis/B5/B6/B7 partiels, informations narratives non certifiées. Pas de ventilation automatique par immobilisation/tiers ou pièce, aucune vérification de dates d'échéance individuelles, pas de persistance des déclarations, aucune liasse réglementaire produite. La clôture, les cas complexes de cession et d'affectation, les référentiels sectoriels et la bascule PostgreSQL restent à valider. Prochain lot : RC32.2D immobilisations et cessions complexes, puis poursuite ETIC détaillé avant réception comptable.

Rapports : `docs/AUDIT_RC322C.json`, `docs/TEST_RESULTS_RC322C.json`, `docs/POSTGRES_STATUS_RC322C.json`, `docs/RC322C_ECARTS.json`.
