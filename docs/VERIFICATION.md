# Vérifications effectuées

## Recette réalisée

- Syntaxe JavaScript : `node --check frontend/app.js` (réussie).
- Compilation Python : `python -m py_compile backend/server.py` (réussie).
- Chromium piloté par Playwright : chargement direct du contenu HTML, navigation des 18 modules et de l'espace sectoriel, création d'une société et d'un exercice, création et modification de données, édition de cellule, suppression réversible et restauration, import d'un grand livre fictif, balance, analyse, tests de formule et de VAN. Aucun événement `pageerror` pendant ce parcours. Contrôle visuel bureau et mobile effectué.
- Le lecteur Sage a été éprouvé sur les quatre fichiers communiqués, sans les incorporer à la livraison : 10 380 lignes, dates 2023–2026, 0 erreur de format, 0 écart global débit/crédit et 0 écart de solde cumulé. Les quatre exports ont été décodés en CP850. La situation 2026 observée s'arrête le 30/09/2026. Ces contrôles sont arithmétiques, pas un audit de la comptabilité.
- FastAPI `TestClient` : page HTML et `/api/health` ; lecture d'un XLSX fictif ; création de fichiers XLSX, DOCX et PPTX à partir d'un tableau fictif ; OCR d'une image fictive avec Tesseract fra+eng, restitution du texte « FACTURE TEST / TOTAL 1000 MAD ». Aucune donnée réelle dans les fichiers de test livrés.

## Limites de la recette

- La politique Chromium de l'environnement bloque les navigations `file://` et `http://127.0.0.1`; l'essai de l'interface a donc été réalisé par chargement direct du contenu HTML dans un contexte isolé. La persistance IndexedDB après fermeture/rechargement et la communication navigateur/API sur une origine locale normale restent à tester sur le poste de destination. Le serveur auxiliaire lui-même a été testé via TestClient.
- Tous les formulaires sont générés depuis le catalogue ; le parcours de recette ne vérifie pas chaque champ des 109 formulaires ni toutes les relations et validations SQL. La personnalisation no-code et le workflow ont des limites locales. Les préfixes comptables sont indicatifs ; les états officiels et le mapping CGNC ne sont pas certifiés.
- PostgreSQL et les migrations Avialux ne sont pas exécutés ici. Le socle SQL précédent et son script de test sont fournis inchangés, sans certification d'exécution.
- Les fichiers Office de recette sont vérifiés pour leur création et leur format de conteneur ; l'affichage dans toutes les versions de Microsoft Office n'a pas été testé. Le moteur OCR n'est pas un extracteur structuré de factures/relevés et n'a pas été évalué sur des documents réels.
- Le dépôt n'a pas été cloné ni publié ; aucune licence Avialux n'a été confirmée. Pas de déploiement SaaS, connexion comptable directe, sécurité multi-utilisateurs, intégration Power BI native ni authentification de production.

## Reproduire

Après installation des dépendances du serveur, lancer `python tests/smoke_api.py`. Pour le navigateur, installer Playwright (`python -m pip install playwright`, puis `python -m playwright install chromium`) et lancer `python tests/smoke_browser.py`. Si Chromium système est disponible, le script l'utilise ; autrement Playwright doit disposer d'un navigateur installé. Les tests ne nécessitent aucun document utilisateur.
