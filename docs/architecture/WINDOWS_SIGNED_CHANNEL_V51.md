# DIAVIFIN V5.1 - Politique de distribution Windows signée (W04)

Statut : préparation, **NO-GO production**. Aucun canal de mise à jour actif, aucun certificat autorisé installé. Le client reste un conteneur du serveur unique (ADR-002).

## Recette non signée

`tools/windows_package_v51.py --self-test` exécute les cas synthétiques positifs et négatifs. Pour inspecter un ZIP CI déjà téléchargé, sans l'extraire ni l'exécuter :

    python tools/windows_package_v51.py PACKAGE.zip --commit SHA_COMPLET --sha256 EMPREINTE_EXTERNE

Obtenir SHA et empreinte du ZIP via les métadonnées GitHub Actions du run exact, sur un canal de confiance. Le contrôle recalcule les empreintes, vérifie l'inventaire, les dépendances, la configuration inactive, l'architecture x64 et l'absence de table de certificat intégrée aux deux exécutables. Cette dernière constatation n'est pas une validation cryptographique Authenticode. Le workflow Windows vérifie séparément `Get-AuthenticodeSignature` (statut attendu `NotSigned`) avant le smoke test de construction sur runner jetable. Aucun installateur téléchargé n'est exécuté par le contrôleur. L'empreinte de l'archive temporaire CI diffère potentiellement de celle de l'artefact GitHub final : vérifier cette dernière après téléchargement.

## Contrat du futur canal privé (à implémenter et recetter)

1. IT conserve la clé de signature hors du dépôt et des runners ordinaires. Construire le SHA exact et retenir l'inventaire des dépendances; signer le client avant de construire l'installateur, puis signer l'installateur. Exiger SHA-256, horodatage de confiance, chaîne et révocation valides. Ne pas modifier les fichiers signés après signature.
2. Publier, exclusivement sur un canal HTTPS privé authentifié et autorisé, un manifeste détaché signé (CMS) liant l'identifiant DIAVIFIN, le canal, la version, un compteur de publication monotone, le SHA Git complet, l'architecture, la taille et SHA-256 des deux exécutables et de l'archive complète, et une date d'expiration. Calculer les empreintes après signature. Le manifeste et sa signature sont immuables.
3. La confiance initiale et la rotation des certificats relèvent de l'IT : provisionnement protégé par administrateur, empreintes SHA-256 des certificats autorisés et chaîne approuvée hors du canal de téléchargement. Ne jamais accepter un certificat parce qu'il est fourni avec un package. Vérifier signature CMS, chaîne, EKU de signature de code, révocation et identité épinglée; refuser métadonnées ambiguës, expirées ou invalides. Aucun contournement TLS ou Authenticode.
4. Vérifier version et compteur strictement croissants face à un état local protégé; refuser rejouage, downgrade et changement de canal. Télécharger en zone de transit privée, sans suivre une redirection hors origine autorisée; borner taille et durée. Vérifier inventaire et SHA-256 sur les octets réellement reçus puis Authenticode valide, éditeur épinglé et horodatage de confiance pour les deux EXE. Refuser les fichiers manquants, non signés, modifiés ou les erreurs de vérification, y compris révocation indéterminée. Empêcher les substitutions entre vérification et installation; vérifier à nouveau avant toute exécution.
5. Dans un premier temps, distribution manuelle IT après GO explicite; aucune exécution automatique. Un mécanisme automatique ultérieur exigera des tests indépendants, consentement/politique IT, absence d'élévation implicite, journal de version et maintien de l'origine HTTPS provisionnée. Aucune donnée métier ni secret dans le canal de mise à jour.
6. Rollback uniquement sur décision IT documentée, vers une version signée et autorisée par un manifeste de récupération distinct; ne jamais désactiver l'anti-rejeu. Conserver la version précédente, la configuration et les preuves. Le rollback client ne restaure pas automatiquement les données ni le serveur.

## Cas de refus et preuves attendues avant activation

- Signature absente, invalide, autre éditeur, certificat révoqué, chaîne ou horodatage non fiables; pas d'installation.
- Manifeste altéré, expiré, mauvais canal/architecture/SHA, version ou compteur ancien, dépendance ou EXE substitué, archive tronquée, redirection non autorisée, panne réseau; pas d'installation.
- Installation/mise à niveau/rollback sur Windows 11 isolé, identité d'éditeur et manifeste vérifiés, conservation de l'origine, MFA et comparaison au Web, refus des versions vulnérables, journal et PV IT.

Aucune de ces exigences ne transforme le ZIP non signé de recette en version exploitable. W04 et W05 restent ouvertes jusqu'aux preuves Windows signées et à la décision IT. W02, W03 et W06 restent indépendantes.
