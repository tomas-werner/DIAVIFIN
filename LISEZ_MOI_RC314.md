# DIAVIFIN V3.0 RC31.4 — Délégations de validation

**Candidat de recette, NO-GO production.** Le périmètre généraliste CGNC, multisociété et multisectoriel de RC31.3 est conservé. MPI reste un exemple privé. Aucun accès Sage/Avialux ni donnée comptable réelle n'est modifié.

## Utilisation

Sur un poste autorisé, suivre les procédures de vérification et d'installation de `LISEZ_MOI_RC313.md`. Ouvrir le portail collaboratif, puis Administration > Circuits de validation (`/workflow-builder`). Sélectionner la société (dossier), l'opération et ses titulaires habituels. Ajouter une délégation, son niveau (contrôle, approbation ordinaire ou renforcée), le titulaire direct, le délégué habilité, les dates de début et fin en UTC et le motif. Enregistrer avec un motif de changement de version. Les écrans collaboratifs nécessitent le serveur ; le HTML autonome est seulement une démonstration.

La délégation est un routage supplémentaire, non un transfert de droits : le titulaire conserve ses propres droits. Les deux personnes doivent disposer d'une habilitation préexistante. Une délégation est limitée à 90 jours, début inclusif et fin exclusive. Les dates de début doivent être à venir ou au plus cinq minutes avant la configuration, pour permettre la saisie immédiate. Un maximum de 50 délégations par opération et une délégation par délégué et niveau dans une version s'appliquent. Aucun chaînage de délégations. Le seuil inclusif en MAD reste réservé aux écritures contrôlées et règlements. Les factures/avoirs sont couverts au niveau de leur en-tête, pas de leur TTC ni de l'ensemble de leurs lignes.

Un retrait pur peut être enregistré en cours de validation ; toute extension ou réaffectation du circuit en cours reste bloquée. Si le contrôle délégué expire, est retiré ou n'est plus habilité au moment de l'approbation, retourner l'opération puis la contrôler à nouveau. Les contrôles évaluent les droits actuels ; la révocation puis réattribution d'une habilitation n'est pas assimilée à une interdiction permanente. Ne pas prêter un compte utilisateur. Les actions sont attribuées à l'utilisateur réellement connecté ; les versions conservées du routage documentent le titulaire.

## Vérification

```bash
python -m tools.verify_release
python tests/test_delegations_rc314.py
python tests/smoke_delegations_rc314.py
python tools/audit_rc312.py --output /chemin/prive/audit.json
python run_recipe.py --browser --report /chemin/prive/recette.json
python tools/recipe_postgres_rc301.py --execute --report /chemin/prive/postgres.json
```

Pour le ZIP privé MPI, utiliser `python -m tools.verify_release --private` et réserver les tests `--private-mpi` aux postes autorisés. Le lanceur PostgreSQL exécute uniquement une recette synthétique isolée sur Docker local. Le nouveau profil `delegation` reste à exécuter sur PostgreSQL réel. Lire `docs/V30_RC314_RELEASE.md` et `docs/RC314_ECARTS.json`.
