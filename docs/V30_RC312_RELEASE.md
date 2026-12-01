# RC31.2 | Audit d'architecture et rapprochement des passerelles

## Architecture et décision de conception

Le registre collaboratif pilote (19 tables, données métier sous forme de records/index et état versionné) reste canonique pour la recette. Le modèle SQL normalisé est une cible distincte de projection. Le nouveau parcours prépare ensemble la passerelle commerciale RC21, les six extensions RC31.1 et le journal contrôlé RC26. Il ne transforme pas le modèle normalisé en base transactionnelle du frontend, et ne remplace ni Sage ni Avialux.

```
Frontend autonome (démo) | Frontend serveur (HTML / JS)
                                      |
                       API FastAPI + ACL + workflow
                                      |
                 Registre pilote (SQLite / mode PG pilote)
                                      |
                       Capture cohérente : ID dossier
                          révision + SHA-256 source
                                      |
                       Plan de projection RC31.2
                          /                       \
             RC21 + RC31.1                         RC26
        Pièces / référentiels / journal       Écritures approuvées
                 (26 tables candidates)       (entry et line)
                          \                       /
                  Transaction SQL de recette unique
                  source_map + manifest + binding
                     snapshot scellé + readback
                  Aucun mouvement officiel enregistré
```

La publication de recette est explicitement limitée à une base PostgreSQL jetable et vide, par une fonction opérateur appelée par un test dédié ; aucune route HTTP ne l'expose. Les clés des pièces commerciales et celles des écritures projetées restent distinctes. Les liens de provenance RC27.1 sont explicites, par identifiants, et ne constituent pas une seconde écriture. Le manifeste conserve les liens de provenance en JSON ; ce ne sont pas de nouvelles FK physiques. L'extension réutilise la même transaction, les mêmes référentiels société/exercice/période/compte, et crée les journaux réellement utilisés par les écritures approuvées. Les contrôles de retour comparent les identifiants SQL aux identifiants sources, les montants exacts, les comptes de lignes et l'absence de posting officiel. Les écritures non approuvées ou historiques non gérées et les imports Sage sont exclus du journal projeté. Les autres données hors périmètre restent dans le pilote, sans être considérées comme migrées. Les autres types de provenance (immobilisations et clôture) ne sont pas normalisés dans les liens RC31.2.

Le diagnostic en lecture seule est réservé au contrôleur disposant de lecture intégrale. Une seconde vérification de la révision, de l'empreinte et des droits interdit de retourner des résultats devenus obsolètes pendant le calcul. La page affiche la révision de référence, efface les résultats après un échec et ne publie rien. Les calculs étant fondés sur un instantané, une modification ultérieure impose de relancer le diagnostic.

## Audit par couche

| Couche | Constat RC31.2 | Limite |
|---|---|---|
| SQL normalisé | 19 schémas déclarés, 147 tables, 717 FK, 2 382 colonnes, 267 index explicites | Inventaire statique, sans moteur PostgreSQL ; 528 candidats à revue d'indexation, 5 clauses ALTER non interprétées par l'analyseur |
| Catalogue frontend | 115/115 cibles SQL déclarées ; aucun champ sans correspondance déclaré | La correspondance n'est pas une validation des types, valeurs ni de la migration physique |
| Contrats SQL du pont | 28 contrats de tables/colonnes, 282 contrôles de colonnes (comptage par contrat), aucune colonne manquante détectée | Inclut les deux tables du manifeste créées dynamiquement ; la DDL réelle reste à exécuter |
| Backend | 54 fichiers Python compilables, 150 routes FastAPI, 142 opérations OpenAPI, 111 routes collaboratives/exploitation avec dépendance d'authentification ; zéro doublon méthode/route ou operationId détecté | Les dépendances déclarées ne prouvent pas tous les droits ; les contrôles métier/ACL sont recettés séparément |
| Frontend | 32 routes d'interface reliées à des fichiers existants, 58 scripts JS/inline vérifiés (avec HTML privé), 41 liens littéraux, 5 fetch directs, 26 chemins workspace vérifiés | 27 fichiers utilisent des URL dynamiques non résolues exhaustivement ; tests navigateur ciblés, non recette exhaustive des interactions |
| Intégration | API commune, parcours navigateur sur API réelle en processus, test local de rollback | La cible SQLite de test ne possède pas les contraintes/RLS PostgreSQL ; branche PostgreSQL préparée mais non exécutée |

Le contrôle d'audit est reproductible via `tools/audit_rc312.py`. Le test historique RC1 de revue qui avait atteint sa limite en RC31.1 n'est pas inclus dans la recette ciblée RC31.2 ; il reste à rejouer dans la recette générale suivante. L'audit ne porte pas sur un serveur déployé, ne constitue pas un pentest et ne justifie aucune autorisation de production.

## Corrections de cohérence effectuées

1. Publication combinée préparée, sans doublon de référentiel société ni de pièce comptable. Contrôle du journal utilisé, des montants et des liens de provenance (facture/règlement RC27.1).
2. Réutilisation de la fonction d'insertion RC31.1 dans les deux parcours ; l'ancienne passerelle refuse un plan étendu si son extension est absente.
3. Audit SQL statique de colonnes et correspondances. Script indépendant `database/RC312_unified_audit.sql` : compare les manifestes, sceaux, sommes, identifiants de référence, liens et absence d'écritures officielles sur la cible de recette.
4. Frontend : nouvel écran intégré, contrôle des droits et révisions, gestion d'erreur, absence de résultats précédents après refus, affichage mobile. Alignement des badges de version sans renommer les étapes historiques.
5. Backend : nouvelle route GET authentifiée. Compteur de profils PostgreSQL dans le centre d'exploitation désormais dérivé du lanceur (13). Les anciens tests de version sont alignés.

## Vérifications à faire en production de recette

- Exécuter les 13 profils PostgreSQL sur une infrastructure locale jetable ; confirmer notamment les triggers, les FK composites, le scellement, les privilèges et l'audit indépendant RC31.2. Aucun de ces profils n'a été exécuté ici.
- Normaliser le reste des opérations, historiques et documents, définir le plan de bascule/repli, rapprocher une copie des balances officielles MPI. Le lecteur SQL RC13 ne couvre encore que les 19 tables historiques ; le lecteur RC26 reste distinct. Il faut étendre la lecture/écriture autorisée et valider RLS avant bascule.
- Compléter CGNC/PCSI, workflows, intégration native Sage et Avialux, tests réseau, sécurité indépendante et dimensionnement. Ces points requièrent des données, droits ou infrastructures non disponibles dans la recette actuelle.

Aucune modification des six fichiers sources MPI ni du DDL normalisé existant. Pas de nouvelle table physique, pas de modification de données réelles. **NO-GO production.**
