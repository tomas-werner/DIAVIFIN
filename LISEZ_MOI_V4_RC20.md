# DIAVIFIN V4.0 — candidat de réception finale RC20

**Périmètre gelé. NO-GO production.** Ce paquet ne crée aucune nouvelle fonctionnalité métier et ne lève aucun garde-fou de recette. Il rassemble la réception technique sur une archive publique vérifiée. Le registre de 19 tables reste la source opérationnelle ; le modèle de 150 tables reste la cible. Les 115 formulaires ont une cible déclarée, mais seuls 35 possèdent un parcours conditionnel de projection ; les 80 autres ne sont pas migrés. Ne pas utiliser les bases de recette pour la production.

## Réception technique unique

1. Publier le code public sur votre dépôt privé autorisé (aucun `.env`, aucune clé, aucune donnée client). Ne pas publier de documents MPI. Vérifier le diff avant commit/push.
2. Dans GitHub Actions, lancer manuellement **DIAVIFIN V4 final technical reception (no deployment)** sur le commit candidat. Un ZIP est produit une seule fois ; toutes les recettes téléchargent cette même archive. Aucun secret Neon, Cloudinary ou Sage n'est requis. La recette utilise des bases PostgreSQL 16 Docker jetables et des données synthétiques.
3. Télécharger `final-reception-report` et les preuves `final-evidence-*`. Les 53 profils PostgreSQL incluent maintenant les scénarios RC10 concurrence et RC19 administration, auparavant séparés du bilan global. Le contrôle exige les sept lots, la lecture SQL physique, leur nettoyage, l'audit statique, tous les scripts locaux Linux et tous les parcours navigateur (y compris la navigation réelle sur loopback). Les huit omissions locales déjà identifiées doivent être couvertes par PostgreSQL. Un rapport manquant, ancien, incomplet, dupliqué, lié à un autre commit ou manifeste est refusé. Un résultat structurellement valide n'est pas une attestation cryptographique ni une autorisation de production.

Alternative sur Linux/WSL avec Python, Node, Chromium/Playwright, nginx, OpenSSL, Tesseract fra/eng, Docker local et client PostgreSQL : extraire le ZIP dans un emplacement neuf, installer `backend/requirements-postgres.txt` et `httpx playwright`, puis `python -m playwright install chromium` (dépendances système nécessaires). Conserver le même commit de source (`COMMIT` = 40 caractères hexadécimaux du commit candidat). Créer un dossier de rapports **hors du paquet**. Commandes :

```bash
python -m tools.verify_release
python -m tools.final_reception plan --commit "$COMMIT" --report /tmp/plan.json
python -m tools.final_reception local --commit "$COMMIT" --report /tmp/evidence/phase-local.json
python -m tools.final_reception browser --commit "$COMMIT" --report /tmp/evidence/phase-browser.json
python -m tools.final_reception architecture --commit "$COMMIT" --report /tmp/evidence/phase-architecture.json
for shard in 0 1 2 3 4 5 6; do
  python -m tools.final_reception postgres --shard "$shard" --commit "$COMMIT" --report "/tmp/evidence/phase-postgres-$shard.json" || exit 1
done
python -m tools.final_reception merge --commit "$COMMIT" --reports /tmp/evidence --report /tmp/final-reception.json
```

Les recettes sont isolées ; le programme de réception ne charge pas le `.env` réel. Les rapports sont créés sans écraser un fichier existant. Ne pas modifier le manifeste pour faire passer un contrôle. Les phases peuvent être exécutées indépendamment. Les tests de données réelles ne doivent pas être exécutés par cette chaîne.

## Conditions restant à fermer, sans nouvelle extension fonctionnelle

| Condition | Responsable et preuve attendue |
|---|---|
| Migration complète | Développeur : mapper les 80 formulaires restants, les champs/états exclus, reçus, droits, approbations et historique ; tester source unique et bascule sans pertes. |
| PostgreSQL/Neon | IT : rapport des 53 profils puis recette sur branche dédiée et contrôles TLS, habilitations, restauration. |
| Cloudinary | IT : canari chiffré, lecture et restauration hors site sur espace de recette. |
| Sage | Métier/IT : identifier édition et interfaces, adapter et valider le connecteur natif, éviter doublons et comparer les journaux. |
| Power BI | Métier : actualisation Desktop/Service, relations et confidentialité validées. |
| Imports avancés | Développeur/métier : OCR des scans, capacité et affectations multi-factures selon périmètre arrêté. |
| Comptabilité | Responsable comptable : CGNC, règles fiscales, rapprochement des états réels autorisés. |
| Sécurité | IT : audit indépendant, politique des droits et données, rotation et protection des secrets. |
| Infrastructure | IT : serveur cible, domaine, HTTPS, surveillance, sauvegardes hors site et retour arrière testé. |
| Autorisation | Direction : recette utilisateurs, formation, décision écrite de mise en service. |

Le guide précédent de configuration `.env` est compatible. Le diagnostic `python -m backend.integration_readiness --network` est à exécuter uniquement sur le poste autorisé, avec une configuration de recette. Les profils TLS privés RC13 restent des profils **SQLite synthétiques** ; ils ne sont pas des profils de production. Aucune connexion externe, aucun déploiement, aucune suppression de code de conservation ni bascule automatique n'est effectuée par ce paquet. Ne pas changer les clés existantes. Après réception et autorisation, seule la maintenance corrective, sécurité et réglementaire est prévue. Ne nommer V4.0 FINAL qu'une livraison réellement validée.
