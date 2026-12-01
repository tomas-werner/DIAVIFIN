# DIAVIFIN V3.0 RC30.4 — NO-GO production

Le dossier courant est [RC304_RECEPTION.md](RC304_RECEPTION.md). Les portes antérieures ci-dessous sont des archives historiques ; elles ne constituent pas une autorisation. La recette PostgreSQL, les connecteurs natifs, la normalisation, la réception comptable et la sécurité réelle restent des conditions de passage.

---

# Mise à jour RC20 — Cible définitive DIAVIFIN V2.0

Les mentions historiques de V1.0 sont archivées ; la version définitive est V2.0. La décision actuelle est **NON AUTORISÉ**. Le précontrôle RC20 et l’exercice de reprise sont des recettes SQLite synthétiques. Consulter [le dossier de réception V2.0](RECETTE_V2.md) pour les 12 portes, dont PostgreSQL, architecture normalisée, sécurité indépendante, CGNC/fiscalité, MPI, BI et validation IT/métier. Aucune modification du schéma, aucun passage à la production.

# Conditions de production V2.0 — actualisation RC19

**NON AUTORISÉ POUR LA PRODUCTION.** Faire valider les conventions de calcul des avances, les fonds détenus et reversés par les notaires, les aides au logement, les paiements groupés, les rapprochements indépendants, les titres et contrats, le stock et les révisions/annulations de ventes. La RC19 réutilise les 18 tables collaboratives ; la passerelle normalisée reste limitée à 12 tables. PostgreSQL, RLS, migration relationnelle, sécurité indépendante, CGNC/fiscalité, Power BI réel, sauvegardes et restauration isolée, recette MPI et infrastructure restent des conditions bloquantes.

---

# Conditions de production V2.0 — actualisation RC16

**NON AUTORISÉ POUR LA PRODUCTION.** Recette métier obligatoire pour les factures, échéances, paiements et avoirs, y compris les règles de TVA, arrondis, statuts, pièces officielles et contrôles bancaires. Valider les écritures de correction/contrepassation et les cas multidevises avant généralisation. Pas de rapprochement officiel avec Sage, pas de transfert relationnel de ces nouveaux cycles. Les 18 tables pilotes et la projection de 12 tables restent inchangées. Les contrôles RC16 ne remplacent pas PostgreSQL réel, l'audit indépendant, la validation CGNC/fiscale et les essais de charge.

---

# Conditions de production V2.0 — actualisation RC15

**NON AUTORISÉ POUR LA PRODUCTION.** Le générateur RC15 produit des états analytiques figés au stade brouillon. Exiger une recette sur balances et états officiels, un mapping CGNC approuvé, la couverture des retraitements, la gestion des clôtures et la promotion indépendante des résultats. Les comptes absents ne sont supposés nuls qu'après attestation de couverture complète et affectation intégrale des comptes de balance. Les états de la RC15 ne remplacent pas les comptes publiés. PostgreSQL réel, migration relationnelle complète, sécurité, charge et validation métier restent des conditions bloquantes. La RC15 ne modifie pas les 18 tables du pilote.

---

# Porte de validation vers DIAVIFIN V2.0 (RC14)

Nom de mise en production confirmé : **DIAVIFIN V2.0**. Le passage à cette version exige une autorisation formelle après recette IT, métier et sécurité. Le nouveau transfert conserve les 18 tables pilotes, sans migrer automatiquement le modèle métier JSON vers les 132 tables normalisées. Les 12 tables de projection RC13 restent en recette.

Conditions critiques RC14 : PostgreSQL 16 réel, transfert intégral et relecture sur instance isolée ; rôle non privilégié et refus de DDL ; isolation RLS de la projection ; tests concurrents et contrôle de reprise pg_dump/pg_restore ; plan de coupure et retour arrière ; intégration normalisée et validation CGNC/fiscale. Le PostgreSQL de production est désactivé dans cette version : seulement un nom de base diavifin_test_* et une option synthétique explicite. Aucun droit de production accordé.

---

# DIAVIFIN — Conditions de passage à la V1.0 de production

Statut : **NON AUTORISÉ POUR LA PRODUCTION**. La RC9 est une candidate de recette, locale par défaut. Le fait qu'un module soit accessible ou qu'un calcul synthétique passe un test ne signifie pas que le module couvre toutes les opérations ni que ses résultats sont réglementaires.

