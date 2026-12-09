# DIAVIFIN V5.0 Alpha — A-nouveaux et continuite inter-exercices

**NO-GO production.** Complement de recette Cloud4 synthetique uniquement. Les migrations historiques ne sont pas modifiees. Le build applicatif reste 4.0-rc22 ; ni le frontend, ni une route HTTP, ni GitHub, ni Neon ne sont modifies. Aucune donnee reelle MPI n'est utilisee.

## Structures et droits

- `cloud4.opening_request` : societe, identifiant idempotent, exercice source et cible, demande de cloture annuelle approuvee, journal d'ouverture, premiere periode, auteur, motif et plan JSONB immuable. Les liens source/cible, cloture, journal et periode utilisent des cles etrangeres composites par societe.
- `cloud4.opening_decision` : decision unique et immuable, approbateur distinct, motif, date, exercice cible, lien vers l'ecriture generee (NULL pour un rejet). Index partiel unique sur societe/exercice cible approuve, et cle etrangere vers la demande incluant l'exercice cible. Un rejet autorise une nouvelle demande avec un identifiant different.
- `cloud4.opening_lineage` : relation immuable entre chaque ligne auxiliaire reportee, sa ligne d'origine et le tiers (FK composites). Les comptes generaux sont reportes par solde net, les comptes clients/fournisseurs par ligne residuelle. Le plan conserve tous les liens, codes et montants ; les lignes d'origine restent inchangees.
- Role `diavifin_v5_opening_operator`, identite individuelle Cloud4 active et acces a la societe : lecture analyste/reviewer/directeur/auditeur, demande analyste/reviewer, decision directeur distinct. Pas de grants directs sur les tables. Le journal de type `opening` ou code `AN` est reserve a ce circuit pour les nouvelles ecritures ; les ecritures historiques ne sont pas modifiees. Le superutilisateur et les ecritures administratives hors services ne sont pas dans le perimetre de securite de la recette.

## Workflow

1. `opening_preview` exige un exercice N verrouille et sa preuve annuelle approuvee V5, un exercice N+1 consecutif, sans chevauchement ni ecritures preexistantes (meme rejetees), un calendrier mensuel complet ouvert, et un journal de type `opening` valide. Relit le grand livre, la balance agee et les etats bancaires N et les compare aux instantanes de la cloture approuvee. Une modification de referentiel ou de donnees qui change la preuve bloque le report. Pas de suppression ni d'adaptation implicite du plan comptable.
2. Comptes de bilan 1 a 5 : reprise du solde net pour les comptes generaux. Les comptes de resultat doivent etre soldes (y compris les classes 6 a 8) ; aucun transfert implicite vers un compte de resultat ou d'affectation. Le lot generalise seulement les comptes valides, de nature asset/liability/equity, codes de 4 a 16 chiffres, dans le modele general CGNC. Les autres cas sont refuses. Aucune certification legale du plan ou des etats.
3. Les comptes clients/fournisseurs conservent les lignes residuelles apres lettrage approuve, les tiers, les echeances et la filiation aux pieces d'origine. Les avoirs/avances non affectes restent distincts des factures. Une echeance manquante sur une dette/creance et une ligne residuelle non eligible bloquent le report. Aucun lettrage ancien n'est reporte en tant que nouveau mouvement. Le montant residuel peut etre lettre avec un reglement de N+1 sur la nouvelle ligne.
4. `request_opening` fige le plan propose (sans montant fourni par le client). Une demande identique du meme auteur est rejouable ; une autre demande en attente sur l'exercice est refusee.
5. `decide_opening` recalcule le plan sous verrou de societe. Toute divergence bloque l'approbation. La direction distincte approuve ou rejette. En cas d'approbation, une unique ecriture de source `calculated` est generee au premier jour de N+1 avec numero `AN-<id_exercice>`, lignes et filiation ; elle passe par les contraintes de comptabilisation du schema existant. La lecture de controle verifie les montants, les lignes, les soldes de chaque compte et l'eligibilite des auxiliaires dans le nouvel exercice. La decision, l'ecriture, les lignes et leurs relations sont atomiques. En cas d'erreur, tout est annule. Aucune nouvelle ecriture en cas de rejet. L'ecriture comptabilisee reste immuable. Apres incertitude reseau, consulter `inspect_opening` avant de relancer ; jamais reutiliser une cle pour un contenu different.

