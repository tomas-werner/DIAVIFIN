# V5.1 — Générateur SQL cumulatif de recette

Base examinée : da121d6a7faaca08dd673a4ce1e66d2de3b9afbd. Aucun SQL exécuté en local, aucun accès Neon ou écriture de production.

Les 33 sections historiques ont été reproduites à l'identique par comparaison des sources Git archivées et des sections du cumulatif. Le générateur utilise l'audit du lot précédent, le blob historique épinglé, la liste ordonnée des sources, puis produit une nouvelle recette depuis les blobs actuels du SHA exact. La section 10 comprend ainsi le correctif actuel SECURITY DEFINER du trigger différé operations.rc262_check. L'enveloppe historique est conservée et un opt-in de session supplémentaire est exigé avant le DDL. Les scripts historiques ne sont pas modifiés.

Les huit tests locaux du générateur et les huit tests locaux d'inventaire ont été réexécutés sur des dépôts Git synthétiques, avec succès. Les quatre blobs des deux modules et des deux suites correspondent aux fichiers testés. Le générateur écrit uniquement dans un nouveau dossier, avec un manifeste SHA-256. La CI génère le manifeste depuis son checkout exact ; génération effective complète et exécution physique du nouveau cumulatif restent à confirmer.

Correction CI : le job local du SHA 17d27137e7e664d33f1d2bcb559e750912d5ef30 a échoué sur test_reception_v4rc14.py (Unexpected test inventory, test_frontend_consumer_inventory_v51.py). Le SHA de départ présente le même échec de l'étape de recette ; ses neuf jobs PostgreSQL sont réussis. Les trois tests d'inventaire frontend, SQL historique et générateur cumulatif sont désormais enregistrés dans run_recipe.py. Les fichiers SQL et de documentation du lot deviennent obligatoires au packaging. Aucun test retiré ni exempté.

La prochaine étape est l'exécution physique du cumulatif dans un cluster PostgreSQL synthétique isolé, le contrôle du refus sans opt-in et la conformité de structure, droits, fonctions et RLS. L'installation cumulative n'est pas une migration des 19/20 tables historiques ni une autorisation de production. NO-GO exploitation.
