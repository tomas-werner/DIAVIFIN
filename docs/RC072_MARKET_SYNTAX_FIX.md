# Correction bloquante RC07.2 — 11 décembre 2026

Sur le commit e5e8775a39c6d992602214810bf12d69ea5f9c79, GitHub Actions a détecté une chaîne Python non terminée dans backend/budget_commitments.py, ligne 33. Cette erreur empêche l'import du serveur et affecte plusieurs recettes (synthétique, HTTPS/PostgreSQL et infrastructure cloud). Les journaux du job 149840528793 et 149840527872 confirment la même cause.

Le fichier a été reconstruit à partir du commit f018a0c7c4c534b5ca9bba5c9b2928d936dba729, en réappliquant uniquement l'import du calculateur détaillé, le modèle MarketDetail et la route market-preview. Aucun affaiblissement des règles d'autorisation, aucun changement de base de données. Le succès de la correction devra être confirmé par la nouvelle recette.
