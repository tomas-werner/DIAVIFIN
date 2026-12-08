# DIAVIFIN V4.0 RC18 — Imports PDF multipages et lettrage partiel

**NO-GO production.** Le registre pilote reste l'unique source d'écriture. Les données sources, l'archivage, les validations et la révision du dossier conservent leurs contrôles précédents. Aucun changement de `.env`, aucune migration SQL et aucun nouveau service distant.

## Relevés bancaires PDF multipages

Dans le Centre des importations, sélectionner Relevé bancaire, le compte, l'exercice et la période. Indiquer les dates de début/fin et les soldes de début/fin du relevé. Charger un PDF textuel avec des tableaux à bordures structurées. Sélectionner la première page et la dernière page (0 pour une seule page), le numéro du tableau et la ligne d'en-tête. Pour plusieurs pages, laisser Dernière ligne à 0 (fin de chaque tableau).

Le serveur exige le même en-tête non ambigu, dans le même ordre, et le même numéro de tableau sur chaque page sélectionnée. L'en-tête répété au début de chaque tableau est retiré ; aucun autre contenu non vide n'est silencieusement éliminé. Les titres divergents, pages sans texte, répétitions d'en-tête dans les données et plages incohérentes sont refusés. Vérifier la prévisualisation et les correspondances suggérées ; les suggestions utilisent uniquement des noms exacts normalisés et des alias bancaires explicites (p. ex. « Date de valeur », « Libellé », « Débit »). Les alias ambigus restent à choisir manuellement. Aucun montant ni tiers n'est deviné.

Convertir, contrôler le CSV puis prévisualiser et confirmer. Les mouvements de toutes les pages constituent un seul lot et un seul relevé. Les contrôles existants des dates, soldes, doublons et chevauchements de période s'appliquent à l'ensemble. Si l'archivage original est demandé, la preuve conserve le PDF chiffré, ses empreintes, la plage et le détail des pages sélectionnées. La restauration rejoue la conversion et contrôle la concordance du reçu. Les anciens reçus monoplages restent compatibles.

Limites inchangées : fichier 2 Mio, PDF 20 pages maximum, 2 000 lignes sélectionnées au total, CSV normalisé 750 000 octets, 80 colonnes. Les relevés scannés, tableaux sans bordures, en-têtes différents, tableaux continués sans en-tête, pieds de tableau nécessitant des sélections individuelles et fichiers plus volumineux ne sont pas pris en charge automatiquement. Utiliser un export CSV/XLSX vérifié dans ces cas. Aucun OCR nouveau dans cette version.

## Règlements partiels/groupés

Dans Rapprochements, cocher « Inclure les règlements partiels/groupés sur une facture unique », puis analyser à la date souhaitée. Le mode exact RC4 demeure le défaut. L'extension utilise une seule facture ouverte et approuvée par contexte société/exercice/tiers/sens/devise, sans échéancier multiple. Les règlements doivent être approuvés et effectifs à la date de coupure, avec références distinctes. Le total de leurs montants disponibles ne peut pas dépasser le reste de la facture. Les affectations antérieures validées et datées au plus tard à la coupure sont déjà déduites ; les autres réservations bloquent les propositions. Les pièces ambigües, montants excédentaires, périodes closes et chevauchements avec les propositions exactes ne donnent pas lieu à de nouvelles propositions partielles. Aucun découpage automatique d'un règlement entre plusieurs factures et aucune recherche combinatoire de sous-ensembles.

Choisir et confirmer les brouillons proposés. Le serveur recalcule sous verrou à la révision annoncée, puis les validateurs commerciaux habituels contrôlent les capacités avant commit. Le contrôle indépendant reste nécessaire. La création du brouillon réserve le montant ; seul son passage à approuvé réduit l'encours. Aucune écriture comptable ni modification de l'état bancaire n'est déclenchée.

## Tests et architecture

Les tests synthétiques RC18 vérifient un relevé de deux pages (trois mouvements, 1000 -> 1140 DH), la conservation de 000012, la restauration de l'original, les erreurs de mapping/plage et les refus de doublons. Le scénario commercial rapproche 200 + 300 DH d'une facture de 1200 DH : encours 1200 DH tant que les affectations ne sont pas approuvées, 700 DH ensuite. Les tests contrôlent aussi un nouveau règlement après validation des premiers, les réservations futures, l'ambiguïté, le dépassement, les droits et la révision. Le navigateur Chromium exerce les deux parcours avec le transport de recette vers la véritable API locale.

Les mêmes tables du pilote et relations normalisées sont réutilisées. Le champ de provenance multipage est ajouté aux reçus JSON existants, sans DDL. Les scripts sont intégrés à la recette générale GitHub. Les 51 profils PostgreSQL réels, Neon, Cloudinary, le connecteur Sage natif, Power BI Desktop/Service et la migration normalisée complète restent à valider. Le ZIP n'inclut ni secrets, ni données MPI. Aucune publication GitHub ou mise en production distante n'a été effectuée.
