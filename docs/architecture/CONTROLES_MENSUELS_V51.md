# DIAVIFIN V5.1 | Contrôles de clôture et exports

Les contrôles suivants s’exécutent sur le registre du dossier ouvert. La comparaison Sage est en lecture seule. La validation métier pendant la conception reste limitée à la budgétisation. Aucun de ces parcours ne déclenche la mise en service.

## Budget mensuel et justificatif

1. Dans **Validation des versions budgétaires**, sélectionner un scénario et charger l’aperçu. Vérifier la révision, le statut et les classes de comptes.
2. Consulter **Contrôle mensuel par poste**. Une ligne regroupe un plan, un compte, un projet et un centre de coûts par identifiants. Le filtre recherche aussi dans le nom des comptes. Une absence de montant s’affiche par un tiret. Un zéro saisi reste un zéro. Le total signé en MAD additionne les saisies présentes. Un poste entièrement absent du scénario ne peut pas être détecté sans budget de référence.
3. Filtrer les postes incomplets, puis ouvrir le classeur Excel ou le ZIP CSV. L’export reprend tous les postes, y compris ceux masqués par le filtre. Le serveur revérifie les droits, la version et l’empreinte de l’aperçu. En cas de refus, actualiser et vérifier le périmètre avant un nouvel essai.
4. Après approbation par trois intervenants distincts, conserver le justificatif JSON et son classeur historique. La feuille **Circuit** indique les trois étapes, les intervenants, les dates UTC et les versions du dossier et du circuit. La feuille **Calendar** utilise les références à la date d’approbation. La feuille **Source** contient l’empreinte du justificatif JSON. Une révision ultérieure en brouillon ne modifie pas ces données.

Dans Power Query, charger les CSV en UTF-8 avec le point-virgule et désactiver la détection automatique des types. Conserver les codes et identifiants en texte. Pour le calendrier, sélectionner les colonnes mensuelles de la forme `m_2027_01`. Pour dénormaliser les mois, distinguer les cellules vides avant de dépivoter. Convertir les chiffres avec une culture à point décimal. Les fichiers Excel comprennent des colonnes suffixées `_exact` en texte pour contrôler les arrondis. Ne pas additionner ces colonnes aux montants numériques. Un justificatif de circuit ne certifie ni la couverture du budget ni une signature électronique.

## Rapprocher une balance indépendante

Dans le **Centre d’intégration Sage**, ouvrir **Comparer une balance indépendante Sage** avec un compte habilité au contrôle et aux imports. Choisir l’exercice, la période cumulée depuis l’ouverture et le dossier concerné. Renseigner les références du plan de correspondance et de l’extraction. Le JSON neutre reste disponible. Pour le CSV, télécharger le modèle à sept colonnes.

```csv
compte;ouverture_debit;ouverture_credit;mouvement_debit;mouvement_credit;cloture_debit;cloture_credit
3421000000;0;0;1234,56;0;1234,56;0
7111000000;0;0;0;1234,56;0;1234,56
```

Cet exemple est fictif. Le fichier indépendant doit venir du dossier à contrôler. Les soldes d’ouverture et de clôture sont nets, avec un seul côté non nul par solde. Les six montants sont obligatoires, positifs ou nuls. Utiliser une virgule ou un point pour les décimales, sans séparateur de milliers. Conserver les dix chiffres de chaque compte. Le serveur refuse les comptes en double, la précision supérieure au centime et les lignes mal formées. Le fichier UTF-8 est limité à 2 Mio et 2 000 comptes.

Les correspondances historiques restent prioritaires. Si les deux plans ont été vérifiés, l’option des codes identiques complète uniquement les correspondances uniques pendant ce calcul. Le rapport liste ces paires. Aucun rapprochement par nom, montant ou ajout de zéro. Une absence laisse les écarts vides. Les écarts correspondent aux valeurs DIAVIFIN diminuées des valeurs Sage. Une concordance sur le périmètre déclaré ne prouve aucun transfert natif.

Vérifier **Source** pour les réserves, les bornes, le nombre d’écritures en attente et l’empreinte SHA-256 des octets du CSV. Examiner **Balance**, **Totals** et **IdentityPairs**. Le serveur recalcule et compare le rapport pour chaque export Excel ou CSV. La modification d’une option invalide le résultat.

### Comparer directement un journal Sage i7

Une extraction indépendante du journal peut aussi servir au rapprochement. Dans le même écran, choisir **Journal Sage i7 tabulé**, charger le fichier TXT ou TSV, indiquer son encodage (CP850, Windows 1252 ou UTF-8) et le code réel des à-nouveaux. Le fichier doit commencer à l’ouverture de l’exercice. Limites de lecture de 8 Mio, 20 000 lignes et 2 000 comptes.

