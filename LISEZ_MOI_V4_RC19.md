# DIAVIFIN V4.0 RC19 — Sécurité et administration des accès

**NO-GO production.** Le registre pilote de 19 tables reste l'unique source d'écriture. Aucun changement de `.env`, aucune migration DDL et aucun secret réel dans le paquet.

## Portail Collaboration

Dans Administration des accès → Comptes, le nombre de sessions non expirées d'un compte actif est affiché. L'administrateur peut, après confirmation, révoquer toutes les sessions d'un collaborateur sans désactiver son compte ni changer ses droits. Les autres administrateurs restent protégés. L'utilisateur peut révoquer toutes ses propres sessions, y compris celle du navigateur courant, avec le bouton situé près de Déconnexion. Une nouvelle authentification est alors requise. La révocation supprime aussi les sessions expirées résiduelles ; le résultat est le nombre de lignes de session supprimées, pas uniquement celui des sessions actives. Un compte peut se reconnecter avec ses identifiants valides s'il reste actif. Désactiver le compte en cas de départ ou de compromission et retirer ses affectations ; le retrait d'une affectation est maintenant possible même sur un compte inactif. Les réinitialisations MFA restent réservées à la console OS de confiance.

Le journal administratif est accessible uniquement aux administrateurs : date, identifiant de l'acteur, action et cible, 50 événements par page dans l'interface, 100 au maximum par appel. Il n'expose aucun mot de passe, empreinte de jeton de session ou secret MFA. Les événements existants sont conservés. Une pagination par offset représente les données courantes et peut se décaler lors de nouvelles actions. Les informations d'administration sont retirées du DOM après une déconnexion ou un rafraîchissement refusé. Ce n'est pas un journal inviolable signé et ce n'est pas une journalisation exhaustive des connexions échouées.

## API et transactions

- `GET /api/collab/me/sessions` : compteur des sessions propres non expirées.
- `POST /api/collab/me/sessions/revoke` : confirmation booléenne explicite `{"confirm":true}` ; révocation globale et suppression du cookie.
- `POST /api/collab/admin/users/{uid}/sessions/revoke` : administrateur seulement, compte non administrateur distinct de l'acteur.
- `GET /api/collab/admin/events?offset=0&limit=50` : consultation paginée des événements administratifs.

Les mutations restent protégées par le contrôle de session et l'en-tête anti-CSRF. Les comptes concernés sont verrouillés dans un ordre déterministe ; pour les mutations d'habilitations et de workflows, le verrou du dossier précède ceux des comptes. La session, son expiration, l'activité du compte, le statut administrateur et le prérequis MFA sont revérifiés dans la transaction avant les mutations d'administration, changement de mot de passe et révocation globale. Les créations de compte et leurs événements, comme les révocations et leurs événements, sont atomiques. Aucun secret n'est inscrit dans les événements. Les opérations métier déjà en cours après leur propre contrôle d'autorisation ne sont pas rétroactivement annulées par une révocation ; le changement ne garantit pas non plus l'effacement de données déjà téléchargées.

Les clés de chiffrement existantes doivent être conservées. Les profils de recette et les procédures de sauvegarde/restauration précédents restent valables. Ne pas remplacer une clé existante ni lever les barrières de recette PostgreSQL pour utiliser des données réelles.

## Vérification

Le scénario `tests/test_security_admin_v4rc19.py` vérifie les compteurs, les refus non administrateur et sans en-tête, la confirmation stricte, la protection des autres administrateurs, la révocation de plusieurs sessions, deux révocations concurrentes, la révocation des sessions expirées, le refus d'une demande sensible authentifiée avant révocation, l'annulation complète sur erreur d'audit, le retrait d'une affectation inactive, et la pagination du journal. `tests/smoke_security_admin_v4rc19.py` exerce l'interface Chromium avec le transport de recette vers la véritable API locale. Le scénario serveur peut également s'exécuter sur une base PostgreSQL de recette vide et locale portant le nom exact `diavifin_test_rc19_security` ; le workflow GitHub prépare cette base séparée. Aucun test PostgreSQL réel n'est attesté par les tests SQLite.

Les rapports d'exécution de la version livrée sont distincts du ZIP et rattachés à son manifeste. L'audit statique couvre 150 tables normalisées, 727 clés étrangères et 304 index explicites ; aucun nouveau DDL n'est ajouté. La migration des données normalisées, les 51 profils PostgreSQL, le nouveau scénario d'administration PostgreSQL, l'hébergement distant et les services cloud réels restent à valider. Aucun déploiement ni publication GitHub effectués.
