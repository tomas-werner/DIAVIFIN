# DIAVIFIN V5.0 — rapprochement patrimonial Alpha

**Contrôle d'intégrité et de conservation, non certificat de conformité fonctionnelle.**

Date : 13 décembre 2026. Candidat applicatif de référence :
[0e0f51b7fe93a93a701e182635a465d24989cce5](https://github.com/tomas-werner/DIAVIFIN/commit/0e0f51b7fe93a93a701e182635a465d24989cce5).
La réception CI de ce candidat a réussi sur les six workflows. Ce rapport
documente le contrôle supplémentaire du package source privé (sans exports
comptables MPI ni secrets). Il ne modifie ni le manifeste Alpha original,
ni les sources applicatives, ni les données Neon ou Cloudinary.

## Résultats

| Contrôle | Nombre |
|---|---:|
| Chemins du manifeste Alpha | 1306 |
| Fichiers identiques (SHA-256) | 1200 |
| Fichiers modifiés (SHA-256 différent) | 106 |
| Fichiers Alpha absents | 0 |
| Fichiers ajoutés hors référence Alpha | 411 |
| Fichiers source contrôlés (hors SHA256SUMS.txt) | 1717 |

Les 1 306 chemins historiques sont présents. Les 106 modifications ne sont
pas déclarées autorisées ou conformes individuellement par ce constat.
Les écarts sont à rapprocher des évolutions RC01–RC07.2 et des preuves
associées. Le registre historique original a été récupéré à l'identique
et son SHA-256 correspond à la valeur attendue par le générateur du package.
Il est conservé dans le dossier privé, pas publié sur GitHub.

### Répartition des 106 fichiers modifiés

| Répertoire ou fichier de tête | Fichiers |
|---|---:|
| backend | 38 |
| tests | 35 |
| frontend | 15 |
| tools | 5 |
| .github | 4 |
| integrations | 2 |
| database | 1 |
| .env.example | 1 |
| .env.neon.example | 1 |
| .gitignore | 1 |
| DIAVIFIN.html | 1 |
| README.md | 1 |
| run_recipe.py | 1 |
| **Total** | **106** |

### Répartition des 411 ajouts

| Répertoire ou catégorie | Fichiers |
|---|---:|
| docs | 107 |
| tests | 79 |
| backend | 78 |
| integrations | 61 |
| tools | 27 |
| guides RC01 à RC06.5 à la racine | 21 |
| frontend | 19 |
| database | 13 |
| deployment | 3 |
| .github | 1 |
| compose.neon-private.yaml | 1 |
| **Total** | **411** |

## Méthode et empreintes

Source : package privé de sources `DIAVIFIN_V5_RC072_0e0f51b_source_registre_prive.zip`.
Le ZIP est intégralement relu, CRC vérifié ; chaque fichier est recalculé en
SHA-256 et comparé à `SHA256SUMS.txt`. Puis comparaison des dictionnaires
chemin/empreinte avec [BASELINE_ALPHA.sha256](../patrimoine/BASELINE_ALPHA.sha256),
sans régénérer ni réécrire la référence. Résultat : aucun chemin absent.

- SHA-256 du manifeste Alpha : `d2fc87e1152514083bbd4e2602528575322ae2055fb28015c171313253df8083`.
- SHA-256 du manifeste du package source contrôlé : `cbb92ed4c3b2a1661db3ba66ac7509ea1fba7f311970503b7d6551b9da2444ec`.
- SHA-256 du registre historique : `424400a395b94c48eb8985850d31a58ee05af8ef17ecab3e347bbed83c2274de`.
- SHA-256 du ZIP source contrôlé : `005d54edb4f6e813a664a110a8dc10c3fe43ccbd0a1f1253b74fd4fe8429e2d9`.

Ces empreintes sont propres au package source de référence, distinct du ZIP
CI public et du ZIP privé enrichi des sources MPI. Un nouveau commit de
documentation a un nouveau manifeste ; ne pas lui attribuer ces empreintes.
Le classeur de contrôle et le rapport JSON détaillé des écarts sont transmis
séparément ; aucun fichier privé ou secret n'est ajouté au dépôt.

## Critère de clôture T2

La conservation physique et l'intégrité de la référence sont contrôlées.
Pour clôturer T2, valider les 106 modifications par rapprochement avec
les évolutions autorisées et vérifier les preuves métier sur la cible.
Aucune activation de production. Voir le [bilan](BILAN_V5.md),
l'[inventaire SQL](INVENTAIRE_SQL.md) et le [dossier de mise en service](../V5.0_PRODUCTION_HANDOFF.md).
