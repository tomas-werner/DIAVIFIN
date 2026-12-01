# DIAVIFIN V2.0 — Dossier de réception et décision de déploiement

**Décision à la RC20 : NON AUTORISÉ pour la production.** Le logiciel est un pilote avancé. Les tests ci-dessous doivent être effectués sur une infrastructure de recette privée, par les responsables désignés. Aucune affirmation de validation métier, fiscale, PostgreSQL ou de sécurité indépendante n'est déduite des tests SQLite. Les responsables et seuils proposés sont à confirmer par l'entreprise, pas des engagements déjà approuvés.

| Porte | Responsable proposé | Preuve attendue / critère d'acceptation | État RC20 |
|---|---|---|---|
| G01 — Livraison | IT | Archive intacte, empreintes, dépendances contrôlées, recette rapide sans échec | Contrôles locaux disponibles |
| G02 — PostgreSQL | DBA / IT | Exécution du socle et migrations en bases jetables distinctes, 6 jobs PG, RLS testée sur deux sociétés, transfert des 18 tables et restauration native | Bloquée : serveur/driver absents |
| G03 — Architecture | Architecte / DBA | Périmètre relationnel exhaustif choisi, source de vérité unique, rapprochement des nombres de lignes et montants, rollback éprouvé | 12 tables couvertes sur 132 ; pas de bascule |
| G04 — Sécurité | RSSI / IT | Audit indépendant, MFA, moindre privilège, ACL OS, TLS réel, règles de diffusion, test négatif inter-dossiers, vulnérabilités et correctifs | Contrôles synthétiques seulement |
| G05 — Comptabilité | Responsable comptable | Extractions Sage, balance officielle et bilan/CPC/ESG comparés, plan comptable et mapping CGNC signés, fiscalité validée | En attente |
| G06 — Cycles métiers | Finance / ADV | Factures, règlements, lettrage, périodes et avoirs rapprochés ; immobilisations, fiscalité et processus non couverts validés ou exclus | En attente |
| G07 — Immobilier MPI | ADV / finance / notaire | Acquéreurs, titres, biens, avances, chèques, Daam Sakane et fichiers indépendants notaire/banque concordants ; anomalies et annulations traitées | En attente |
| G08 — BI | Contrôle de gestion / IT | Requêtes M/DAX exécutées, rapports Power BI conformes, RLS diffusion testée, actualisation et export contrôlés | En attente |
| G09 — Continuité | IT / DBA | RPO/RTO et rétention approuvés ; backup hors site chiffré, restauration isolée et clés récupérables, test incident | Exercice SQLite synthétique réussi |
| G10 — Capacité | IT / métiers | Volumes/utilisateurs cibles définis et testés ; latences et erreurs compatibles ; pas de perte de mise à jour | Petit test de concurrence seulement |
| G11 — Formation | Responsables métiers | Comptes réels et périmètres approuvés, formation et recette signées par les utilisateurs | En attente |
| G12 — Go/no-go | Direction / IT / finance | Toutes les portes bloquantes validées, périmètre et procédures de repli approuvés, journal de décision et date | NON AUTORISÉ |

## Procédure de recette sur infrastructure cible (non exécutée ici)

1. Créer un environnement isolé de la production avec données fictives, réseau privé et comptes SQL non privilégiés pour les usages applicatifs. Exécuter les 6 jobs PostgreSQL de `.github/workflows/recipe.yml` dans leurs bases `diavifin_test_*` distinctes. Ne jamais réutiliser un nom/compte de production. D'abord contrôler le SQL et les migrations, puis les politiques RLS et les écritures concurrentes. Les scripts sont documentés dans RC12–RC14. En cas d'échec, conserver les journaux sans données sensibles et corriger avant la suite. GitHub privé : dépôt et workflow à créer/exécuter sous le compte de l'entreprise ; aucune publication effectuée.
2. Arrêter et sauvegarder la copie de recette. Vérifier le schéma SQLite (ou recette PostgreSQL distincte), configurer comptes, politiques de lecture/écriture et MFA. Le précontrôle RC20 ne certifie pas les habilitations réelles. Test de refus d'un accès direct au dossier d'une société non assignée, lecture filtrée, changement de droits pendant un export, refus de réutilisation d'OTP, révocation de sessions. Confirmer les accès à chaque famille sensible et aux fichiers exportés.
3. Rapprocher les sources officielles MPI (extraits 2023–2026, états signés, fichiers client/ADV/notaire et banque) dans un espace restreint. Pas de données confidentielles dans le ZIP ni les logs de test. Vérifier les totaux, pièces manquantes, avances et périodes partielles. Laisser une donnée inconnue comme inconnue. Toute divergence non expliquée est bloquante pour le périmètre concerné.
4. Réaliser les parcours métier avec deux personnes distinctes : collecter un document, créer la balance, mapper les comptes, générer un état brouillon, contrôler puis approuver un rapport ; saisir facture/échéance/règlement, lettrer et vérifier l'encours ; contrôler l'avance immobilière, le chèque et le rapprochement notaire ; produire rapport et CSV, puis tester le modèle BI. Renseigner date, référence de preuve, résultat attendu/obtenu, anomalie, responsable et décision dans un registre de réception privé.
5. Mesurer la capacité et la reprise sur volumes représentatifs validés. Les mesures de la RC20 n'établissent pas un SLA. Définir RPO/RTO, planning sauvegardes, rétention, escalade, supervision et repli. Ne pas écraser l'ancienne base ni retirer Sage comme référentiel officiel. Aucun passage à la V2.0 sans autorisation formelle.

## Réception par collaborateur — exercice de formation (fictif)

- Analyste : sélectionner le bon dossier/exercice, importer le grand livre, traiter les anomalies, préparer l'état brouillon, soumettre ; ne pas approuver ses propres travaux.
- Responsable finance : revoir les sources, contrôler les ratios et le mapping, traiter les réserves, approuver selon les habilitations ; contrôler l'obsolescence des rapports avant BI.
- ADV : identifier le bien par programme/code et titre foncier, vérifier acquéreur/avance/cheque, isoler les fonds notaire, documenter les écarts et vérifier la preuve bancaire.
- Administrateur : gérer comptes, MFA, politiques et droits minimaux ; surveiller les compteurs d'exploitation, organiser les sauvegardes et les essais de restauration ; aucun accès implicite aux données métier hors affectation.

Le déploiement définitif s'appellera **DIAVIFIN V2.0**. Le candidat RC20 n'est pas cette mise en service.
