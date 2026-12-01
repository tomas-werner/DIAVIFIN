# DIAVIFIN V3.0 RC28.2 — Revue transversale des cycles métiers

**Candidat de recette, NO-GO production.** Reprise de l'archive privée RC28.1 vérifiée (433 empreintes et CRC). Le centre de revue assemble les données du registre pilote existant, sans ajouter de table ni de migration physique. Le modèle normalisé RC26.2 conserve son inventaire de 145 tables et 713 clés étrangères. Il demeure distinct de la base utilisée par les écrans. Le code distribué ne contient aucune donnée MPI ; l'archive privée conserve les quatre fichiers d'origine et le seed. Aucun reposting de l'historique Sage.

## 1. Accès

Démarrer le serveur de recette local selon le README. Ouvrir un dossier en lecture complète via le portail, puis Comptabilité générale > Relations métiers, ou `/workspace/{workspace_id}/cycle-trace`. Les liens vers la comptabilité, les clients/fournisseurs et l'immobilier permettent de reprendre le travail dans les modules existants. Le HTML autonome contient l'onglet « Relations métiers » décrivant le circuit ; il ne possède ni les droits ni l'état du serveur, et ne peut pas produire la revue authentifiée. Aucune donnée client/notaire n'est fabriquée à partir du grand livre MPI.

## 2. Trois vues complémentaires

- **Pièces métiers** : une ligne par facture/avoir ou règlement visible à la coupure dans RC16, une ligne par vente et flux immobilier du registre RC19. Montant, devise, encours ou montant non affecté, statut, titre foncier et référence notaire lorsque disponibles, situation/solde avance selon RC19, montant reçu vérifié dans le registre, Daam Sakane et fonds notaire séparés. Le numéro de chèque est textuel. Colonnes d'identifiants liés, proposition, contrepassation active, lot Sage et retour attesté. Les identifiants de proposition sont uniquement ceux de la pièce d'origine explicitement marquée par RC27.1 ; un flux immobilier renvoie à son règlement, pas à une seconde écriture.
- **Relations explicites** : arêtes source/cible, table, statut de chaque enregistrement, date et montant déclaré s'il y a lieu, nature de preuve. Factures/avoirs, lignes, échéances, tiers, contrats, comptes, projets, centres de coûts, affectations, caisse/banque, relevés, mouvements, rapprochements déclarés, programmes, biens, ventes, paiements immobiliers, écritures et lignes, propositions RC27.1, contrepassations et lots RC28.1. Cliquer sur un identifiant pour rechercher ses relations entrantes et sortantes. Aucun appariement par montant, libellé, nom, chèque ou proximité de date. La recherche est textuelle, pas une règle de correspondance. Les références manquantes, supprimées ou hors société n'exposent pas leur identifiant cible ; une anomalie est renvoyée.
- **Anomalies** : diagnostics RC16/RC19, références invalides, absence de lien bancaire ou de numéro de chèque pour un règlement éligible, absence de lien vers une ligne de rapprochement, absence de proposition contrôlée liée à une pièce éligible MAD. Cette dernière alerte n'est jamais la preuve d'une absence d'écriture dans Sage ou dans les écritures anciennes. Vérifier avant toute création.

Le règlement en caisse, le mouvement bancaire lié seul, le mouvement partagé et les relations de rapprochement déclarées sont différenciés. Les relations à une ligne comptable ne certifient ni le montant rapproché ni son approbation ; plusieurs règlements peuvent partager un mouvement. Les liens de rapprochement listés sont ceux du mouvement, pas une ventilation attribuée au règlement. Les contrôles de capacité et de cohérence restent dans les services RC16, RC19 et `bank_controls.py`. Les documents du coffre ne sont pas joints ni téléchargés par ce service.

## 3. Conventions et limites

La date de coupure s'applique aux montants/expositions de RC16 et RC19. Les ventes et les liens, validations, propositions et lots correspondent à l'état courant ; ce n'est pas une photographie historique. Les affectations valides incluent les brouillons ou dates futures dans les identifiants de liens, mais seule l'affectation approuvée effective à la coupure réduit l'encours. L'étiquette de preuve sur le lien précise cette distinction. Les prix de vente, montants de facture, règlements et paiements immobiliers ne sont jamais sommés ensemble ; les montants sur les arêtes sont non additifs, souvent répétés. Les fonds chez le notaire ne sont pas un encaissement société. Une valeur inconnue reste `null` ou une cellule CSV vide. Aucun change implicite.

Les lots et reçus RC28.1 sont vérifiés par le service existant ; une preuve incohérente bloque la revue. Les marqueurs de proposition RC27.1 sont contrôlés par leur empreinte, sans prétendre revalider toutes les sources au moment de la consultation (un brouillon peut être obsolète). Le workflow RC27.1 revalide les sources lors des transitions. La présence d'une contrepassation active ne signifie pas qu'elle est approuvée ; examiner le statut de son lien. Un retour Sage attesté n'est pas une preuve d'import natif ou de comptabilisation officielle. Aucune émission, annulation, modification de pièce, rapprochement automatique, validation ou comptabilisation n'est effectuée par ce service de lecture.

## 4. API et exports

Préfixe `/api/collab/workspaces/{wid}/cycle-trace`.

| Route | Fonction |
|---|---|
| `GET` | `as_of=YYYY-MM-DD`, `view=pieces/links/issues`, `search`, `offset`, `limit` (1–100). Retour de la révision, empreinte, compteurs, page et note. |
| `GET /export` | Même date, vue, recherche et `digest` de la revue courante. Refus 409 si la source a changé. CSV UTF-8 BOM, séparateur point-virgule, références à importer comme texte, cellules de formule neutralisées. |

Le service applique `indexed_read`, donc la session, l'affectation au dossier, la politique de lecture complète et un verrou de cohérence sur la révision. Aucun accès filtré n'est étendu. Le rapport est recalculé dans la transaction avant lecture/export, sans modification métier ni nouvelle preuve stockée. Limites du pilote : 50 000 enregistrements (actifs et retirés), 100 000 arêtes, maximum 100 lignes par page. Pas de test de charge cible. L'export est celui de la vue filtrée entière, pas seulement la page ; il n'est pas révocable après téléchargement. Le filtrage n'est pas une permission.

## 5. Recette et suite

Voir `docs/TEST_RESULTS_RC282.json`. Recette synthétique API/SQLite et Chromium, plus reprise privée des 10 380 lignes MPI ; les scénarios banque et rapprochement de la nouvelle revue incluent des fixtures en mémoire et ne sont pas une preuve de comptabilisation bancaire. L'exécution réelle PostgreSQL reste en attente. L'interconnexion transactionnelle du socle relationnel, les workflows paramétrables, la synchronisation Sage native et l'intégration complète d'Avialux restent à réaliser. Pour RC28.3, confirmer l'édition de Sage, ses interfaces et un environnement de recette, puis récupérer le code Avialux autorisé et vérifier la licence. RC29 analyse financière, FP&A et exports BI ; RC30 architecture hybride, sécurité, charge et réception. Les conditions de Go/No-Go précédentes restent applicables.
