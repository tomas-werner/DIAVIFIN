# DIAVIFIN V3.0 RC31.5 — Import externe contrôlé

Candidat local, NO-GO production. CGNC général par défaut, multisociété et multisectoriel. MPI uniquement fixture privée d'essai.

## Livré

- Deux routes authentifiées POST `/api/collab/workspaces/{wid}/external-adapter/batches/preview` et `/batches` (ce dernier sous le même préfixe external-adapter). Contrat strict : révision, exercice, tableau de 1 à 50 enveloppes RC28.3 ; confirmation booléenne et empreinte d'aperçu pour la réception. Un seul système et dossier externe par lot. Contrôle d'accès complet et permission imports, création de reçus soumise aux permissions existantes.
- Précontrôle par ligne : identité externe et locale, version, dossier, exercice, champs et preuves ; doublons/ambiguïtés bloquants. Comparaison exacte des champs sélectionnés ; les écarts non bloquants deviennent des reçus à examiner. Aucune modification des pièces locales. L'aperçu ne crée ni reçu ni révision métier.
- Réception : recalcul du plan sous verrou, empreinte liée à l'acteur, dossier, exercice et révision. Tous les nouveaux reçus sont enregistrés via un seul commit du pilote ; échec = rollback. Un rejeu identique sur révision actualisée est sans doublon. Le reçu de chaque événement nouveau inclut l'empreinte du lot, une position et le nombre de nouveaux reçus, ce qui permet de détecter un groupe incomplet.
- Contrôle individuel RC28.3 conservé : distinct du préparateur ; divergence ou modification de source empêche l'attestation. La restauration SQLite vérifie les reçus, les groupes et leurs révisions source/résultat historiques.
- UI Adaptateurs externes : fichier JSON/texte, diagnostic exportable, confirmation, résultats, nettoyage après révocation. Limite de chargement côté UI : 256 Kio. Exemple fictif : `integrations/neutral/external_batch.example.json`.
- Benchmark public dans `docs/RC315_BENCHMARK_GITHUB.md` ; implémentation originale, pas de code tiers repris. Aucun nouveau paquet, aucune nouvelle table ni migration SQL. 17e profil PostgreSQL préparé.

## Limites

Adaptateur neutre, pas un format natif Sage/Avialux ; identité/version et correspondance explicitement documentées par l'opérateur. Aucun appel réseau, API native, transfert, curseur de synchronisation automatique, écriture métier, correction automatique, import de pièces complètes ni validation comptable réglementaire. Limites de conception 50 événements par lot, 1 000 événements dans le registre d'essai, un seul dossier externe par système/société. Révision globale du pilote ; après 409, recharger puis refaire la prévisualisation. Un lot bloqué ne peut être publié. Rejeux identiques ne réattestent pas une source devenue obsolète. La comparaison porte seulement sur les champs du contrat des sept types d'entités RC28.3. Ce mécanisme de recette n'est pas la bascule SQL normalisée.

## Recette

Voir `docs/TEST_RESULTS_RC315.json`, `docs/AUDIT_RC315.json`, `docs/POSTGRES_STATUS_RC315.json`. Les tests PostgreSQL non exécutés restent distincts des tests locaux. La recette ciblée n'est pas une nouvelle recette exhaustive de tous les anciens écrans. Un test de version attendait RC31.4 ; assertion corrigée pour RC31.5, puis réussite. Les branches PostgreSQL ignorées sont consignées.
