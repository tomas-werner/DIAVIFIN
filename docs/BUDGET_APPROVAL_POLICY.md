# Validation budgétaire — scénario mensuel

Circuit activable par société dans le configurateur existant : préparateur (éditeur habilité), responsable (contrôleur habilité), direction (approbateur habilité). Responsable et direction distincts ; aucun préparateur historique du scénario ou de ses lignes ne peut contrôler ou approuver. Les délégations éventuelles utilisent le moteur existant et ses contrôles. Les personnes réelles ne sont pas affectées automatiquement.

La validation porte exclusivement sur un scénario mensuel dédié aux lignes natives budget/forecast. Un scénario mixte contenant hypothèses, flux de trésorerie ou autres registres natifs doit être séparé avant validation. Les données historiques ne sont pas renumérotées ni requalifiées. Le circuit est opt-in ; les autres scénarios et les circuits historiques ne sont pas modifiés. Lorsqu'il est configuré, les changements de statut du scénario et de toutes les lignes actives sont atomiques. Aucun ajout, retrait, changement d'affectation ou montant dans la transaction de soumission ou de retour. Le brouillon doit être modifié dans une transaction séparée. Les lignes approuvées restent verrouillées ; une révision indépendante crée un nouveau brouillon.

Les contrôles utilisent le moteur de budget natif (grain mensuel unique, compte, axes, devise, exercice, période). Une empreinte du contenu et des référentiels est comparée à la version serveur de soumission lors du contrôle et de l'approbation. Un changement de référence impose le retour en brouillon ; pas de verrou global des référentiels. Les événements serveur tracent les acteurs et révisions. Le dossier affiche les classes et montants signés ainsi que les mois sans ligne. La validation des lignes saisies n'atteste pas l'exhaustivité, la valorisation des stocks, les engagements réels, la trésorerie ou la marge.

Nouvel écran depuis contrôle de gestion et budget. Tests API SQLite/PostgreSQL étendus : trois acteurs, refus de transition partielle, politique en cours, référence changée, retour, verrouillage. Recettes à confirmer. Aucune activation des rôles réels, aucune modification Neon, aucune mise en production.

## Justificatif historique

Export JSON du dossier approuvé à partir des trois révisions historiques, avec les acteurs, les versions et empreintes des politiques actives, les lignes approuvées et les totaux de l'époque. Chaque transition de ligne doit être retrouvée au même numéro de révision et avec le même acteur que le scénario. L'empreinte doit être identique depuis soumission. Les approbations anciennes sans circuit configuré ne reçoivent pas ce justificatif. L'export est en lecture seule ; il ne constitue ni signature électronique ni certification de l'exhaustivité. Une révision indépendante ne modifie pas le justificatif de la version précédente. Tests API et navigateur ajoutés, résultats à confirmer.

## Boutons de contrôle et d’approbation

La prévisualisation renvoie `routed_action` pour la session en cours. Après soumission, le bouton Contrôler exige `review`. Après contrôle, Approuver exige `approve`. Si cette information manque, ces deux boutons restent désactivés. Le serveur prend en compte les délégations actives et les habilitations du membre sans transmettre la liste des personnes du circuit. Actualiser le dossier après un changement de délégation.

Cette indication ne vaut pas autorisation de signature. À chaque écriture, le serveur vérifie à nouveau la révision, le circuit, les droits et la séparation des tâches. Le retour en brouillon conserve ses propres règles.
