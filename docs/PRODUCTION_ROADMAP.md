# DIAVIFIN — Feuille de route vers V2.0

DIAVIFIN est le référentiel des travaux, analyses et contrôles. La responsabilité du registre comptable officiel (Sage ou DIAVIFIN) doit être confirmée avant toute écriture directe vers un logiciel comptable. La plateforme devra rester utilisable par tous les collaborateurs autorisés, sans accès intersociété non prévu.

| Version cible | Livrables | Critère de passage |
|---|---|---|
| V0.3a | Centre des missions local ; migration de collaboration proposée | Tests navigateur et API de régression, aucun fichier réel dans le pack |
| V0.3b | Serveur FastAPI/SQL, migrations, identités, sessions, accès par société et rôle | Tests PostgreSQL sur une base vide et sur migration, tests refus d'accès et conflits de modification |
| V0.4 | Missions, journal, notifications, validation hiérarchique et supervision connectés au serveur | Séparation des rôles, audit, tests simultanés sur deux utilisateurs, sauvegarde et restauration |
| V0.5 | Saisie spécialisée, tableaux et qualité, import Sage multi-profils, mapping et OCR structuré | Comparaison de balances aux références validées ; rejet explicite des imports incohérents |
| V0.6 | États financiers, ESG, CAF, BFR, ratios, diagnostic, risque | Jeux d'essai approuvés, traçabilité de chaque indicateur, valeurs manquantes non assimilées à zéro |
| V0.7 | Rapprochement, factures, trésorerie, financement et fiscalité | Rapprochements partiels/groupés testés, référentiels applicables approuvés |
| V0.8 | Modèle financier intégré, FP&A, valorisation et simulations | Bilans projetés équilibrés, scénarios indépendants, formules versionnées |
| V0.9 | Personnalisation, consolidation, reporting, Power BI et extensions sectorielles | Formules sûres, permissions aux exports et données, recettes par secteur |
| V2.0 | Mise en service avec pilote métier | Validation métier, sécurité, performances, reprise après incident, formation et accord du responsable |

## Règles de production à respecter

- Aucun accès direct au navigateur à la base de données, ni clé ou mot de passe dans le code ou un dépôt. Utiliser un fournisseur d'identité ou une authentification éprouvée, des sessions serveur et MFA. Déployer HTTPS et contrôles d'origine/CSRF appropriés.
- Appliquer les droits côté API et la défense en profondeur côté PostgreSQL. Une identité et son périmètre sont déterminés côté serveur, jamais acceptés comme simples valeurs de formulaire. Tester les lectures, mises à jour, exports et documents hors périmètre.
- Toute écriture importante utilise une transaction, un identifiant et une version. Détecter les mises à jour concurrentes et renvoyer un conflit explicite. Journal d'audit attribuable, protégé et consultable selon les permissions.
- Distinguer les données sources, les retraitements, les estimations et les résultats approuvés. Verrouiller les versions publiées, permettre une nouvelle révision motivée.
- Stockage documentaire isolé et chiffré, accès contrôlé, analyse des fichiers, OCR en tâche bornée, pas de données réelles dans les tests ou GitHub. Définir conservation et purge conformément aux exigences de l'organisation.
- Sauvegarde automatique chiffrée, restauration effectivement testée, surveillance et procédure de reprise. Séparer développement, recette et production.
- Ne jamais présenter une page navigable comme un moteur métier terminé. Chaque module doit avoir une recette de bout en bout et des règles de validation approuvées.

## Décisions d'organisation à recueillir

Périmètre des équipes, effectifs et nombre de sociétés, choix d'hébergement et accès distant, fournisseur d'identité, affectations et permissions, chaîne de validation, statut de Sage, modalités du reporting et suivi du temps, exigences de conservation/sauvegarde, droits sur le dépôt de départ. Ne pas demander de mots de passe ni de clés d'accès dans un chat.


## Roadmap actuelle vers DIAVIFIN V2.0

| Version | Objet | Etat |
|---|---|---|
| RC14 | Transfert du pilote, transactions, droits SQL, recette PostgreSQL | Pilote local testé ; recette PostgreSQL bloquée |
| RC15 | Mapping explicite, balances et états financiers analytiques | Pilote local développé ; mapping CGNC officiel et recette métier à valider |
| RC16 | Encours clients/fournisseurs, échéances et lettrage | Premier pilote développé ; transfert relationnel, immobilisations, fiscalité et recette métier restent à réaliser |
| RC17 | Automatisation financière et dépendances | Pilote livré : calendrier contractuel et dépendances ; automatisation persistante à poursuivre |
| RC18 | Power BI, reporting et multisociétés | Pilote local livré : portefeuille et export CSV ; intégration Power BI réelle non validée |
| RC19 | Immobilier et adaptation sectorielle | Pilote local livré : biens, avances, règlements et notaire ; recette MPI nécessaire |
| RC20 | Recette qualité, audit et dossier de réception | Candidat local livré ; validation sur infrastructure cible, sécurité et formation non réalisées |
| V2.0 | Mise en production définitive | Soumise à toutes les validations |

Le changement de nom ne constitue pas une validation de la production. La RC14 ne transforme pas encore les 18 tables du pilote en un moteur relationnel métier de 132 tables.

**RC17 :** premier moteur de projection contractuelle des encours, 13 semaines, export CSV et registre des dépendances livré en recette. Prévisions complètes, BFR, immobilisations, jobs, validation réelle et PostgreSQL restent ouverts. La prochaine étape RC18 concerne la BI sécurisée ; le déploiement définitif portera le nom V2.0.

**RC20 :** 12 portes de réception explicites, précontrôle et exercice de reprise SQLite. Le passage à V2.0 demeure bloqué par les validations externes et métiers. Ne pas renommer le candidat en version définitive.

**RC21 (complément post-RC20) :** passerelle commerciale 19/132 tables ; recette PostgreSQL réelle et les autres portes de réception restent bloquantes.


## RC22 — volet comptable contrôlé
Saisie en partie double, journal, grand livre, balance et contrepassation intégrés au pilote. Avant V2.0 : plan CGNC/PCSI réel, reprise des écritures et soldes, raccordement Sage et RC15, transfert relationnel des journaux, recette PostgreSQL et validation comptable officielle. Les anciennes écritures restent séparées du journal contrôlé.
