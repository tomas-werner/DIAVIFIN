# DIAVIFIN V5.1 — Recette Sage et contrôles PostgreSQL

Cette recette utilise une société fictive CGNC en MAD. Le format d’échange de DIAVIFIN est neutre. Le rapprochement atteste la concordance des lignes. Il ne transmet aucune écriture à Sage i7.

## Reproduire le contrôle local

Avec les dépendances du projet et HTTPX installés, lancer la commande depuis la racine du projet.

```bash
python tests/test_sage_ten_digit_roundtrip_v51.py --output exemple-sage
```

Le répertoire de sortie doit être neuf. Sans l’option `--output`, la recette affiche uniquement le rapport. La recette crée une base SQLite temporaire et désactive la lecture du fichier de configuration local. Garder les identifiants en texte à chaque étape, en particulier le tiers `0000000001` et les identifiants externes `9007199254740993` et `9007199254740994`.

| Pièce SYN-001 | Compte général | Tiers | Débit MAD | Crédit MAD |
| --- | --- | --- | ---: | ---: |
| Client | 3421000000 | 0000000001 | 1 234,56 | 0,00 |
| Vente | 7111000000 | | 0,00 | 1 234,56 |

Les 33 contrôles portent sur les codes à dix chiffres, le circuit d’approbation, les droits, les exports JSON et XLSX et le retour CSV fictif. Le test vérifie les écarts de compte, tiers, montant, date et identifiant, les doublons et les aperçus périmés. Après rapprochement, le registre contient toujours une écriture approuvée et deux lignes. Le rejeu du même retour doit échouer sans modifier le dossier.

## Reproduire les trois profils PostgreSQL

Le lanceur crée un serveur local temporaire sur Linux avec un compte système non privilégié. Installer les dépendances PostgreSQL du projet, HTTPX, Node.js et les binaires PostgreSQL de la version choisie. Sélectionner `native` pour PostgreSQL 16 ou `native18` pour PostgreSQL 18. Le rapport doit être créé dans un fichier neuf.

```bash
python tools/recipe_postgres_rc301.py --execute --runner native --profile v51-load --profile v51-sage --profile v51-sage-projection --report pg16-sage.json
python tools/recipe_postgres_rc301.py --execute --runner native18 --profile v51-load --profile v51-sage --profile v51-sage-projection --report pg18-sage.json
```

Chaque profil utilise une base distincte. Le lanceur relit les résultats dans PostgreSQL après la fin du processus de test puis supprime le serveur temporaire. Pour cette sélection partielle, contrôler le statut `passed`, les trois noms dans `profiles_passed` et `cleanup_passed`. Le champ `all_profiles_passed` est réservé à la suite complète.

| Profil | Vérification |
| --- | --- |
| `v51-load` | Huit éditeurs travaillent sur 501 enregistrements. Les 16 modifications distinctes et une seule modification concurrente doivent aboutir. Les sept refus HTTP 409 ne doivent laisser aucune trace d’écriture validée. Les 17 événements sont comparés aux auteurs et aux valeurs enregistrées. |
| `v51-sage` | Le pilote PostgreSQL exécute les 33 contrôles du parcours local. Le lanceur relit les deux reçus, l’écriture approuvée et ses deux lignes. |
| `v51-sage-projection` | Un dossier SQLite fictif alimente une base PostgreSQL normalisée distincte. Sept contrôles supplémentaires vérifient notamment l’annulation après erreur, les deux reçus après validation de la transaction, les liens tiers et compte collectif, le journal scellé et le rejeu sans doublon. |

Le scénario prépare 12 des 13 enregistrements. La règle de longueur des codes reste dans le pilote. Son empreinte est vérifiée dans le lot. Cette projection ne transfère aucun droit d’approbation et ne crée aucune écriture dans le journal officiel. La mesure de concurrence utilise le client HTTP dans le processus de test. Elle ne mesure ni le réseau ni la capacité du serveur privé.

## Valider ensuite dans Sage i7

1. Créer un dossier de démonstration isolé. Relever la version exacte, les formats d’échange disponibles, les journaux, les exercices et les plans général et tiers.
2. Faire valider les correspondances, les dates et la précision par le responsable comptable. Conserver les zéros initiaux. Écarter toute renumérotation des comptes historiques.
3. Conserver le lot DIAVIFIN, sa révision, son identifiant et son empreinte SHA-256. Vérifier l’absence de doublons et préparer le format d’import propre à cette version de Sage. Le classeur neutre ne constitue pas un import natif certifié.
4. Importer dans le seul dossier de démonstration. Conserver l’accusé, les rejets et la liste des écritures créées. Suspendre toute réémission en cas de résultat incertain.
5. Faire extraire un retour indépendant par un second intervenant. Rattacher chaque identifiant de ligne source à son identifiant externe selon les colonnes `RETURN_COLUMNS` de `backend/sage_supervision.py`. Conserver l’original Sage et son empreinte en espace privé. Le CSV fictif ne peut servir de preuve indépendante.
6. Rapprocher le grand livre et la balance par compte, tiers, journal et période. Contrôler les débits, les crédits et les soldes. Tester aussi le retour incomplet, les écarts et le rejeu. Faire signer le procès-verbal avec la référence exacte du candidat.

La validation native dans Sage, la migration complète, les contrôles MPI et Power BI ainsi que la mise en production restent hors du périmètre de cette recette.
