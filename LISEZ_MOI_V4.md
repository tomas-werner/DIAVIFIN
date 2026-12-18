# DIAVIFIN V4.0 RC1 — Distribution contrôlée des imports Sage

**Build : `4.0-rc1`. Généraliste, recette uniquement, NO-GO production.**

## Cause du défaut de V3

L'ancien import navigateur enregistrait un historique local ; l'import serveur RC11 construisait seulement le plan provisoire et une balance cumulée. Aucun des deux ne créait les écritures détaillées du journal contrôlé. La construction des états financiers nécessitait un mapping approuvé et une action séparée.

## Parcours à utiliser

1. Sauvegarder le dossier existant et conserver les identifiants et clés déjà utilisés. Installer le projet sans écraser `.env`, `data/`, clés ni sauvegardes.
2. Démarrer FastAPI avec `START_WINDOWS.bat` (ou le lanceur Linux existant). Ouvrir `/collaboration`, choisir le dossier de la société, puis l'import Sage V4. Ne pas utiliser le fichier HTML autonome pour alimenter la base partagée.
3. Choisir la période cumulative depuis le début d'exercice et l'encodage. Fournir l'export du grand livre original : profil i7 à neuf colonnes tabulées sans en-tête, compte, date JJMMAA, journal, pièce, libellé, lettrage, débit, crédit, solde cumulé. Le fichier doit couvrir la période et les à-nouveaux. Conserver l'original dans le coffre séparément.
4. Lancer l'aperçu. Vérifier les groupes date/journal/pièce et les totaux. Autoriser les comptes provisoires si nécessaires, confirmer l'exhaustivité, les à-nouveaux et le regroupement. Les comptes manquants sont provisoires ; les classes CGNC sont déduites seulement du premier chiffre compatible, sans inventer de nature comptable. Les journaux manquants sont génériques, sauf à-nouveaux. Un code journal accepte 1 à 16 caractères (A–Z, chiffres, tiret, soulignement et espaces simples internes). Les codes « BQ 1 » et « BQ1 » restent distincts dans le journal, le reçu et la projection PostgreSQL. Vérifier le type de journal avant validation. La correspondance pour un export externe reste explicite.
5. Activer la reprise détaillée. Elle refuse les groupes incomplets/déséquilibrés, comptes collectifs, références incompatibles, écritures existantes sur le périmètre et montants qui ne sont pas exacts au centime. Pas d'arrondi silencieux. La reprise détaillée V5.1 accepte jusqu’à 10 000 lignes en MAD et 1 000 groupes de 2 à 4 000 lignes. Le serveur conserve chaque groupe dans une seule écriture. Cette capacité est réservée à la reprise Sage contrôlée et à sa contrepassation exacte. La saisie manuelle reste limitée à 200 lignes. Un groupe dépassant 4 000 lignes est signalé séparément, même si les montants sont équilibrés. Vérifier la référence de pièce dans Sage. Le serveur enregistre tous les brouillons dans une seule révision et refuse le dossier si sa taille dépasse 24 Mio. Les limites de la balance seule restent de 8 Mio, 20 000 lignes et 2 000 comptes. Un fichier plus complexe nécessite un autre profil ou une reprise spécifique, pas un fractionnement arbitraire de l'export.
6. Pour produire Bilan/CPC/ESG, activer la génération analytique et confirmer le caractère avant clôture. Le moteur reprend une version de mapping complète, applicable et intégralement approuvée ; si elle manque, le résultat indique le blocage. Créer et faire approuver le mapping dans le constructeur d'états avant une nouvelle génération. Aucun mapping fiscal ou réglementaire n'est inventé.
7. Enregistrer. Les cartes de résultat indiquent le nombre de lignes effectivement persistées. Ouvrir la balance source, le journal (brouillons et contreparties), le grand livre et les états analytiques. Soumettre et faire valider les écritures par un utilisateur indépendant. Le grand livre et la balance comptabilisée sont alimentés par les écritures approuvées, pas par les brouillons. L'analyse financière reprend le reçu analytique courant.

