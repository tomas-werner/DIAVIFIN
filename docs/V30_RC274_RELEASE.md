# DIAVIFIN V3.0 — RC27.4 : préclôture et passage du journal aux états de synthèse

Candidat de recette, hors production. Reprise additive de RC27.3. Les données historiques Sage, les brouillons locaux et les écritures approuvées du pilote restent distincts. Aucune comptabilisation, clôture officielle ou synchronisation Sage n'est déclenchée.

## 1. Parcours collaboratif

Dans un dossier de recette privé, ouvrir Comptabilité générale > Préclôture & états, ou `/workspace/{workspace_id}/closing-review`. Les routes authentifiées utilisent les droits de lecture complète, la révision du dossier et le verrou transactionnel existants. La création d'une balance figée est réservée au contrôleur habilité à l'import et à la création des enregistrements concernés.

Choisir une période cumulative commençant au premier jour de l'exercice et une date d'arrêté située dans l'exercice (MAD). Le moteur recalcule les six colonnes de la balance exclusivement à partir des écritures contrôlées et approuvées dont la date est dans le périmètre. Les à-nouveaux sont séparés des mouvements. Les écritures postérieures à l'arrêté ne sont pas incluses. Les écritures non approuvées, écritures anciennes non contrôlées et lignes orphelines du périmètre bloquent la création du brouillon figé. Les montants sont calculés en Decimal, sans arrondi implicite d'une source à quatre décimales au centime.

Sélectionner une balance indépendante de même société, devise et période cumulative, approuvée avec ses lignes, et renseigner sa référence documentaire. La comparaison porte sur les six colonnes par identifiant de compte : une absence reste non comparable, pas zéro. Une balance RC27.4 ne peut pas servir de référence indépendante RC27.4. Toute divergence bloque la création. L'indépendance et le caractère officiel de la référence restent des attestations humaines ; aucun accès en ligne à Sage ne les certifie.

Documenter huit contrôles : inventaire/stocks ; immobilisations ; provisions et régularisations ; banque/caisse ; fiscalité ; tiers ; exhaustivité/cut-off ; caractère préclôture de la balance. Le service vérifie la présence des références, pas leur contenu. Les mouvements de classe 8 et à-nouveaux de comptes de résultat nécessitent une revue. Une balance précédente annuelle de l'exercice immédiatement antérieur peut être sélectionnée pour un contrôle indicatif des RAN des classes 1–5. Une divergence ou absence est affichée, sans générer une écriture et sans prétendre certifier la continuité ; ce contrôle facultatif n'est pas une condition de génération de la balance brouillon. L'affectation du résultat et les reclassements doivent être documentés avant la clôture réelle.

## 2. Balance figée et états

Le calcul serveur propose une empreinte liée à la révision. Un commit revalide l'ensemble et crée une version de `accounting.balance_snapshot` et ses `accounting.balance_line` en brouillon, avec un reçu immuable `imports.batch` (target_code `RC274_LEDGER_BALANCE`). L'origine, la référence indépendante, les contrôles documentés, la révision et les empreintes des lignes sont conservés. Une répétition du même périmètre et des mêmes preuves est refusée. Les lignes ne sont ni modifiables ni approuvables par la voie générique ; une nouvelle version est nécessaire. Le reçu n'est pas une signature numérique ni une certification.

Dans le générateur RC15, sélectionner la balance figée, configurer le mapping ou réutiliser le parcours RC27.2 puis prévisualiser le Bilan, CPC et ESG analytiques. Une modification pertinente des écritures, l'apparition de brouillons, un changement de référentiel utilisé ou de balance de comparaison invalident la réutilisation de la balance RC27.4. Le contrôle de fraîcheur est également rejoué à l'utilisation d'un état RC15 issu de cette balance. Les états historiques restent consultables ; aucun résultat n'est silencieusement écrasé. Les captures restent des brouillons analytiques et non des états comptables publiés. Le test synthétique de bout en bout a généré 43 rubriques. Les 3 routes du module : GET `/closing-review`, POST `/closing-review/preview`, POST `/closing-review/commit` sous `/api/collab/workspaces/{wid}`.

## 3. HTML autonome et MPI

Le nouvel onglet Préclôture & états propose uniquement le diagnostic des historiques Sage disponibles, le contrôle d'équilibre, la date de couverture observée, le nombre de pièces sans référence, le nombre de brouillons exclus, une comparaison indicative des à-nouveaux et un export CSV. Les comptes absents ne sont pas assimilés à zéro. L'arrêté 2026 est le 30/09/2026, non une clôture annuelle. La version autonome ne permet ni commit serveur, ni clôture, ni lecture PostgreSQL. La version privée inclut MPI : ne pas la publier.

## 4. Architecture et recette

Aucune migration SQL physique nouvelle : réutilisation du registre pilote existant, et lien explicite journal → balance → mapping → états. Le raccordement au SQL normalisé, la validation PostgreSQL 15+/16 réelle et la synchronisation Sage restent ouverts. La recette ciblée locale a exécuté 22 scripts, 22 réussis, avec données synthétiques pour la nouvelle fonction et contrôles privés séparés pour les quatre extractions MPI (10 380 lignes). Voir `docs/TEST_RESULTS_RC274.json`. Le navigateur a été testé via transport de recette FastAPI et en mode autonome ; la recette complète de déploiement n'a pas été effectuée. La restauration vérifie les reçus et leur révision source. Les droits et les contrôles de concurrence réels PostgreSQL ne sont pas attestés.

## 5. Reste à réaliser avant RC28

- Compléter les propositions de provisions, reprises, cessions et régularisations (RC27.3 reste partiel), leurs pièces et leurs contreparties.
- Préparer les écritures de clôture et reports à nouveau, l'affectation du résultat, la validation indépendante et le verrouillage de période sécurisé. Le présent lot n'implémente pas une clôture ou un RAN officiel.
- ETIC et tableau de financement : référentiels et annexes à valider, immobilisations, dettes, variations de stocks, engagements, affectation du résultat, mouvements et reclassements justifiés. La balance seule ne suffit pas à construire ces états officiels.
- Rapprocher les comptes MPI avec balances/états officiels validés ; obtenir inventaire des immobilisations, documents fiscaux et justificatifs d'inventaire. Aucun montant ni bien manquant n'est inventé.
- Recette PostgreSQL réelle, raccordement des preuves au modèle normalisé, workflow paramétrable et autorisations complètes ; intégration Sage et Avialux, édition de Sage et sources autorisées Avialux restant à obtenir.

Nom définitif réservé : DIAVIFIN V3.0, après validation technique, comptable et métier. Les choix précédents sont conservés : validation humaine, multisociété et multisecteur, infrastructure hybride, exports Excel/CSV et pas d'IA.