## 1. Recette de réception

| Chantier | Condition de réception (preuve attendue) | Statut RC4 |
|---|---|---|
| Continuité du pilote | Import d'une sauvegarde V0.9 sur une copie, navigation et tests de non-régression | Tests synthétiques; migration réelle à faire sur site |
| PostgreSQL | Exécuter `tests/test_records.py` avec base jetable, vérifier conflits, historique et reprise après redémarrage | Adaptateur préparé; aucun PostgreSQL disponible pendant cette livraison |
| Tables normalisées | Migrations de base sur instance jetable, contrôles FK/contraintes, API métier et réconciliation du registre avec les tables | Non connecté au pilote |
| Accès et réseau | Matrice droits par société/dossier/module/action/export, comptes nominatifs, séparation de fonctions, MFA/SSO, TLS, journalisation sécurisée et tests d'intrusion | Contrôles dossier/rôle et limitation concurrente des connexions testés ; réseau/MFA/droits fins non validés |
| Comptabilité CGNC | Rapprochement grand livre/balance/bilan/CPC officiels, référentiel de mapping validé et exceptions documentées | Reporté selon décision MPI |
| Calculs financiers | Jeux de référence revus par responsable financier; comparaison résultats, devises, dates, arrondis, versions et cas limites. Exécution et certification côté serveur | RC3 : FI et rapports recalculés au serveur, reçu et fraîcheur contrôlés ; FP&A navigateur ; validation métier toujours nécessaire |
| Consolidation | Périmètre et méthodes approuvés, harmonisation et change, écarts d'acquisition, minoritaires, retraitements intragroupe complets et états comparés au référentiel approuvé | Préconsolidation de gestion, pas de consolidation réglementaire |
| Risques | Paramétrage des seuils, validation méthodologie et procédure de contrôle; pas de probabilité de défaut dérivée sans données | Cartographie et score pondéré indicatifs |
| Fiscalité et juridique | Référentiels locaux et dates contrôlés, responsables identifiés, rapprochement aux déclarations et paiements réels | Calendrier basé sur saisie, aucune règle de droit préchargée |
| Gestion documentaire | Stockage chiffré, droits par document, sauvegarde, rétention, antivirus, intégrité, journal d'accès | Coffre chiffré, droits par dossier/confidentialité et restauration de blobs testés ; métadonnées/DB non chiffrées, antivirus, conservation et droits fins à valider |
| Charge | Dimensionner effectifs/dossiers, volume maximal, imports et exports, temps de réponse; tests simultanés représentatifs | Non validé en charge réelle |
| Reprise d'activité | Sauvegardes chiffrées hors machine, objectifs RPO/RTO décidés, restauration en environnement isolé et exercice de reprise | Copie/restauration SQLite vérifiée synthétiquement |
| Power BI | Valider Power Query M, grain et autorisations, connexion/actualisation testée sur installation réelle | Flux de fichiers, pas de connecteur direct |
| Interface et personnalisation | Recette de chaque page et action; contrôle des formulaires créés; navigation multi-fenêtres et accessibilité; traduction complète | Interface HTML/JS pilote, React/TS cible non portée |
| Exploitation | Support, maintenance, formation, documentation, supervision, validation finale par métiers et IT | À organiser sur site |
| Avialux | Vérifier licence/droits et accès aux sources avant toute reprise | Non fusionné |

## 2. Procédure PostgreSQL de recette (base jetable uniquement)

L'adaptateur SQLAlchemy du registre pilote peut être testé sur PostgreSQL ; ce n'est pas la connexion des 126 tables métiers. Ne jamais pointer un test vers la production. Installer `backend/requirements-postgres.txt`, `httpx` et préparer un serveur PostgreSQL accessible localement, une base vide dédiée dont le nom commence par `diavifin_test_`, et un utilisateur sans accès aux bases de production.

