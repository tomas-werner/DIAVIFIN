# DIAVIFIN V5.1 • Registre et restauration

## Utilisation locale

Ouvrir le centre des formulaires depuis un dossier autorisé. Choisir l’exercice
et filtrer les formulaires avec lignes actives, sans ligne active ou en attente
de validation. Les dossiers permanents sont indépendants de cet exercice.
La dernière révision affichée inclut les archivages. Une ligne archivée reste
dans l’historique et sort du nombre actif. Actualiser après une écriture dans
une autre fenêtre. Un accès filtré conserve son écran de consultation.

Le centre résume les lignes enregistrées. Un nombre positif ne certifie ni
les valeurs ni l’approbation métier. La grille permet de créer des brouillons
sur six référentiels selon le rôle. Les traitements spécialisés, la sauvegarde
du dossier et le catalogue SQL normalisé ont chacun leur périmètre. Le centre
ne crée aucun droit et ne branche pas une seconde base.

## Auteur des sauvegardes

L’auteur d’une révision et de ses événements est déterminé par la session du
serveur. Lors d’une sauvegarde complète ou d’une modification par lot, conserver
l’identifiant de la fiche et sa révision. Ne pas ajouter de champ d’auteur tel
que `actor_id`, `authorId` ou `created_by` à la racine d’une ligne. En cas de
rejet, le lot entier est annulé. Relire le dossier avant de reprendre la saisie.

Les anciennes métadonnées peuvent être relues et retransmises à l’identique.
La référence d’origine `workflow.review_event.values.actor_id` appartient au
contenu de la fiche. Elle ne sert jamais à désigner l’auteur de la sauvegarde.
Aucune réécriture de l’historique ni modification des droits n’est nécessaire.

Le test du registre tente pour chacun des 115 formulaires une sauvegarde
complète avec un identifiant d’auteur ajouté, un lot contenant aussi une
modification légitime et un accès extérieur à l’historique. La société et
l’exercice restent réservés aux sauvegardes complètes. Vérifier le refus des
deux lots de contexte, les 113 autres refus de lots, l’absence de changement
de révision et la concordance des auteurs dans les événements persistés.

## Essai synthétique

Depuis la racine du paquet de recette, installer les dépendances du projet
et les dépendances de test. Utiliser un répertoire isolé sans données réelles.

- Exécuter `python tests/test_form_register_v51.py` pour la base SQLite temporaire.
- Pour PostgreSQL 16 ou 18, réserver une base neuve et vide
  `diavifin_test_rc301_v51_forms` sur `127.0.0.1` avec port TCP explicite et
  utilisateur de recette `diavifin_test`. Configurer la connexion de test via
  `DIAVIFIN_TEST_DATABASE_URL` au format `postgresql+psycopg` et définir
  `DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST=1` uniquement dans ce processus.
  Ne jamais déposer l’URL ni les clés dans un rapport.
  Exécuter `python tests/test_form_register_v51.py --postgres`.
- Exécuter `database/RC321B_pilot_head_audit.sql` avec arrêt à la première
  erreur sur la base de recette puis sur sa restauration isolée. L’audit
  indépendant lit les révisions, compare l’auteur et le contenu de chaque
  événement existant à sa version, puis compare le registre au dernier état.
  Comparer aussi les cinq tables entre la source figée et la copie restaurée.
- Exécuter `python tests/test_restore_copy.py` et
  `python tests/test_pilot_repository_rc321b.py` dans deux processus distincts.
  En cas d’écart, isoler la copie et conserver la source intacte. Aucune
  réécriture automatique de l’historique n’est prévue.

## Critères

Le scénario vérifie les valeurs obligatoires renseignées sur chaque formulaire,
la relecture des lignes et de leurs révisions après reconnexion, les rôles,
la numérotation sur dix chiffres et le rapprochement bancaire. Les comptes sont
des textes. Le journal équilibré et les affectations proviennent des services
du même backend. Les montants sont fictifs en MAD. Le JSON final donne les
effectifs par code et les refus attendus de la grille.

Le test ne valide pas 1 645 règles métier distinctes et ne déverrouille
aucun des huit formulaires historiques du catalogue SQL. Les vérifications
portent sur les événements enregistrés et la cohérence interne de la copie.
Elles ne démontrent pas l’authenticité d’une archive dont tous les éléments
auraient été remplacés ensemble. Conserver séparément les empreintes du lot.

Commencer la recette fonctionnelle par [le budget MPI](RECETTE_BUDGET_MPI_V5.md).
Les essais fictifs ne valent pas accord de production.

## Tiers avec compte collectif principal

Sur le dossier fictif CGNC en MAD, activer la politique des dix chiffres pour
le plan général et le plan tiers après contrôle de compatibilité. Le centre des
formulaires indique les champs requis pour la création en grille. Rechercher
`operations.party`, ouvrir le registre et ajouter un brouillon. Saisir le code
tiers comme texte de dix chiffres, par exemple `0000000101`. Renseigner le
nom et les deux indicateurs client et fournisseur, avec au moins un rôle actif.

Choisir le compte principal dans la liste paginée. Le code affiché correspond
à la référence sélectionnée. Le serveur vérifie le compte, le rôle et la
révision au moment de l'enregistrement. Un seul refus annule le lot. Le
client garde les valeurs locales en cas de refus. Relire la page avant de
reprendre une modification en conflit.

| Rôle de la fiche | Préfixes reconnus par les parcours comptables de l’application |
|---|---|
| Client | `3421` et `4421` |
| Fournisseur | `4411` et `3411` |