Le fichier contient neuf champs séparés par des tabulations, sans en-tête. Dans l’ordre, fournir le compte général à dix chiffres, la date JJMMAA, le journal, la pièce, le libellé, le lettrage, le débit, le crédit et le solde cumulé signé par compte. Conserver les zéros initiaux et les tabulations des champs vides. Le solde cumulé peut rester vide uniquement si le cumul calculé est nul.

1. Vérifier l’origine indépendante, le dossier, la période en MAD et le plan. Confirmer les codes identiques uniquement après contrôle. Toute modification du journal ou des options de lecture impose une nouvelle confirmation.
2. Cliquer sur **Calculer les écarts**. Le serveur vérifie les cumuls, les à-nouveaux et l’équilibre de chaque groupe date, journal et pièce. Il refuse les références absentes et les fractions de centime avant de regrouper les mouvements. En cas de refus, utiliser l’aperçu d’**Import Sage** pour localiser les anomalies. Ne jamais inventer une pièce ou une écriture d’ouverture.
3. Comparer les ouvertures nettes, mouvements et clôtures nettes. Dans Excel ou dans les CSV pour Power Query, **Journal** indique les dates réellement observées, l’encodage, le journal d’ouverture et les compteurs. **Source** donne la période demandée et l’empreinte des octets reçus. Une dernière écriture antérieure à la date de fin ne permet pas de déduire que la période est complète.

Le serveur refuse un fichier dont l’empreinte figure déjà sur un reçu d’import Sage de cet exercice et de cette société. Une empreinte différente ne démontre pas l’indépendance des sources. Le rapprochement vérifie les soldes et mouvements par compte. Il ne certifie ni les pièces individuelles ni un transfert vers Sage. Aucun lot ou brouillon comptable n’est créé.

## Examiner toutes les anomalies de pièces

Dans **Import Sage**, choisir le fichier à neuf colonnes tabulées, son encodage, la période et le journal d’ouverture. Faire l’aperçu, puis demander le ZIP des contrôles de source et des pièces à vérifier. Le serveur relit le fichier et vérifie la révision et l’empreinte. L’écran présente au maximum 100 éléments par liste. Le ZIP couvre le périmètre complet du diagnostic.

| Tableau | Lecture |
| --- | --- |
| Source | Empreinte du fichier, révision, options et compteurs de contrôle |
| Groupes | Une ligne par groupe signalé, défini par date, journal et pièce. Écart signé à quatre décimales |
| Lignes | Lignes lisibles des groupes signalés et lignes sans pièce, avec numéro de ligne source. Une pièce manquante reste sans groupe |
| Controles | Erreurs de lecture et contrôles de source. Un numéro de ligne vide désigne le fichier entier |

Les motifs peuvent se cumuler. Pour éviter de multiplier les écarts, les additionner dans **Groupes** avant toute jointure avec **Lignes**. Les restrictions propres à la reprise détaillée restent indiquées dans l’interface. Aucun numéro de pièce ni contrepartie n’est inventé.

## Restauration PostgreSQL en environnement jetable

La procédure courante de restauration conserve son exclusion des propriétaires et des privilèges. Le test cumulatif vérifie en plus une copie distincte des privilèges objets. Il n’accepte aucune URL de cible, aucun mot de passe externe et aucune archive fournie par l’utilisateur. Depuis un clone propre, avec Python, les dépendances PostgreSQL du projet, HTTPX et les binaires PostgreSQL de la version choisie, exécuter sous un compte Linux non privilégié.

```sh
major=18
bin=/usr/lib/postgresql/$major/bin
python tools/v5_rc065_pg_recovery_drill.py --execute --major "$major" \
  --server-bin "$bin" --client-bin "$bin" --server-share "/usr/share/postgresql/$major" \
  --cumulative-sha "$(git rev-parse HEAD)" --populated-history
```

Pour PostgreSQL 16, sélectionner la version 16 et les répertoires correspondants. Contrôler les indicateurs suivants.

- `readback.reparsed_view_definitions_equal` doit être égal à 28. Les deux ensembles sont réanalysés par PostgreSQL avec le même chemin de recherche. Les différences de texte initiales restent visibles. Les colonnes, options et lignes d’essai sont aussi comparées.
- `separate_object_acl_restore.verified` doit être vrai. Le contrôle compare les objets des schémas applicatifs par nom, propriétaire, bénéficiaire, donneur de droit, privilège et faculté de délégation. Il vérifie également les droits implicites, les droits par colonne et les privilèges par défaut. Quatre altérations temporaires doivent être détectées puis annulées.
- Deux lecteurs isolés par société doivent lire leurs propres comptes et se voir refuser les écritures et les tables réservées. Les comptes de connexion et les appartenances globales du serveur de destination restent à valider séparément. `full_acl_replay_verified` et `production_authorized` restent faux.

La recette automatisée utilise des données fictives. Les résultats métier, les pièces et les signatures sont à conserver hors du dépôt public. Voir la [matrice MPI B01 à B18](../RECETTE_BUDGET_MPI_V5.md) et le [dossier de mise en service](../V5.0_PRODUCTION_HANDOFF.md).
