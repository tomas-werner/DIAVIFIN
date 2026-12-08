# DIAVIFIN V4.0 RC14 — Réception générale

**Candidat de recette, NO-GO production.** Le registre pilote de 19 tables reste l'unique source d'écriture. La cible relationnelle de 150 tables n'est pas le registre de production. Les paramètres `.env` RC13 sont compatibles ; conserver les clés et sauvegarder avant toute installation.

## Contrôles

- Vérification statique des migrations 001–026, des relations et index, du contrat API, du catalogue et du code Python/JS (`tools/audit_cloud7.py`).
- Exécution locale des scripts indépendants, bases SQLite fictives et clés temporaires (`run_recipe.py`). Les rapports partiels sont explicitement distingués des rapports exhaustifs. Les 83 scénarios navigateur peuvent être exécutés séparément avec `--browser-only`.
- 51 profils PostgreSQL 16 isolés : le lanceur vérifie l'identité de la base, les résultats et la relecture physique ; un SKIP inattendu bloque le profil. Les omissions SQLite documentées ne valent pas exécution PostgreSQL. La réception rattache huit omissions PostgreSQL connues à leurs profils dédiés, refuse les autres omissions et exige la couverture complète.
- Les rapports d'exécution de la RC14 sont livrés séparément de l'archive pour éviter un cycle d'empreintes : ils portent l'empreinte du manifeste du ZIP exact. Le rapport d'architecture statique est fourni dans `docs/V4_RC14_AUDIT.json`.

## Commandes (depuis l'archive décompressée, dépendances installées)

```bash
python -m tools.verify_release
python -m tools.reception_v3 --report ../plan-rc14.json
python run_recipe.py --jobs 4 --report ../local-rc14.json
python run_recipe.py --browser-only --report ../browser-rc14.json
python -m tools.reception_v3 --execute --report ../reception-rc14.json
```

La dernière commande rejoue les recettes locales et navigateur, l'audit et la recette PostgreSQL isolée. Docker local, psql, psycopg et les dépendances sont nécessaires. `--no-browser` permet un diagnostic partiel mais ne peut pas produire une réception technique complète. `--only NOM` est réservé aux tests ciblés. Ne jamais utiliser un DSN réel dans les tests. Les workflows GitHub distincts produisent les rapports locaux/navigateur et les sept lots PostgreSQL. Ces résultats ne constituent pas une signature de production.

## Vérification métier à mener sur un dossier fictif représentatif

1. Import Sage : vérifier le nombre de brouillons, les journaux, les lignes, débit = crédit et la reprise sans double import ; approuver avec un utilisateur indépendant.
2. Import Excel/CSV et PDF structuré : contrôler tiers, comptes, factures, échéances, paiements et relevés ; vérifier les zéros initiaux, le solde de départ et de fin, l'archive chiffrée.
3. Contrôler les encours avant/après approbation, les propositions uniques de lettrage et de rapprochement, les immobilisations, la TVA documentaire, les 13 tables BI et leurs clés de société.
4. Comparer les états financiers à un mapping validé et au grand livre de référence. Tester l'absence de droit d'un utilisateur d'une autre société.
5. Simuler une modification concurrente et une interruption d'import ; contrôler l'annulation transactionnelle, la restauration et la piste d'audit.

## Conditions externes non levées

- Recette PostgreSQL 16 et Neon réelle, contraintes, RLS, performances, sauvegardes natives.
- Migration intégrale : reçus, historiques, documents, droits et données non mappées ; aucune double écriture.
- Sage natif selon l'édition et les interfaces autorisées ; retours CSV neutres actuellement.
- Power BI Desktop / Service et contrôle de confidentialité.
- Fiscalité et mapping CGNC validés par les responsables compétents ; OCR et PDF multipage non intégrés.
- Serveur distant, SSH, Cloudinary, sauvegarde hors site, tests de charge, sécurité indépendante et accord formel des responsables.