La règle des dix chiffres utilise ces correspondances pour le diagnostic, la
prévisualisation des imports et le contrôle des écritures du registre. Vérifier
tout plan spécifique avec le responsable comptable. Un compte d'une autre
société, limité à un exercice, inactif, archivé, de regroupement ou dont le
type auxiliaire contredit le rôle ne doit pas être sélectionné. Le sélecteur
propose les comptes actifs, permanents, en brouillon ou approuvés. Aucun
compte n'est créé, renommé ou choisi automatiquement. Le compte principal
est immuable sous cette règle. Les rattachements complémentaires conservent
leur procédure d'administration dédiée. L'import Sage reste disponible.

### Vérification technique des tiers

- Lancer `python tests/test_remote_grid_typed_v4rc22.py` pour SQLite et
  `python tests/smoke_remote_grid_typed_v4rc22.py` pour Chromium.
- Dans une autre base PostgreSQL isolée et neuve répondant aux mêmes critères
  que le test des 115 formulaires, lancer
  `python tests/test_remote_grid_typed_v4rc22.py --postgres`. Deux créations
  fictives sont relues après reconnexion. Les refus vérifient le compte, le
  type de tiers, les droits, la révision et la session après verrouillage.
- Les opérations qui utilisent le verrou comptable, notamment le journal,
  les imports, Sage, les immobilisations et les clôtures, recontrôlent la
  session sur le serveur après le verrou du dossier puis celui du compte.
  En cas d'expiration, se reconnecter et contrôler la dernière révision.

## Revoir les données après une reprise

1. Dans le **Centre des formulaires**, ouvrir **Contrôler la reprise du dossier**. Choisir Français, English ou العربية pour ce panneau. En arabe, le sens de lecture change et les identifiants restent lisibles de gauche à droite.
2. Cliquer sur **Lancer les contrôles**. Le résultat porte sur les lignes actives de tous les exercices, même si un seul exercice est sélectionné dans le catalogue. Les lignes archivées sont comptées séparément. Les lignes personnalisées sont exclues.
3. Lire le formulaire, l’identifiant de ligne et le champ. Le bouton du formulaire ouvre sa fiche dans le catalogue. Vérifier la ligne dans le registre ou la fenêtre spécialisée, selon les droits disponibles. Un écart collectif est indiqué sur la première ligne du groupe dans l’ordre des identifiants.
4. Parcourir les pages de 100 anomalies ou télécharger Excel ou CSV. L’export reprend tout le dossier contrôlé. Au-delà de 150 000 lignes de sortie, l’application refuse l’export complet. Elle ne fournit aucun fichier tronqué. Les trois tables sont **Review**, **Forms** et **Findings**. Conserver ces fichiers comme des documents confidentiels.
5. Si un collègue modifie le dossier, recharger le catalogue et recommencer. Les contrôles et les exports ne créent aucune écriture. Un résultat sans anomalie sur un formulaire vide ne prouve pas son exhaustivité.

**Exemple.** Une ouverture débitrice de 5 DH et un mouvement créditeur de 3 DH donnent un solde débiteur de 2 DH. Un solde saisi à 3 DH déclenche une alerte. Si le crédit d’ouverture est absent, le contrôle demande la valeur manquante. Seul un zéro explicite vaut zéro.

## Comparer les pièces avec un journal Sage i7

Dans **Échanges Sage**, choisir **Journal Sage i7 tabulé**, charger une extraction indépendante couvrant l’ouverture et la période, puis cocher **Vérifier aussi chaque ligne par pièce**. Renseigner les correspondances complémentaires de journaux. Par exemple, pour un identifiant interne fictif vt et un journal externe VT, saisir `[{"source_id":"vt","external_code":"VT"}]`. Les paires historiques restent obligatoires. Les codes de comptes à dix chiffres conservent les zéros initiaux.

Le contrôle rapproche les lignes approuvées par date, journal, pièce, compte, nature d’ouverture, débit, crédit et nombre d’occurrences. Deux lignes de sens contraire peuvent donner une balance identique et rester absentes dans un des journaux. Les colonnes **Nb local** et **Nb Sage** permettent de les repérer. Les cinquante premiers écarts sont affichés. Excel et CSV contiennent la liste complète dans **PieceGaps**. Consulter aussi **PieceCheck** et **UnmappedJournals**. Vérifier séparément les tiers, les libellés et l’analytique. Aucune écriture n’est envoyée à Sage.

## Historique des budgets consolidés

Le [profil de recette dédié](architecture/REPRISE_CONTROLES_V51.md) est nécessaire. Dans le budget de groupe, conserver le périmètre des sociétés et des scénarios, charger l’historique et sélectionner deux versions distinctes. **Écarts Excel** et **Écarts CSV** exportent les deux références et les totaux bruts et nets. L’écart est la cible moins la base. Une valeur absente reste vide. Les hypothèses et les sources peuvent différer entre versions. Recalculer le budget courant pour connaître sa situation actuelle.

## Travailler sur mobile et changer de langue

Sur la page **Équipe**, choisir la langue dans l’en-tête. Sur un téléphone, les tâches apparaissent sous forme de fiches. Chaque fiche reprend le responsable, la date, l’état et le bouton d’ouverture. L’arabe active le sens de lecture de droite à gauche.

Les titres, les descriptions, les noms et les commentaires conservent leur texte d’origine. Changer de langue pendant la saisie préserve les champs en cours. Enregistrer la tâche avant de quitter ou d’actualiser la page. Si le navigateur autorise le stockage local, il mémorise le code de langue pour cette page et le panneau de contrôle du dossier. Le reste du catalogue reste en français.