Exemple PowerShell (remplacer les valeurs d'essai; ne pas conserver de mot de passe réel dans Git) :

```powershell
$env:DIAVIFIN_TEST_DATABASE_URL = 'postgresql+psycopg://test:mot_de_passe_test@127.0.0.1:5432/diavifin_test_pilot'
$env:DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST = '1'
python tests/test_records.py
Remove-Item Env:DIAVIFIN_TEST_DATABASE_URL
Remove-Item Env:DIAVIFIN_ALLOW_DISPOSABLE_PG_TEST
```

La recette exige une base neuve. Le workflow `.github/workflows/recipe.yml` prépare un test avec service PostgreSQL jetable, mais il n'a pas été exécuté sur GitHub. Le SQL normalisé `database/DIAVIFIN_database.sql` et ses migrations, notamment `010_group_review.sql`, doivent être testés séparément sur une autre instance jetable; ne pas supposer que les migrations de proposition sont une chaîne Alembic opérationnelle. Il n'existe pas de migration automatique du JSON pilote vers les tables normalisées.

## 3. Sauvegarde et restauration isolée SQLite

Arrêter le serveur avant toute migration de version et sauvegarder la base originale. La procédure ci-dessous ne remplace jamais la base active. Ne pas synchroniser la base SQLite active sur un dossier partagé réseau. Protéger les fichiers et les sauvegardes avec droits système et chiffrement appropriés.

```bash
python -m backend.backup --source data/collaboration.sqlite3 --destination data/backups/recette_avant_migration.sqlite3
python -m backend.restore_copy --source data/backups/recette_avant_migration.sqlite3 --destination data/recette_restore.sqlite3
```

La seconde commande vérifie les clés étrangères, l'intégrité SQLite, les instantanés du dossier, les points de contrôle et le contenu/index/dernière version d'historique de chaque ligne. Elle refuse toute destination déjà existante et révoque les sessions restaurées dans la seule copie. Pour tester le candidat, ouvrir un serveur de recette distinct, avec `DIAVIFIN_DATABASE_URL` pointant vers la copie et sans exposer le réseau. Vérifier la connexion, les travaux et les états puis faire signer la recette de restauration. Le pilote est encore limité à SQLite local; pour PostgreSQL, définir sauvegardes/restaurations natives, tests et objectifs RPO/RTO avec l'IT.

## 4. Décisions d'organisation nécessaires avant la production

- Environnement d'hébergement autorisé, responsable technique et accès distants souhaités.
- Liste des sociétés, nombre de collaborateurs, rôle et affectations, hiérarchie de contrôle, permissions aux documents et exports.
- Politique de sauvegarde (fréquence, rétention, chiffrement, restauration, RPO/RTO), protection des données et validation des traitements par l'organisation.
- Référentiels comptables, juridiques, fiscaux, sectoriels et jeux d'états financiers approuvés, sans mise en ligne publique de données réelles.
- Recette des workflows métiers par représentants de l'équipe, puis pilote en environnement sécurisé, avant bascule de la source de travail commune.

La V1.0 définitive n'est pas un changement de nom de la RC3 : elle exige les preuves et l'accord formel des responsables.


## 5. Recette spécifique RC2 — coffre et SQL normalisé

Avant toute reprise, vérifier que les sauvegardes incluent les blobs, et conserver une copie séparée, protégée et testée de la clé documentaire. La restauration SQLite RC2 vérifie également chaque contenu chiffré; elle refuse un blob ou une clé incorrects. Les métadonnées et la base financière ne sont pas chiffrées par DIAVIFIN. Voir `docs/V10_RC2_RELEASE.md`.

Le job `postgres-normalized-recipe` est distinct du registre pilote et utilise `database/recipe_normalized.sh` sur une base jetable vide. Le fichier `compose.recipe.yaml` ne lance que PostgreSQL de test sur 127.0.0.1:55432. Pour la recette locale, définir un mot de passe fictif via `DIAVIFIN_RECIPE_PASSWORD`, puis `docker compose -f compose.recipe.yaml up -d`. Configurer `PGHOST`, `PGPORT`, `PGUSER`, `PGPASSWORD`, `PGDATABASE` pour cette instance jetable et exécuter `bash database/recipe_normalized.sh` depuis la racine (nécessite `psql`). Ne jamais pointer ces commandes vers une base active. Les deux jobs PostgreSQL restent non exécutés. Aucun accès réseau applicatif n'est autorisé par cette configuration.


## 6. Recette spécifique RC3 — calculs et preuves

Installer Node.js 22 côté serveur. Exécuter `python tests/test_financial_server.py` et `python tests/smoke_financial_server.py` sur données fictives. Vérifier ensuite sur le serveur de recette les mêmes états et formules avec les utilisateurs affectés. Vérifier refus de capture cliente, KPI manquants, approbation partielle documentée, version devenue obsolète, et restauration des reçus. `012_pilot_financial_proofs.sql` est une migration du registre pilote, pas des tables financières normalisées. Il reste à porter la validation des projections FP&A/valorisation côté serveur, à connecter les tables financières normalisées, à effectuer les tests PostgreSQL et la recette métier. Aucun feu vert de production.


## 7. Mise à jour RC4 — exploitation et intégration

- **Accès réseau :** profil TLS de recette avec upstream loopback, hôte/origine exacts, cookies Secure, authentification des outils auxiliaires et limitation des requêtes. Les essais sont in-process, sans véritable terminaison TLS; le proxy, le certificat, les pare-feu, MFA/SSO, antivirus et les droits fins restent à valider sur le site. Aucun accès public autorisé.
- **Sauvegarde :** le fichier complet SQLite est maintenant chiffré AES-256-GCM avec une seconde clé indépendante du coffre. La restauration vérifie les reçus, les documents et le registre, et révoque les sessions. Le chiffrement de la base active, la sauvegarde hors site, la rotation des clés, les ACL et RPO/RTO restent à traiter. Les répertoires temporaires contiennent des copies en clair; utiliser un disque chiffré et restreint.
- **Tables normalisées :** préparation et transfert de recette de cinq tables (société, exercice, période, version financière, rubrique). La préparation sur source SQLite a réussi. Le transfert PostgreSQL est préparé, mais NON exécuté dans cet environnement; aucun changement de source de vérité et aucune synchronisation automatique. Les approbations sont remises à brouillon. Les champs et formulaires exclus apparaissent dans le rapport de préparation.
- **Charge :** 8 éditeurs, 200 lignes d'établissements fictifs et 24 écritures distinctes sur 3 séries sans perte d'actualisation. Ce n'est pas une validation des performances de production.
- **Recette réelle :** HTTP local testé sur port libre; diagnostic administrateur testé en Chromium avec API in-process. Nginx et systemd restent des modèles non exécutés. 20/20 scripts de recette rapide ont réussi (dont la préparation du transfert SQL, hors écriture PostgreSQL).

**La décision V1.0 de production reste bloquée** par l'absence de recette PostgreSQL, de validation métier et réglementaire, de sécurité IT complète, de tests sur la capacité cible et d'accord de l'organisation. Ne pas transformer le profil TLS de recette en déploiement public.

## 8. Mise à jour RC5 — MFA et permissions

- Authentification TOTP par compte, secrets chiffrés avec clé dérivée HKDF du master documentaire, code non réutilisable, récupération locale et révocation des sessions. Tests fonctionnels synthétiques; pas de test SSO, authentificateur physique, audit de phishing ou test d'intrusion. Mode obligatoire disponible, mais opt-in et à configurer après enrôlement.
- Habilitations d'écriture par famille de données et action, plus opérations spéciales, contrôlées dans la transaction serveur. 20 familles et groupe personnalisé. Mode obligatoire : absence de politique = aucune écriture. Les droits de lecture du dossier complet **ne sont pas segmentés**; ne pas autoriser les données réelles sensibles (RH, fiscalité, juridique, etc.) sans architecture de lecture isolée et revue des exports, historiques et dépendances. Une habilitation d'écriture n'est pas une habilitation de confidentialité.
- Deux tables additives du registre; reprise d'un schéma SQLite synthétique au format RC4 et restauration contrôlée testées. PostgreSQL, proxy HTTPS réel, scripts Windows et capacité de production restent non vérifiés ici.
- La décision de déploiement exige un environnement de recette privé, la désignation d'un responsable IT et des responsables métier, la liste des sociétés/comptes/affectations, des états financiers validés et un plan de passage. Aucune mise en production autorisée. La RC5 fournit un socle plus sûr pour la recette, pas une V1.0 certifiée.


## 9. Mise à jour RC6 — confidentialité des lectures

- Consultation filtrée sur 109 formulaires et 836 champs éligibles, sélection explicite, approuvés uniquement par défaut, exclusion des objets imbriqués et des voies de données brutes. Vérifiée via API SQLite et navigateur synthétiques. Le profil filtré interdit les écritures et les calculs dérivés ; un poste de travail à droits de lecture/écriture partiels reste à construire.
- Mode de lecture obligatoire disponible, mais opt-in pour compatibilité. Activer après configuration de toutes les affectations. Ne pas utiliser le mode complet avec des collaborateurs qui ne doivent pas voir l'ensemble du dossier. Les anciennes données déjà remises à un utilisateur ne sont pas rétractables. Les champs libres doivent être classifiés et contrôlés.
- Recette PostgreSQL dédiée aux nouvelles politiques préparée, non exécutée. Le transfert normalisé reste limité au périmètre RC4. La base active reste le registre pilote.
- Avant production : audit indépendant des chemins d'accès et exports, édition transactionnelle filtrée, recette PostgreSQL et migration normalisée, sécurité réseau réelle, référentiel CGNC et tests sur données métiers approuvées, recette collective et autorisation formelle IT/métier. Voir `docs/V10_RC6_RELEASE.md` et `docs/TEST_RESULTS_RC6.md`.


## 10. Mise à jour RC7 — interconnexion et édition ciblée

- Comparaison indicative de la balance et des journaux structurés de même période, calcul serveur en lecture seule, export JSON et anomalies. Ne prouve ni exhaustivité ni concordance avec Sage ; mapping CGNC et recette sur états officiels restent à effectuer.
- Correction du seul montant d'une rubrique de brouillon, avec cible financière explicite, rôle et droit `edit`, jeton opaque à durée limitée et revalidation transactionnelle. Pas de création ni d'édition générique, et aucun accès filtré aux calculs dérivés, historiques ou coffre. Toute autre modification du dossier impose une actualisation. Pas de partage de jetons multi-processus. Audit indépendant indispensable.
- Aucun DDL nouveau. L'attribut facultatif `edit_snapshot` est compris par la RC7 ; vérifier les politiques avant tout retour à une version plus ancienne. Restauration et recette SQLite synthétiques réussies. Le connecteur normalisé reste limité à cinq tables. PostgreSQL, sécurité réseau réelle et recette métier non validés.
- Ne pas utiliser cette version comme source de production avant validation IT et métier. Voir `docs/V10_RC7_RELEASE.md` et `docs/TEST_RESULTS_RC7.md`.


## 11. Mise à jour RC8 — travail collaboratif

- Deux nouvelles tables additives de tâches et événements. Affectations nominatives, temps déclarés, échéances, commentaire, retour et approbation indépendante. La validation de tâche est distincte des validations financières. Recette API SQLite, migration synthétique et parcours navigateur RC8 réussis.
- Accès complet au dossier obligatoire ; aucune confidentialité individuelle à l'intérieur du registre. Les utilisateurs filtrés sont exclus. Les anciennes missions ne sont pas migrées. Alertes de retard à la demande, pas de notifications automatiques ni supervision multisociétés.
- Le test CI PostgreSQL dédié est préparé, non exécuté. Les conditions critiques antérieures restent ouvertes : intégration normalisée, validation CGNC/métier, audit indépendant, proxy réel, capacité cible, sécurité documentaire et validation formelle IT. Voir `docs/V10_RC8_RELEASE.md` et `docs/TEST_RESULTS_RC8.md`.


## RC9 — Personnalisation et UX

Le catalogue no-code dispose de contrôles d'identifiants, de types, de non-destruction et d'ajout facultatif des extensions. Préférences standard isolées par compte/dossier dans le navigateur et non dans la base partagée. La migration des anciennes définitions et la suppression de champs restent hors périmètre ; le serveur doit refuser les changements structurels destructifs. Les nouvelles interfaces ont une recette synthétique ciblée. Vérifier la compatibilité des catalogues existants, le stockage navigateur réel, l'accessibilité et les formats d'import du site avant réception. Les préférences ne modifient pas les habilitations. Aucune nouvelle table. Pas de portage React/TypeScript ni de workflow partagé personnalisable. PostgreSQL, recette métier et audit de sécurité indépendant restent bloquants.


## RC10 - Recette qualité

Les contrôles d’import XLSX et d’export Office ont été renforcés. 28 scripts rapides et 13 parcours navigateur ont réussi, 2 ont dépassé leur délai et 4 ne sont pas relancés séparément. Le diagnostic des prérequis locaux est positif ; cela ne signifie pas que le serveur cible est prêt. Voir `TEST_RESULTS_RC10.md` et `RECETTE_METIER_RC10.md`. Aucun nouveau DDL. Toutes les portes critiques PostgreSQL, architecture normalisée, sécurité, CGNC/fiscalité, infrastructure et réception métier restent ouvertes. **Production non autorisée.**


## RC11 — Intégration comptable

Le connecteur contrôlé crée des balances brouillon et des reçus de collecte via les tables existantes. La passerelle normalisée couvre huit tables en préparation seulement. Le contrôle mémoire des exports MPI a réussi sur la structure et les équilibres, mais il manque les états officiels et le plan comptable détaillé. Validation comptable, sécurité indépendante, écriture PostgreSQL effective et recette complète restent bloquantes. **Production non autorisée.**

## RC12 — Audit de structure et corrections de livraison

La cible normalisée proposée compte 132 tables avec la migration 016 (non exécutée sous PostgreSQL). Le pilote compte 18 tables effectivement créées et vérifiées sous SQLite. Le bootstrap refuse les schémas physiques incompatibles et le mélange pilote/cible. La passerelle reste limitée à huit tables en recette. Le ZIP contient désormais le runner financier et un manifeste SHA-256. La liste d'index candidats et les écarts de dictionnaire figurent dans `ARCHITECTURE_SQL_RC12.md` et `SQL_INVENTORY_RC12.json`. Les validations PostgreSQL, permissions/RLS de production, intégration normalisée, CGNC/fiscalité, recette MPI, audit indépendant et infrastructure réelle restent des portes bloquantes. Aucune autorisation de production.

## RC13 — Projection relationnelle

La passerelle couvre douze tables, en copie de recette uniquement. Registre API en lecture seule avec provenance, droits dossier et refus des copies obsolètes. Politiques RLS et recette réelle deux sociétés / deux comptes SQL préparées, non exécutées. Le compte de lecture doit être dédié et non privilégié. Ne pas utiliser les données réelles avant recette PostgreSQL, validation métier, audit indépendant et contrôle des accès. Aucun passage de source canonique, aucune écriture normalisée opérationnelle. Voir `V10_RC13_RELEASE.md`.

## RC17 — Financial Automation
Calendrier contractuel et registre de dépendances en lecture seule. Pas de nouveau schéma. Les données et simulations réelles, PostgreSQL, RLS et la sécurité indépendante restent non validés. Le calendrier ne constitue pas une prévision de trésorerie exhaustive.


## RC18 — Portefeuille multisociétés

Consultation de rapports approuvés avec preuves serveur et dépendances actuelles, six dossiers maximum, contrôle des droits et empreinte revalidés pour chaque export. Aucun agrégat consolidé. Recette synthétique API et Chromium réussie ; Power BI Desktop/Service, requête M/DAX, RLS BI, passerelle et diffusion réelle à tester. Ne pas réutiliser les CSV hors périmètre ; la révocation des droits n’efface pas les fichiers déjà exportés. Schéma et intégration normalisée inchangés. Les portes PostgreSQL, CGNC/fiscalité, sécurité, charge et recette métier restent ouvertes. Production non autorisée.

## RC21 — Extension commerciale

Sept tables commerciales ajoutées à la passerelle et au registre de recette ; 19/132 au total. La base collaborative demeure canonique, aucun transfert d’approbation ni de données réelles. Les validations PostgreSQL et métier, les autres intégrations relationnelles et l’autorisation de production restent ouvertes. Voir [guide RC21](V20_RC21_RELEASE.md).


## RC22 — volet comptable contrôlé
Saisie en partie double, journal, grand livre, balance et contrepassation intégrés au pilote. Avant V2.0 : plan CGNC/PCSI réel, reprise des écritures et soldes, raccordement Sage et RC15, transfert relationnel des journaux, recette PostgreSQL et validation comptable officielle. Les anciennes écritures restent séparées du journal contrôlé.
