# DIAVIFIN V4.0 — candidat de réception RC21

**Périmètre gelé — NO-GO production.** Cette version traite deux formulaires jusqu'ici hors projection : `imports.batch` et `imports.row_error`. Elle ne crée aucune table SQL. Le registre de 19 tables reste maître ; le modèle normalisé de 150 tables reste la cible de recette. Ne pas supprimer les tables, les reçus, les documents ni les historiques du pilote.

## Migration documentaire

- Lots : format, code cible, état documentaire, nombres de lignes/erreurs, période explicite et payload JSON complet.
- Erreurs : lot parent, numéro de ligne, colonne, code, message et données brutes JSON. Le parent est re-identifié par la correspondance SQL et doit relever du même dossier/exercice.
- JSON : les identifiants internes restent ceux du pilote, y compris les identifiants de documents archivés. Pas de rejeu automatique ni de conversion implicite des nombres décimaux en flottants. Comparaison exacte des valeurs JSON, distinction booléen/nombre, refus des clés dupliquées et des valeurs non représentables.
- Les lignes avec document SQL non transféré, période/parent invalide, champ non reconnu ou valeur non représentable restent préservées hors projection ; le diagnostic expose leurs nombres par motif. Les lignes archivées restent dans le pilote. Les approbations, acteurs, dates d'audit, droits, liens vers les documents et exercice source non porté par la table cible ne sont pas migrés par cette étape.
- Le statut de validation cible est `draft`, la provenance `import`. Le statut documentaire du lot ne constitue pas une approbation. Le JSON n'est pas réinterprété comme un ordre de comptabilisation. La relecture contrôle également les relations et l'absence de lignes inattendues.

Le catalogue comporte 115 formulaires : 35 candidats conditionnels, 2 candidats pour le journal approuvé, 78 conservés sans projection. Même une ligne candidate n'est pas une migration complète. La projection documentaire ne résout pas la bascule transactionnelle.

## Recette et livraison

Le mécanisme de réception unique décrit dans `LISEZ_MOI_V4_RC20.md` reste applicable. La procédure GitHub Actions utilise maintenant l'archive `DIAVIFIN_V4_RC21`. Le profil PostgreSQL `v4-migration` comporte aussi un test de JSONB à haute précision et une erreur liée à un lot. N'utiliser que la base synthétique dédiée. Les tests locaux sur SQLite n'exécutent pas les contraintes PostgreSQL physiques.

Le fichier `.env` reste compatible. Ne pas transmettre de secrets. Exécuter `python -m tools.final_reception plan --commit COMMIT --report /tmp/plan.json` sur une copie de l'archive vérifiée, en remplaçant COMMIT par le commit exact de la version. Dans GitHub Actions, lancer **DIAVIFIN V4 final technical reception (no deployment)** sur le commit candidat. Consulter le rapport de réception, pas seulement la couleur d'un job. Les rapports d'une autre archive ne sont pas acceptés.

Les conditions non fermées demeurent : migration des autres formulaires et métadonnées, bascule à source unique, PostgreSQL/Neon et Cloudinary réels, Sage natif, Power BI Desktop/Service, OCR et capacité, hébergement, validation comptable et sécurité, recette utilisateurs et autorisation. Ne pas renommer ce candidat en V4.0 FINAL. Aucune connexion externe, aucun déploiement, aucune modification GitHub distante n'est réalisée ici.
