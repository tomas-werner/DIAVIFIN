# DIAVIFIN V5.1 - Recette Sage i7, general et tiers a dix chiffres

Le format d'echange DIAVIFIN reste neutre : JSON, XLSX et CSV ne sont pas un format d'import Sage i7 certifie. Le test `python tests/test_sage_ten_digit_roundtrip_v51.py` cree exclusivement un dossier SQLite jetable, CGNC/MAD, active une politique general/tiers 10/10, controle une ecriture et rapproche son retour CSV fictif. Il reutilise les routes existantes, sans nouvelle source comptable ni connecteur. La variante `--output <dossier-prive-neuf>` fournit les exemples et le rapport synthetiques ; ne pas reutiliser un dossier d'exploitation. L'export est reserve, jamais transmis automatiquement. L'identifiant de tiers `0000000001` et les identifiants externes au-dela de la precision Excel restent des chaines. Le registre n'est pas modifie par l'attestation de retour.

## Resultat attendu sur les donnees fictives

- Compte collectif client : `3421000000`, auxiliaire `0000000001`, debit 1 234,56 MAD.
- Compte produit : `7111000000`, credit 1 234,56 MAD.
- Une ecriture approuvee, deux lignes, aucun nouvel enregistrement comptable cree par le retour. Aucun reexport automatique.
- Le controle refuse les auxiliaires absents, courts ou inconnus, le mapping court, l'absence d'attestation auxiliaire, les divergences de compte, tiers, montant, date et identifiant, les doublons, les apercus obsoletes et les acces non autorises.
- Les 26 controles locaux sont reexecutables ; ils ne prouvent pas la compatibilite native ni la couverture comptable d'un dossier reel.

## Recette native restant a faire sur un poste autorise

1. Isoler un dossier de demonstration Sage i7, sans MPI ni production. Relever la version exacte, les formats d'echange supportes, le plan general, le plan tiers, les journaux, les periodes et les correspondances. Ne jamais modifier automatiquement des codes historiques.
2. Configurer les codes comme texte de dix chiffres pour ce dossier. Controler le rattachement collectif/tiers, les dates de piece et d'ecriture, les references et les montants. Obtenir l'accord comptable sur les conventions et la precision. Ne pas supprimer de zeros initiaux ni faire d'arrondi implicite.
3. Preparer et conserver le lot neutre DIAVIFIN, son identifiant, son SHA-256 et la revision source. Valider le mapping d'import natif propre a la version Sage avec l'IT et le comptable ; le XLSX neutre ne doit pas etre importe comme format natif sans cette adaptation. Rechercher les doublons avant toute emission manuelle.
4. Executer l'import dans le dossier de demonstration avec les outils Sage autorises. Relever l'accuse d'import, les rejets et les ecritures vraiment creees. Ne jamais reemettre un lot dont le resultat est inconnu.
5. Faire produire par un controleur distinct un export Sage independant. Adapter uniquement les colonnes au CSV neutre `RETURN_COLUMNS` de `backend/sage_supervision.py` avec la correspondance explicite de chaque identifiant de ligne source et externe. Ne pas construire le retour a partir du lot DIAVIFIN ; l'exemple fourni est seulement une simulation. Garder l'original Sage et son empreinte en espace prive.
6. Executer le diagnostic de retour, puis attester uniquement en absence d'ecarts. Rapprocher grand livre et balance independants, par compte, tiers, journal et periode, debit/credit et soldes. Tester retour incomplet, doublon, differences de montants, de date et de code, refus d'acces et rejeu. Conserver les preuves, le SHA du candidat et le PV prive signe par les acteurs habilites.

Native Sage i7, connecteur, migration complete vers SQL normalise, realisations et validation MPI, droits de production, Power BI Desktop/Service : non certifies par cette recette. NO-GO production tant que les portes du dossier de mise en service ne sont pas satisfaites.
