# DIAVIFIN V3.0 — RC32.2D | Immobilisations et première cession partielle

**Candidat de recette locale. NO-GO production.** Registre pilote maître, CGNC général documenté, MAD, fixture MPI privée facultative. Ce lot étend le moteur RC31.8 sans modifier le DDL ni les preuves historiques des sorties totales.

## Périmètre livré

- Nouveau type `partial_disposal` dans les deux endpoints existants de fin d'exercice (`/year-end-operations/preview`, `/proposals`). Interface du journal « Affectation & sorties », accessible également depuis le registre des immobilisations.
- Première sortie partielle documentée d'un actif amortissable unique, acquis et mis en service durant le même exercice, sortie en fin de mois, valeur résiduelle nulle, pas de dépréciation ni d'autres mouvements actifs. Comptes source exclusifs et dotations mensuelles antérieures approuvées et rapprochées. Sources portant des axes analytiques exclues de ce cas automatique. Le mouvement approuvé porte le brut effectivement sorti.
- Amortissement de la partie sortie saisi explicitement et justifié : aucune répartition proportionnelle automatique. Vérification du cumul et de la valeur brute sortis et restants. VNC sortie = brut sorti − amortissement sorti ; VNC restante = brut restant − amortissements restants. Calcul au centime. Un montant de dotation nul est admis si cohérent.
- Proposition équilibrée : débit du compte d'amortissement cumulé (si non nul), débit VNA (si non nul), crédit de l'immobilisation pour le brut sorti. Le prix HT est documentaire et l'écart prix HT moins VNA ne constitue pas un résultat fiscal. Pas d'écriture de vente, de TVA ou de frais de cession. Prévisualisation liée à la révision et à la preuve SHA-256 ; création d'un brouillon, puis soumission, revue et approbation suivant le workflow existant. Vérifications des comptes et dépendances, conflits sur comptes sources, doublon entre sortie totale et partielle du même actif, impossibilité de contrepasser une source approuvée utilisée par une proposition active.
- Le registre expose la preuve et le statut des sorties totales/partielles et la VNC historique à la date de la sortie, avec indication d'une contrepassation active. Il ne remplace pas la fiche d'origine et ne calcule pas de nouvelle VNC courante. Les propositions de dotation automatique restent bloquées dès l'existence d'un mouvement actif. Un rapprochement manuel du registre résiduel est requis. Les valeurs brutes et amortissements sortis constituent des éléments de justification pour B2/B2 bis ; aucun transfert ETIC automatique ni certification réglementaire.

## Exemple synthétique

Brut initial 1 200 MAD, amortissements cumulés 200 MAD. Brut sorti 480 MAD et amortissements affectés documentés 80 MAD : VNC sortie 400 MAD. Brut restant 720 MAD, amortissements restants 120 MAD, VNC restante 600 MAD. Prix HT documenté 420 MAD, différence documentaire +20 MAD hors frais et fiscalité. Débit 28355 : 80 ; débit 6513 : 400 ; crédit 2355 : 480. Les comptes sont ceux du jeu de recette ; le plan réel doit être validé.

## Recette

Décompresser dans un dossier neuf, jamais sur une base réelle. Le serveur FastAPI est nécessaire à ce volet. Depuis le dossier projet :

```sh
python -m tools.verify_release
python tests/test_partial_disposal_rc322d.py
python tests/smoke_partial_disposal_rc322d.py
python -m tools.reception_v3
python -m tools.recipe_postgres_rc301 --execute --profile partial-disposal
```

Archive MPI : ajouter `--private` à verify_release et `--private-mpi` à reception_v3. Les données MPI ne doivent pas être publiées. Recette locale ciblée : 8 scripts serveur, 3 parcours Chromium, 1 audit statique indépendant, soit 12/12 contrôles. Deux variantes supplémentaires SQLite : contrainte de VNC restante et rejet d'une valeur résiduelle non nulle. Tests de non-régression du registre, sortie totale, allocation, journal, ETIC, clôture, continuité et tableau de financement. Rapports : `docs/TEST_RESULTS_RC322D.json`, `docs/AUDIT_RC322D.json`, `docs/POSTGRES_STATUS_RC322D.json`, `docs/RC322D_ECARTS.json`.

## Limites et suite

28 profils PostgreSQL réels restent non exécutés (Docker/psql/psycopg indisponibles) et 16 écarts de réception restent ouverts. Une seule cession par actif dans ce moteur, pas de cessions successives, actifs repris d'un exercice antérieur, dépréciations, ventilation analytique, valeur résiduelle non nulle, reprise automatique d'un échéancier résiduel, cession de terrains/en-cours, vente/TVA, ETIC automatique ou validation légale. La source maître reste le pilote. Les montants et conventions doivent être justifiés par le professionnel responsable. Prochain chantier RC32.2E : régularisations et clôture générale ; finalisation des cas complexes et ETIC détaillé avant réception comptable. Aucune bascule ni autorisation de production.
