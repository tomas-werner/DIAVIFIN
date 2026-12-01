# DIAVIFIN V3.0 RC32.4F — Cockpit financier de direction

**Recette locale synthétique, NO-GO production.** Ouvrir `/direction-cockpit` en mode serveur FastAPI, depuis Reporting & BI ou le reporting de direction. Le cockpit travaille sur le registre pilote maître et ne modifie aucune donnée métier. Le HTML autonome ne fournit pas le service multisociété.

## Fonctionnement

Sélectionner un à six dossiers autorisés, un reçu RC15 par dossier, la date de suivi fiscal et l'horizon (0 à 365 jours). Option : scénario budgétaire approuvé de même période exacte. Tous les dossiers sont verrouillés dans un ordre déterministe ; droits, révision, reçus et sources sont revérifiés côté serveur. Les trois bases restent distinctes : KPI RC15 non certifiés ; journal contrôlé partiel (classes 6/7, MAD, budget approuvé) ; registre fiscal actuel (MAD). Aucun total, conversion, annualisation, consolidation ni comparaison inter-société automatique. Un budget absent ou un ratio non calculable n'est pas zéro.

## Exports

ZIP de cinq CSV (`Sources`, `Indicateurs`, `Budget`, `Echeances`, `Alertes`) + manifeste ; clé `source_id`, même empreinte sur toutes les lignes. Export revalidé avant téléchargement. Les filtres locaux ne restreignent pas l'export. Le modèle `integrations/powerbi/Direction_Cockpit.pq` est préparé, non exécuté dans Power BI. Garder les montants décimaux textuels jusqu'à vérification de leur conversion numérique. Le modèle ne vérifie pas cryptographiquement le contenu des fichiers exportés, seulement la cohérence de l'identifiant d'extraction et les relations.

## Recette et limites

17 scripts ciblés réussis, dont quatre parcours Chromium et audit statique public ; audit statique complet incluant MPI réussi séparément. 0/46 profils PostgreSQL réels exécutés (Docker, psql, psycopg et socket Docker absents). Le SQL reste inchangé. Les 16 écarts de réception restent ouverts. La recette synthétique intégrée porte sur deux dossiers, dont un budget approuvé et une obligation fiscale ; maximum de six dossiers déclaré, non load-testé. Les alertes ne sont ni un score de défaillance validé ni un calcul de dette fiscale. Pas de persistance du cockpit/plan d'action, d'actualisation Power BI automatique, de rapprochement exhaustif RC15/journal ni de liquidation réglementaire. Les modules détaillés existants restent accessibles séparément.

Voir `docs/V30_RC324F_RELEASE.md`, `docs/TEST_RESULTS_RC324F.json`, `docs/AUDIT_RC324F.json`, `docs/POSTGRES_STATUS_RC324F.json`, `docs/RC324F_ECARTS.json`. Prochaine phase RC32.5 : workflows, habilitations, séparation des tâches, contrôles et sécurité.
