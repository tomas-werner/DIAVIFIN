# DIAVIFIN V5.0 Alpha — Rapprochement bancaire normalise

**NO-GO production.** Lot synthetique Cloud4, non deploye sur Neon. Aucune migration historique, interface frontend, base distante ou donnee MPI modifiee. Le build applicatif historique reste 4.0-rc22. Le lot reutilise les tables normalisees existantes; il ne cree pas de second referentiel de banques ou de releves.

## Structures et relations

- `treasury.bank_account` relie le compte bancaire a un compte general de classe 5. Le lot exige une correspondance unique, active, validee et en MAD; la classe ne certifie pas la classification CGNC. Le compte general ne doit pas etre auxiliaire.
- `treasury.bank_statement`: releve, solde initial/final, dates; `treasury.bank_transaction`: numero de ligne, date operation et valeur, libelle, reference, numero de cheque conserve en texte, debit/credit, solde rapporte facultatif. Le lot exige des sources deja chargees et validees; **l'import normalise CSV/PDF, l'identification automatique des cheques et la validation documentaire restent a raccorder**. Les fixtures synthetiques renseignent les tables directement en administration.
- `cloud4.bank_match_request`: historique immuable, cle (societe, demande), nature match/unmatch, societe, banque, exercice, ligne bancaire, ligne comptable, montant exact, date d'effet, motif, auteur, origine pour une annulation. Cinq FK composites protegent les relations multi-societes, en plus des FK societe et auteur.
- `cloud4.bank_match_decision`: decision unique, responsable distinct, motif, horodatage et FK composite vers demande et `treasury.reconciliation`; FK responsable. Le role `diavifin_v5_bank_operator` utilise uniquement les fonctions publiques restreintes de recette, pas les tables. Les deux tables d'historique interdisent UPDATE et DELETE.
- `treasury.reconciliation`: projection operationnelle des affectations approuvees. Approbation match = insertion d'une ligne validee. Approbation unmatch = retrait logique de cette ligne (`deleted_at`) et nouvelle decision historisee. Aucune modification ni suppression des ecritures comptables et aucune nouvelle ecriture comptable. Les demandes en attente ou rejetees ne creent pas d'affectation. Le rapprochement historique par date d'effet est recalcule depuis les demandes et decisions. Les projections divergentes et les anciens rapprochements (y compris les lignes retirees) du compte sont refuses: migration dediee necessaire, pas de fusion silencieuse.

## Controles

Montants strictement positifs au centime en MAD; une operation bancaire creditee correspond a un debit du compte bancaire comptable et vice versa. Plusieurs affectations peuvent relier une operation a plusieurs lignes comptables ou l'inverse, sans depasser le residuel de chaque cote. Le meme identifiant de demande et le meme contenu sont rejouables en lecture pour le meme auteur. Aucun engagement de montant avant approbation: l'approbation recalcule les disponibilites sous le verrou transactionnel de societe commun aux autres modules. L'auteur ne peut pas valider ou rejeter sa demande. Une annulation porte sur une affectation complete; corriger partiellement exige une annulation suivie d'une nouvelle demande. La date d'effet doit etre au moins celle de l'operation et de l'ecriture comptable; l'exercice et la periode d'effet mensuelle doivent etre ouverts a la demande et a l'approbation. Les operations inter-exercices et devises ne sont pas couvertes. Une ecriture associee a une contrepassation, une ligne a devise ou ancien lettrage est bloquee pour les nouvelles affectations. Le moteur de contrepassation anterieur bloque encore toute ecriture ayant deja un historique de rapprochement, meme apres annulation: traitement futur a concevoir. Les ecritures avec ecart, frais bancaires, valeurs en circulation ou corrections restent a comptabiliser via le circuit comptable normal, pas par ce module. Le lot ne protege pas les modifications d'administration privilegiee hors services.

## Rapport de situation

`cloud4.bank_reconciliation_report(company_id,bank_account_id,fiscal_year_id,as_of)` exige une suite complete de releves valides, non superposes, contigus depuis le debut de l'exercice jusqu'a la date de situation qui doit etre une fin de releve. Solde initial + somme des credits moins debits = solde final; chaque solde rapporte doit concorder avec les mouvements dans l'ordre des lignes. Le rapport donne les dates, numeros de cheques, references, montants signes, affectations, residuels de chaque ligne, lignes comptables de la banque, liste des allocations approuvees effectives, solde bancaire, solde comptable depuis le debut de l'exercice et ecart. Le rapprochement ne modifie aucun des deux soldes. Les residuels des deux cotes sont conserves meme si les soldes sont egaux. Equation de controle: ecart bancaire moins comptable = solde initial du premier releve + residuel net banque - residuel net comptable. Le solde comptable est controle via le grand livre existant; la reprise des a-nouveaux est encore a verifier. Une ecriture d'ouverture non rapprochee reste visible, pas automatiquement neutralisee. Le rapport n'est pas une certification du rapprochement final: ne pas confondre ecart explique arithmetiquement et ecart justifie par des documents. C'est une situation selon dates d'effet et decisions connues a la lecture (pas un historique de connaissance). Les anomalies de couverture font echouer le rapport au lieu de donner une fausse situation. Limites: 366 releves, 10 000 lignes par source et 10 000 affectations actives (plus les limites du grand livre).

## Installation / recette

**Ne pas executer sur Neon de production.** `01_INSTALL_RECETTE.sql` est transactionnel, non rejouable, reserve a une base PostgreSQL >=15 neuve et jetable `diavifin_test_normalized_cloud4` avant les fixtures, apres les lots de recette precedents incluant le lettrage. Les exemples JSON ont des identifiants fictifs. Lancer depuis la racine du projet:

```sh
python tests/test_normalized_bank_reconciliation_v5alpha.py
python -m tools.recipe_postgres_rc301 --execute --profile cloud-journal
```

La premiere commande teste le contrat Python, les centimes, la coherence du rapport et des marqueurs statiques SQL. La seconde cree un PostgreSQL local isole avec Docker et lance toutes les recettes physiques; cette execution est **non validee** dans le conteneur de generation. Les tests physiques prevus couvrent les flux credits/debits, repartition, sur-affectations, droits, concurrence, idempotence, annulation et historique, continuite des releves et rapprochements anciens. La recette peut encore reveler des ajustements SQL ou des incompatibilites.

CLI de recette:

```sh
python -m backend.normalized_bank_reconciliation --recipe-only --input integrations/neutral/v5_bank_reconciliation/02_MATCH.example.json
```

Les actions sont `match`, `unmatch`, `inspect`, `decide`, `report`. Match: company_id, request_id, bank_account_id, bank_transaction_id, journal_line_id, amount (chaine decimale a deux chiffres), effective_on, reason. Unmatch: company_id, request_id, original_request_id, effective_on, reason. Inspect: company_id, request_id. Decide: company_id, request_id, decision (approve/reject), reason. Report: company_id, bank_account_id, fiscal_year_id, as_of. Identite = login restreint de recette, jamais fournie par le JSON. Apres erreur reseau, inspecter avant nouvelle action. Aucune relance automatique de decision.

Prochain lot: cloture comptable et a-nouveaux (controles des rapprochements/lettrages et soldes a reporter), puis etats CGNC et raccordement frontend / imports normalises / Sage.
