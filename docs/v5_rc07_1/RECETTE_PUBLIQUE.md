# Recette publique RC07.2

Ce perimetre exclut explicitement le registre Excel historique. Les trois CSV neutres sont regeneres par `python -m tools.prepare_public_recipe` et compares aux empreintes originales RC06.5. Le registre original demeure dans l'archive cumulative privee ; SHA-256 : `424400a395b94c48eb8985850d31a58ee05af8ef17ecab3e347bbed83c2274de`.

La recette publique ne valide pas l'integrite du registre ni le rapprochement du manifeste Alpha. Le test patrimoine complet est remplace uniquement dans cette recette par un test de fichiers neutres. Les rapports portent une portee publique distincte ; ils ne satisfont pas la reception finale. Les commandes strictes sans `--public-recipe` exigent toujours le registre original. Aucune autorisation de production.
