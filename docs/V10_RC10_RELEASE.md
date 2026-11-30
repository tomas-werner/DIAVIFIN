# DIAVIFIN V1.0 RC10 - Quality Assurance

**Version de recette synthétique, hors production.** Reprise des 222 fichiers de la RC9. Aucun nouveau DDL, aucune conversion des données et aucun changement de source de vérité. Cette version corrige des défauts reproductibles d'import et d'export, consolide les tests et prépare la réception métier. Les guides précédents sont historiques.

## Installation / mise à niveau

1. Conserver la RC9, effectuer une sauvegarde chiffrée et conserver les clés séparément. Ne jamais écraser la base active ni utiliser des données réelles pendant cette recette.
2. Décompresser le ZIP dans un nouveau répertoire. Installer Python 3.11 ou supérieur, Node.js 22, Tesseract et les langues nécessaires. Depuis la racine : `python -m pip install -r backend/requirements.txt` ; la dépendance `defusedxml` est nouvelle. Les scripts d'installation existants restent disponibles (Windows non retesté).
3. Exécuter `python build.py`, puis `python -m backend.preflight --require-runtime`. Le diagnostic confirme seulement les prérequis techniques ; il ne constitue pas une autorisation de production.
4. Exécuter `python run_recipe.py` sur données fictives. Pour les parcours navigateur, installer httpx, playwright et Chromium, puis `python run_recipe.py --browser --timeout 120`. Les scripts navigateur utilisent soit un HTML autonome, soit le pont de test vers l'API FastAPI. Vérifier ensuite la navigation HTTP réelle du serveur de recette avec `python tests/smoke_shared_browser.py`. Ne jamais utiliser une base active pour les tests.
5. Démarrer le serveur via `START_LINUX.sh` ou `START_WINDOWS.bat`, ou `python -m backend.server`. Par défaut il écoute uniquement sur 127.0.0.1:8080 (port configurable par DIAVIFIN_PORT). Pour le mode individuel, ouvrir DIAVIFIN.html. Les services collaboratifs exigent le serveur. Ne pas exposer le serveur directement sur Internet.
6. Avant réemploi d'une base de recette existante : restaurer une copie, exécuter les contrôles d'intégrité et refaire les scénarios d'habilitation. Aucune migration SQL additionnelle RC10. Les migrations précédentes sont conservées.

## Correctifs RC10

### Imports XLSX

La feuille active est lue en mode valeurs mises en cache. La dimension déclarée dans le XML n'est plus utilisée comme preuve des dimensions effectives : un contrôle des coordonnées réelles précède la lecture. Les lignes/colonnes non ordonnées, incohérentes et les structures invalides sont rejetées. Les cellules manquantes restent vides ; zéro reste zéro ; une cellule de texte contenant `001` reste `001`. Les cellules Excel numériques dont le format d'affichage contient des zéros initiaux ne sont pas reconstruites comme texte. Aucune formule n'est recalculée. Une formule sans valeur en cache peut apparaître vide : vérifier les exports sources. Feuille active uniquement. Le contrôle utilise le chemin interne de feuille exposé par openpyxl 3.1.5 ; le retester à chaque mise à jour de cette dépendance.

Limites de recette : dépôt 20 Mio ; ZIP décompressé 100 Mio, 2 000 entrées ; 50 001 lignes (en-tête inclus), 200 colonnes, 1 000 000 cellules rectangulaires, 8 Mio de texte. Un classeur dépassant les limites doit être scindé, jamais tronqué silencieusement. Les limites ne constituent pas une garantie contre toutes les consommations de ressources ni un antivirus.

### Exports Office

Refus des tableaux vides/non rectangulaires, des caractères XML interdits et nombres non finis. Chaînes commençant par des préfixes de formule, y compris après des espaces : préfixe apostrophe dans l'export XLSX. Les nombres négatifs authentiques ne sont pas convertis en texte. Les cellules vides sont préservées. Un export PPTX avec seulement un en-tête contient désormais ce tableau. Limites : 5 000 lignes, 50 colonnes, 50 000 cellules, 5 000 caractères par cellule, 1 million de caractères au total ; Word 1 000 lignes / 12 colonnes, PPTX 100 diapositives au plus. Si nécessaire utiliser Excel ou scinder les rapports. Les exports ne garantissent pas la pagination parfaite de tous les textes ni la précision numérique d'Excel au-delà de ses limites propres.

### Exploitation et tests

Messages génériques d'erreur OCR / import au lieu d'exposer les détails bruts des exceptions. Version RC10 pour l'API santé, préflight, centre d'exploitation et principaux titres d'interface. Les identifiants de protocoles et historiques ne sont pas renommés. Ajout du test `test_io_rc10.py` à `run_recipe.py`. Sélecteurs des anciens tests de portail mis à jour pour cibler le lien « Ouvrir le dossier ». CI enrichie des parcours RC7 et RC9 ; non exécutée sur GitHub dans cet environnement.

## Décision de livraison

28 scripts rapides réussis et 13 parcours navigateur réussis dans cet environnement. Deux parcours navigateur non conclusifs (délai dépassé), quatre non relancés indépendamment ; voir le rapport détaillé. Le test de charge reste limité à 8 comptes simulés sur SQLite. Les essais métier, les véritables connexions réseau, PostgreSQL et l'intégration normalisée complète restent non validés. Aucune base, donnée MPI, clé de chiffrement ni compte réel dans le ZIP. Ne pas utiliser comme système officiel de production. Voir `RECETTE_METIER_RC10.md`, `TEST_RESULTS_RC10.md` et `PRODUCTION_GATE.md`.
