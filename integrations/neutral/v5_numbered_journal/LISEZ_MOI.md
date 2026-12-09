# DIAVIFIN V5.0 Alpha — Numérotation transactionnelle des écritures

**NO-GO production.** Service limité à la recette PostgreSQL synthétique Cloud4. Ne jamais installer ce lot sur une base de production, sur le registre pilote, ni sur une branche contenant des données réelles. Le build applicatif demeure `4.0-rc22`. Aucun changement des 49 fichiers SQL historiques.

## Contrat et périmètre

- Une nouvelle demande `v5auto_...` contient la société, le journal, la période mensuelle, la date comptable, le libellé et 2 à 500 lignes avec comptes validés et débits/crédits MAD exacts. La demande ne contient pas de numéro d'écriture. Le service vérifie l'identité individuelle et le rôle analyste. Il refuse les périodes ambiguës ou closes et les journaux et comptes non admissibles via le moteur Cloud4 déjà existant.
- Numéro de recette `V5A-000000000001` : compteur distinct par société, journal et période mensuelle, calculé sur le maximum des numéros de même format déjà présents (y compris les écritures rejetées et supprimées logiquement), sous le verrou commun par société. La contrainte unique existante `(company_id,journal_id,period_id,entry_number)` constitue un deuxième garde-fou. Les anciens numéros ne sont ni renumérotés ni supprimés. Le compteur ne dépasse pas 999999999999.
- Ce format n'est pas une règle légale CGNC, ni une garantie de numérotation sans trous ou annuelle. Les anciennes écritures manuelles restent autorisées par le service historique Cloud4; le préfixe n'est donc pas une preuve de provenance exclusive. Les modifications administratives directes, la suppression physique, les importations non coordonnées et les écritures historiques hors du format sont hors garantie. La politique de séquence définitive, le traitement de la numérotation annuelle et la conformité réglementaire doivent être approuvés avant production.
- Réutilisation de `cloud4.submit`, `cloud4.submission`, `accounting.journal_entry`, `accounting.journal_line` et des triggers d'audit. Le même auteur et la même demande, avec le même contenu courant, reçoivent le même ID et numéro. Une demande divergente ou réutilisée par un autre auteur est refusée. Une correction via `cloud4.amend` conserve le numéro; l'ancien contenu devient un conflit. La validation ou le rejet passe toujours par `cloud4.decide`, avec un responsable distinct. Aucun comptage automatique des brouillons dans les états financiers.
- Relecture du contenu et des statuts réels dans SQL, puis contrôle de la réponse par Python avant commit. Le client ne tente jamais automatiquement un retry; après une erreur réseau, inspecter la demande avec le service existant et utiliser le même identifiant seulement après vérification. La recette vérifie les cas de concurrence et d'annulation; les résultats physiques ne sont pas présumés.

## Installation en recette

Le fichier `integrations/neutral/v5_numbered_journal/01_INSTALL_RECETTE.sql` ajoute une fonction et un rôle sans privilèges directs sur les tables métier. Installation avant les fixtures, sur une cible Cloud4 neuve et isolée après les lots précédents. Ne pas coller ce SQL sur une base Neon de production. Il exige un nom de base de recette spécifique et une base normalisée sans organisation ni registre pilote. Le profil de recette local `cloud-journal` réalise l'installation dans l'ordre et crée des identités synthétiques distinctes.

```sh
python -m backend.normalized_numbered_journal --recipe-only --input integrations/neutral/v5_numbered_journal/02_SAISIE.example.json
python tests/test_normalized_numbered_journal_v5alpha.py
python -m tools.recipe_postgres_rc301 --execute --profile cloud-journal
```

Les IDs de l'exemple sont fictifs, à adapter exclusivement à la recette. Une connexion individuelle au rôle de recette est requise et ne doit pas être enregistrée dans Git. Le CLI écrit des données synthétiques dans la base de recette; la commande de tests locaux n'écrit pas dans PostgreSQL. La dernière commande utilise Docker et PostgreSQL en isolation, avec une base jetable.

## Limites de livraison

Les tests Python et le contrat SQL statique ne remplacent pas PostgreSQL physique. Aucun raccordement HTTP ou frontend, aucune contrepassation, clôture annuelle, numérotation légale ou migration de production. Le traitement comptable reste à valider avec Finance, ainsi que l'activation réelle du moteur, la migration et l'ensemble des intégrations. Ne pas renommer cette livraison FINAL.
