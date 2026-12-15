# V5.1 — Générateur SQL cumulatif de recette

Base examinée : da121d6a7faaca08dd673a4ce1e66d2de3b9afbd. Aucun SQL exécuté en local, aucun accès Neon ou écriture de production.

Les 33 sections historiques ont été reproduites à l'identique par comparaison des sources Git archivées et des sections du cumulatif. Le générateur utilise l'audit du lot précédent, le blob historique épinglé, la liste ordonnée des sources, puis produit une nouvelle recette depuis les blobs actuels du SHA exact. La section 10 comprend ainsi le correctif actuel SECURITY DEFINER du trigger différé operations.rc262_check. L'enveloppe historique est conservée et un opt-in de session supplémentaire est exigé avant le DDL. Les scripts historiques ne sont pas modifiés.

Les huit tests locaux du générateur et les huit tests locaux d'inventaire ont été réexécutés sur des dépôts Git synthétiques, avec succès. Les quatre blobs des deux modules et des deux suites correspondent aux fichiers testés. Le générateur écrit uniquement dans un nouveau dossier, avec un manifeste SHA-256. La CI génère le manifeste depuis son checkout exact ; génération effective complète et exécution physique du nouveau cumulatif restent à confirmer.

Correction CI : le job local du SHA 17d27137e7e664d33f1d2bcb559e750912d5ef30 a échoué sur test_reception_v4rc14.py (Unexpected test inventory, test_frontend_consumer_inventory_v51.py). Le SHA de départ présente le même échec de l'étape de recette ; ses neuf jobs PostgreSQL sont réussis. Les trois tests d'inventaire frontend, SQL historique et générateur cumulatif sont désormais enregistrés dans run_recipe.py. Les fichiers SQL et de documentation du lot deviennent obligatoires au packaging. Aucun test retiré ni exempté.

La prochaine étape est l'exécution physique du cumulatif dans un cluster PostgreSQL synthétique isolé, le contrôle du refus sans opt-in et la conformité de structure, droits, fonctions et RLS. L'installation cumulative n'est pas une migration des 19/20 tables historiques ni une autorisation de production. NO-GO exploitation.

## Extension de la recette de restauration cumulative

Le candidat a75d4ca6e07cca89adcdc266685b272d9d008af8 dispose d'une preuve d'installation de 162 tables sous PostgreSQL 16 et d'une preuve de restauration de 147 tables sous PostgreSQL 18. Ces preuves ne sont pas interchangeables. Les 15 tables restantes appartiennent au schema cloud4. La nouvelle option `--cumulative-sha` du banc de restauration genere le SQL depuis le checkout exact, exige le manifeste et les 20 roles techniques NOLOGIN, installe le catalogue et compare les donnees, les colonnes, les cles etrangeres, les indicateurs RLS, les vues et les sequences entre deux instances jetables. Elle utilise une identite fictive et des ecritures equilibrees synthetiques.

Le controle prealable accepte le kit exact et rejette sept mutations synthetiques. Le banc natif et la CI sont prepares ; une preuve physique de ce mode reste indispensable. Les 15 tables Cloud4 ne sont pas toutes peuplees par ce scenario. La restauration native omet volontairement les ACL et proprietaires ; les droits minimaux sont recrees pour les tests, pas pour l'exploitation. Pas de replay de droits de production, pas de bascule, NO-GO.