## Ancien import

Réimporter les octets du fichier original, avec le même exercice, la même période, le même encodage et le même journal d'ouverture. Si l'ancien reçu serveur est présent et sa balance intacte, la reprise détaillée crée un reçu enfant sans dupliquer la balance. Une seconde reprise est refusée. Un chevauchement avec des écritures existantes doit être rapproché avant reprise. L'historique du navigateur autonome n'est pas un reçu serveur et ne peut pas être promu sans le fichier original.

## Architecture et SQL

`frontend/sage_intake.html` -> `backend/sage_intake.py` (lecture exacte, contexte, contrôles, empreinte, révision) -> `backend/sage_distribution.py` (groupes, comptes/journaux provisoires, écritures et lignes) + `backend/statement_builder.py` (mapping approuvé, états optionnels) -> `collaboration.commit_workspace` (transaction du registre pilote).

Le registre pilote conserve 19 tables physiques, notamment `pilot_records`, `pilot_workspaces`, `pilot_versions` et `pilot_record_events`. Les codes métier des enregistrements correspondent aux tables cibles `imports.batch`, `accounting.account`, `accounting.journal`, `accounting.balance_snapshot`, `accounting.balance_line`, `accounting.journal_entry`, `accounting.journal_line`, `accounting.mapping_rule`, `accounting.statement_snapshot` et `accounting.statement_line`. Le reçu conserve le lien source/écriture/ligne, l'empreinte et la couverture des lignes source. Les contrôles rapprochent les montants de la balance et du journal, protègent les lignes source contre une édition et empêchent leur réexportation vers Sage. Le cycle humain de validation reste celui du journal existant. Aucun double flux d'écriture vers le SQL normalisé n'est ouvert.

Le schéma PostgreSQL normalisé reste la cible : 150 tables, 727 clés étrangères, 304 index explicites, 20 schémas. Aucun DDL ni nouvelle migration dans cette version. L'audit statique ne relève pas d'erreur structurelle ; il ne garantit pas l'exécution réelle des migrations ni l'intégrité des données hébergées. Les relations normalisées ne sont pas toutes des clés étrangères physiques du registre pilote. Le rapprochement et la publication contrôlée restent nécessaires. Le champ historique `version` de l'API et le contrat des rapports de recette restent compatibles ; `release` identifie `4.0-rc1`.

## Ce qui n'est pas déduit d'un grand livre

Pas de création fictive de factures, lignes de produits, échéanciers, fiches tiers, règlements, relevés bancaires, immobilisations ou déclarations de TVA. Ces objets demandent des sources dédiées et des identifiants de rapprochement. Le rapprochement, le diagnostic financier, le reporting et Power BI doivent utiliser leurs sources approuvées. La synchronisation native Sage, le raccordement transactionnel direct normalisé et la recette Neon/Cloudinary restent ouverts.

## Vérification

`python tests/test_sage_distribution_v4.py` : reprise de 3 écritures et 6 lignes, une balance unique, approbation distincte, grand livre, balance, intégrité et restauration, refus de réexportation ; second fichier fictif : 2 écritures, 4 lignes et 43 rubriques analytiques avec mapping approuvé.

`python tests/smoke_sage_distribution_v4.py` : véritable API locale appelée depuis Chromium via transport de test.

`python tools/audit_cloud7.py --output audit.json` : audit statique SQL/front/back.

Voir `docs/V4_TEST_RESULTS.json` et `docs/V4_AUDIT.json`. 14 scripts ciblés exécutés avec succès ; pas d'exécution PostgreSQL, ni de test du fichier réel de l'utilisateur. Les 50 profils PostgreSQL restent à exécuter dans l'environnement de recette autorisé. Aucun nouvel identifiant ou paramètre `.env`. Aucun changement GitHub distant réalisé. Ne pas utiliser en production avant réception.
