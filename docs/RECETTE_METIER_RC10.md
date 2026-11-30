# DIAVIFIN - Cahier de recette métier et décision de déploiement RC10

**Statut initial : À tester sur environnement privé de recette.** Ce document est une grille de réception, pas une attestation de conformité. Chaque ligne doit être affectée à un responsable métier, exécutée avec des sources autorisées, accompagnée d'une preuve (référence interne, capture anonymisée, écart mesuré), puis approuvée. Conserver les preuves dans un espace restreint, sans données sensibles dans les tickets publics. Les référentiels CGNC/fiscaux et les seuils doivent être fournis ou validés par les responsables concernés ; aucun taux légal n'est supposé ici.

| ID | Domaine | Scénario de réception | Résultat attendu | Statut initial |
|---|---|---|---|---|
| M01 | Sociétés | Créer deux sociétés et exercices distincts, affecter des comptes différents | Contexte correct, absence de mélange, droits et historiques isolés | À tester |
| M02 | Groupes | Importer deux liasses approuvées, simuler les éliminations réciproques | Écarts identifiés, bilan équilibré, rapprochement avec consolidation de référence ; méthodes minoritaires et devises hors pilote | À tester |
| M03 | Documents/OCR | Déposer relevé et facture fictifs, extraire, classer, lier et restaurer | Original identique, contrôle des habilitations et validation humaine de l'extraction | À tester |
| M04 | Collecte | Importer Sage et tableaux Excel autorisés, valider correspondances | Totaux et nombres de lignes concordent, manquants/zeros distincts, doublons signalés | À tester |
| M05 | Fiabilisation comptable | Rapprocher balance, journal et états de référence à période identique | Écritures déséquilibrées et écarts détectés ; justifications conservées | À tester |
| M06 | Banque | Rapprocher opérations, chèques, dates et paiements partiels | Solde et allocations exacts, absence de doubles allocations ; groupages complexes hors pilote | À tester |
| M07 | BFR | Contrôler clients, fournisseurs, stocks, échéanciers et agrégats | Concordance aux auxiliaires et aux états officiels, exclusions documentées | À tester |
| M08 | Finance | Choisir versions officielles et mapping CGNC approuvé, vérifier 54 formules | Concordance indépendante des montants et ratios, périodes comparables et traçabilité | À tester |
| M09 | Diagnostic | Expliquer écarts de cohérence et ratios non calculables | Diagnostic reproductible, réserves en cas de données partielles | À tester |
| M10 | Stratégie | Saisir analyse marché/stratégie et hypothèses justifiées | Sources et conclusions identifiées ; benchmarks validés par analyste | À tester |
| M11 | Risque | Créer risque, scoring, contrôle et plan de mitigation | Seuils approuvés, données absentes non remplacées, responsabilités tracées | À tester |
| M12 | Juridique/fiscalité | Créer obligations, dates de dépôt, paiements et retards | Concordance au calendrier validé par le responsable fiscal/juridique ; pas de calcul fiscal automatique non validé | À tester |
| M13 | Business plan | Projeter deux exercices avec bilan d'ouverture et hypothèses validés | Bilan net équilibré et trésorerie cohérente, scénarios séparés | À tester |
| M14 | Trésorerie/financement | Vérifier plan 13 semaines, échéancier constant et échéancier linéaire | Soldes rapprochés, dette soldée sans écart injustifié | À tester |
| M15 | Ingénierie financière | Recalcul indépendant VAN, TRI, DCF, WACC, multiples | Résultats conformes aux hypothèses et conventions approuvées, cas limites signalés | À tester |
| M16 | FP&A | Comparer réalisé/budget/forecast et lancer simulation reproductible | Versions et devises distinctes, paramètres conservés, limites du modèle explicites | À tester |
| M17 | Reporting/BI | Générer et approuver un rapport, modifier ensuite une source, importer CSV dans Power BI | Rapport figé, dépendance obsolète détectée, modèle BI vérifié ; connecteur direct non livré | À tester |
| M18 | Audit | Examiner historiques, acteurs, approbations, sauvegarde/restauration | Preuves cohérentes et traçables, sessions révoquées après restauration | À tester |
| X01 | Missions et équipe | Affecter, soumettre, corriger, approuver une tâche avec comptes distincts | Auto-approbation interdite, temps attribué, validation financière indépendante | À tester |
| X02 | Permissions | Tester lecteur complet, lecteur filtré, éditeur ciblé, contrôleur et comptes révoqués | Aucun champ interdit transmis ; opérations refusées côté serveur ; tester exports et historiques | À tester |
| X03 | Personnalisation | Créer module/champ/formulaire, renommer, importer et tester favoris | Données historiques intactes, collisions bloquées, préférences individuelles | À tester |
| X04 | Secteurs | Valider les champs spécifiques à l'immobilier (titres fonciers, acquéreurs, chèques, avances) | Mapping de données documenté, absence de valeurs par défaut non justifiées | À tester |

## Portes de passage obligatoires

| Porte | Responsable à désigner | Preuve de fermeture | Statut initial |
|---|---|---|---|
| P01 PostgreSQL | IT | CI PostgreSQL sur bases jetables, migrations, transactions et reprise ; version/dépendances figées | Bloquée |
| P02 Intégration normalisée | IT + finance | Stratégie de source unique, mapping complet, rapprochement après transfert et plan de retour ; la passerelle actuelle couvre 5 tables | Bloquée |
| P03 Recette comptable | Finance/comptabilité | Plan comptable CGNC et états officiels signés, résultats recalculés indépendamment | Bloquée |
| P04 Recette fiscale/juridique | Responsable habilité | Règles et dates effectives, références en vigueur, validation de tous les traitements concernés | Bloquée |
| P05 Confidentialité et réseau | IT + audit | Audit indépendant, droits minimaux, MFA, TLS réel, segmentation, antivirus, chiffrement stockage actif et rotation des clés | Bloquée |
| P06 Charge et continuité | IT | Tests volumes et utilisateurs réels prévus, scénarios de panne, restauration chiffrée isolée, planification et objectifs RPO/RTO validés | Bloquée |
| P07 Métier et formation | Responsable équipe | Tests M01-M18 et X01-X04, anomalies corrigées ou réserves acceptées, formation et support | Bloquée |
| P08 Publication privée | IT | Dépôt privé approuvé, CI réussie, inventaire des dépendances/licences et des secrets, plan de rollback | Bloquée |
| P09 Go/No-Go | Direction + IT + finance | Réception signée et autorisation formelle, aucune anomalie critique ouverte | Bloquée |

### Fiche de preuve à remplir pour chaque essai

- Identifiant :
- Responsable et date :
- Version / environnement / compte de recette :
- Références des sources autorisées :
- Résultat attendu et obtenu, écart :
- Preuve conservée (référence interne) :
- Statut : réussi / échec / non exécuté / réserve acceptée :
- Correctif et retest si nécessaire :
- Visa responsable métier / IT :

La recette définitive exige un accord humain. Les tests automatiques sur données fictives ne remplacent pas les preuves ci-dessus. Aucun déploiement public ou accès à des données confidentielles n'est autorisé par ce cahier.