## Limites importantes

- MAD uniquement ; 2 a 500 lignes, minimum deux comptes distincts et montants au centime. Un exercice a solde integralement nul ou ne permettant pas deux comptes distincts necessite un circuit de preuve d'ouverture sans ecriture (non fourni).
- Les mouvements de bilan avec dimensions projet, centre de cout, etablissement, devise ou metadonnees auxiliaires non couvertes sont bloques. L'affectation du resultat et les travaux d'inventaire doivent etre faits et verifies avant la cloture de N. La reprise des stocks detaillee, immobilisations, liens de facturation, historique Sage et titres de paiement reste a raccorder. La filiation de ligne ne cree pas de relation commerciale vers une facture dans `operations.invoice`.
- **Les soldes non nuls de comptes bancaires relies a `treasury.bank_account` et les rapprochements residuels sont refuses.** Meme un solde bancaire concordant non nul est bloque : la fonction bancaire precedente compterait la ligne AN comme un mouvement non rapproche. Il faut d'abord adapter les soldes bancaires d'ouverture et le transfert des cheques/virements en circulation. Les rapports bancaires N doivent etre stables. Aucune affirmation de continuité bancaire complete.
- Le grand livre normalise existant inclut les ecritures AN dans les mouvements du premier jour ; il ne les ventile pas encore en colonne ouverture lorsqu'on selectionne l'exercice complet. Le controle N/N+1 de ce lot porte sur les soldes a la date d'ouverture. La ventilation AN vs mouvements doit etre corrigee avant les etats de synthese.
- Le lot refuse une cible contenant deja des ecritures. Il ne rend pas obligatoire l'ouverture avant tout autre enregistrement ni avant la cloture de N+1 dans tous les parcours historiques ; ce verrou transversal, la reprise des exercices deja demarres et le circuit de correction des AN restent a traiter. Pas d'auto-reouverture de N.

## Recette uniquement

Installer le script apres `v5_closure` et sa recette, dans `diavifin_test_normalized_cloud4` (ou suffixe de recette) sous PostgreSQL >=15. Installation transactionnelle non rejouable. Ne pas executer sur la branche de production Neon, un pilote ou une base reelle. Le kit n'est pas autonome : il depend des lots Cloud4 precedents.

```sh
python tests/test_normalized_opening_v5alpha.py
python -m tools.recipe_postgres_rc301 --execute --profile cloud-journal
python -m backend.normalized_opening --recipe-only --input integrations/neutral/v5_opening/02_REQUEST.example.json
```

La premiere commande teste le contrat Python et les marqueurs SQL, pas un moteur PostgreSQL. La seconde cree un PostgreSQL local isole, execute les lots historiques avant la nouvelle installation puis la recette physique : ouverture N+1 avec creance partiellement reglee, dette fournisseur, caisse et capital, rejet/reprise, droits, double report, filiation, lettrage en N+1. La troisieme exige une connexion de recette individuelle et des identifiants synthetiques reels. Ne jamais enregistrer les secrets de connexion dans Git. Actions : preview (company_id, source_year_id, target_year_id, journal_id) ; request (memes champs, request_id, reason) ; inspect (company_id, request_id) ; decide (company_id, request_id, decision approve/reject, reason).

**Recette physique non executee** : Docker, psql et psycopg indisponibles dans l'environnement de generation. Les nouvelles fonctions PL/pgSQL ne sont pas certifiees. Prochains travaux : continuité bancaire inter-exercices, ventilation AN, verrou transversal et etats de synthese CGNC ; ensuite integration UI et recette Neon.
