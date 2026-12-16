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

Les 48 contrôles portent sur les codes à dix chiffres, le circuit d’approbation, les droits, les exports JSON et XLSX et le retour CSV fictif. Le test vérifie les écarts de compte, tiers, montant, date et identifiant, les doublons et les aperçus périmés. Après rapprochement, le registre contient toujours une écriture approuvée et deux lignes. Le rejeu du même retour doit échouer sans modifier le dossier.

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
| `v51-sage` | Le pilote PostgreSQL exécute les 48 contrôles du parcours local. Le lanceur relit les deux reçus, l’écriture approuvée et ses deux lignes. |
| `v51-sage-projection` | Un dossier SQLite fictif alimente une base PostgreSQL normalisée distincte. Les 31 contrôles supplémentaires portent le total à 79. Ils vérifient la relecture après validation de la transaction, les liens entre tiers et comptes collectifs, la règle de numérotation, les refus en base, le journal scellé et le rejeu sans doublon. |

## Numérotation dans la base de recette

Le scénario SYN-001 couvre **13 enregistrements actifs sur 13**. Les dix correspondances de la passerelle incluent la fiche de numérotation et les deux reçus. Le journal de projection contient une écriture et ses deux lignes. Les totaux débit et crédit restent égaux à 1 234,56 MAD. Le journal officiel doit rester vide.

| Étape | Résultat attendu |
| --- | --- |
| Diagnostic du contrôleur | L’écran de projection affiche les longueurs générales et tiers et le nombre de rattachements supplémentaires. Le diagnostic n’écrit rien. |
| Préparation | Lecture de la règle activée dans le pilote, contrôle de son empreinte, du périmètre, des comptes, des tiers et des attestations Sage. Un reçu ne suffit jamais à créer une règle. |
| Transaction | La projection synthétique conserve les longueurs et le reçu dans `pilot_bridge.account_code_policy`. Les liens explicites vers des comptes supplémentaires passent dans `pilot_bridge.party_account_link`. Les deux tables sont figées dans la même transaction. Une erreur tardive annule la création des tables et les données. |
| Relecture | Le lecteur reconstruit le plan à partir de la source. Il rapproche les identifiants, le contenu, les empreintes et le manifeste, vérifie les huit déclencheurs attendus et contrôle les lignes SQL. |
| Essai historique | Un dossier utilise huit chiffres pour les comptes, six pour les tiers, un regroupement à quatre chiffres et une avance client. Un autre essai confirme l’absence de règle implicite en l’absence de paramétrage. Ces essais sont annulés avant la validation du dossier SYN-001. |

Les données de preuve conservent les identifiants des auteurs du pilote. Aucun droit ni approbation ne leur est attribué dans la cible. Les identifiants externes et les codes restent des chaînes de caractères. Aucune troncature, renumérotation ou conversion numérique n’est appliquée.

Les deux nouvelles tables sont créées dans le schéma technique de la seule projection synthétique avec règle. Elles complètent les tables de manifeste et de correspondance. Cette extension ne modifie pas les 33 sources du socle SQL cumulatif à 162 tables. Ne pas installer le fichier SQL séparément. Le lanceur exige une base isolée vide, la version de PostgreSQL prévue et l’activation explicite du mode de recette.

Les contrôles SQL relisent les référentiels et les lignes de la société configurée après les écritures d’essai. Cette approche convient à la copie de recette à société unique. Les performances en charge, les droits sur un serveur cible et la reprise des anciennes projections doivent encore être qualifiés. Une ancienne copie partielle doit être reconstruite sur une cible de recette neuve pour obtenir la nouvelle preuve. La mesure de concurrence utilise le client HTTP dans le processus de test.

Une couverture de 13 sur 13 décrit uniquement cet exemple. Le registre pilote reste la source de référence. La migration générale et la mise en production restent bloquées.

## Valider ensuite dans Sage i7

1. Créer un dossier de démonstration isolé. Relever la version exacte, les formats d’échange disponibles, les journaux, les exercices et les plans général et tiers.
2. Faire valider les correspondances, les dates et la précision par le responsable comptable. Conserver les zéros initiaux. Écarter toute renumérotation des comptes historiques.
3. Conserver le lot DIAVIFIN, sa révision, son identifiant et son empreinte SHA-256. Vérifier l’absence de doublons et préparer le format d’import propre à cette version de Sage. Le classeur neutre ne constitue pas un import natif certifié.
4. Importer dans le seul dossier de démonstration. Conserver l’accusé, les rejets et la liste des écritures créées. Suspendre toute réémission en cas de résultat incertain.
5. Faire extraire un retour indépendant par un second intervenant. Rattacher chaque identifiant de ligne source à son identifiant externe selon les colonnes `RETURN_COLUMNS` de `backend/sage_supervision.py`. Conserver l’original Sage et son empreinte en espace privé. Le CSV fictif ne peut servir de preuve indépendante.
6. Rapprocher le grand livre et la balance par compte, tiers, journal et période. Contrôler les débits, les crédits et les soldes. Tester aussi le retour incomplet, les écarts et le rejeu. Faire signer le procès-verbal avec la référence exacte du candidat.

La validation native dans Sage, la migration complète, les contrôles MPI et Power BI ainsi que la mise en production restent hors du périmètre de cette recette.
